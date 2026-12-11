//! Editing core against the REAL Python ingest (`portal_sync.ops.changesets`) on the contract
//! fixture: what the Rust side queues and writes is applied by Python, and what Python answers
//! (`applied_changesets`, `results_json`) is what the Rust side shows after the next snapshot.
//!
//! Skipped (with a message) when the fixture cannot be built; CI sets
//! `REQUIRE_PYTHON_PUBLISHER=1`, which turns a skip into a failure.

mod edit_support;
mod fixture_db;

use std::io::Write;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::time::Duration;

use edit_support::{assert_valid_file, files_below};
use explorer_core::changeset::{CandidateStatus, Decision, EntityType, MatchKind};
use explorer_core::db::open_readonly;
use explorer_core::edit::Editor;
use explorer_core::matches::{list_merges, list_open_candidates, resolve_record};
use explorer_core::overlay::{overlay_page, record_detail};
use explorer_core::pending::PendingQueue;
use explorer_core::pi::{normalise_pi, pi_missing_ids, run_query_pi_missing};
use explorer_core::query::{run_query, Cell, Context, Entity};
use explorer_core::reconcile::{conflict_views, held_status, reconcile};
use rusqlite::Connection;
use serde_json::{json, Value};

struct Fx {
    _tmp: tempfile::TempDir,
    dir: PathBuf,
    master: PathBuf,
    shared: PathBuf,
}

fn setup() -> Option<Fx> {
    let tmp = tempfile::tempdir().unwrap();
    let dir = tmp.path().to_path_buf();
    let fixture = fixture_db::build(&dir)?;
    let master = dir.join("master.sqlite3");
    std::fs::copy(fixture, &master).unwrap();
    let shared = dir.join("shared");
    std::fs::create_dir_all(&shared).unwrap();
    Some(Fx {
        _tmp: tmp,
        dir,
        master,
        shared,
    })
}

fn py(args: &[&str], stdin: Option<&str>) -> Value {
    let root = fixture_db::repo_root();
    let mut child = Command::new(fixture_db::python())
        .env("PYTHONPATH", root.join("sync/src"))
        .arg(root.join("explorer/crates/explorer-core/tests/support/editing_helper.py"))
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("start python");
    if let Some(text) = stdin {
        child
            .stdin
            .as_mut()
            .unwrap()
            .write_all(text.as_bytes())
            .unwrap();
    }
    drop(child.stdin.take());
    let out = child.wait_with_output().unwrap();
    assert!(
        out.status.success(),
        "python helper failed: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    serde_json::from_slice(&out.stdout).expect("helper json")
}

impl Fx {
    fn ingest(&self) -> Value {
        py(
            &[
                "ingest",
                self.master.to_str().unwrap(),
                self.shared.to_str().unwrap(),
            ],
            None,
        )
    }
    /// The master as it is now, as an app would see a freshly published snapshot.
    fn snapshot(&self, name: &str) -> Connection {
        let path = self.dir.join(name);
        std::fs::copy(&self.master, &path).unwrap();
        open_readonly(&path).unwrap()
    }
    fn sql(&self, sql: &str) {
        Connection::open(&self.master)
            .unwrap()
            .execute_batch(sql)
            .unwrap();
    }
    fn queue(&self, user: &str) -> PendingQueue {
        PendingQueue::open(&self.dir.join("appdata"), user).unwrap()
    }
}

fn id_of(conn: &Connection, table: &str, key: &str) -> String {
    conn.query_row(
        &format!("SELECT id FROM {table} WHERE source_key = ?1"),
        [format!("synthetic:{key}")],
        |r| r.get(0),
    )
    .unwrap()
}

fn field_id(conn: &Connection, entity: &str, key: &str) -> String {
    conn.query_row(
        "SELECT id FROM field_definitions WHERE entity_type = ?1 AND key = ?2",
        [entity, key],
        |r| r.get(0),
    )
    .unwrap()
}

fn statuses(report: &Value) -> Vec<String> {
    report
        .as_array()
        .unwrap()
        .iter()
        .map(|f| f["status"].as_str().unwrap().to_string())
        // files stay in the inbox until the operator's archive phase; ingest sees them again
        .filter(|s| s != "duplicate")
        .collect()
}

// ------------------------------------------------------------------------- two users, one value

#[test]
fn two_users_edit_the_same_value_and_the_second_is_held_for_the_operator() {
    let Some(fx) = setup() else { return };
    let seen_by_both = fx.snapshot("snap1.sqlite3");
    let p1 = id_of(&seen_by_both, "proposals", "p1");
    let pi = field_id(&seen_by_both, "proposal", "pi");

    let mut alice = fx.queue("alice");
    let mut bob = fx.queue("bob");
    Editor::new(&seen_by_both, &mut alice, 1)
        .set_value_from_input(EntityType::Proposal, &p1, &pi, "Mustermann, Erika (Alice)")
        .unwrap();
    Editor::new(&seen_by_both, &mut bob, 1)
        .set_value_from_input(EntityType::Proposal, &p1, &pi, "Erika Mustermann (Bob)")
        .unwrap();
    // fixture value is version 2: both changesets are based on it
    let written = alice.flush(&fx.shared, "0.0.2").unwrap();
    std::thread::sleep(Duration::from_millis(1100)); // created_at has 1 s resolution
    bob.flush(&fx.shared, "0.0.2").unwrap();
    assert_valid_file(&written.written[0].path);

    let report = fx.ingest();
    // contract v1.5: bob's clash is held for the operator (changeset status stays `partial`)
    assert_eq!(statuses(&report), vec!["applied", "partial"]);

    // next snapshot: alice's edit is in, bob's is held (waiting for the operator, no conflict)
    let snap2 = fx.snapshot("snap2.sqlite3");
    let r = reconcile(&snap2, &mut alice).unwrap();
    assert_eq!((r.cleared, r.conflicts), (1, 0));
    assert!(alice.is_empty());
    let r = reconcile(&snap2, &mut bob).unwrap();
    assert_eq!((r.cleared, r.conflicts, r.held), (0, 0, 1));
    assert!(conflict_views(&snap2, &bob).unwrap().is_empty());
    let (held_cs, held_value, current_value, current_version): (String, String, String, i64) = snap2
        .query_row(
            "SELECT changeset_id, held_value, current_value, current_version FROM held_operations \
             WHERE author = 'bob' AND status = 'open'",
            [],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
        )
        .unwrap();
    assert_eq!(held_value, "Erika Mustermann (Bob)");
    assert_eq!(current_value, "Mustermann, Erika (Alice)");
    assert_eq!(current_version, 3);
    assert_eq!(
        held_status(&snap2, &held_cs, 0).unwrap().unwrap().status,
        "open"
    );

    // the operator keeps bob's value; the next snapshot clears bob's entry
    py(&["resolve_held", fx.master.to_str().unwrap(), "held"], None);
    let snap3 = fx.snapshot("snap3.sqlite3");
    assert_eq!(reconcile(&snap3, &mut bob).unwrap().cleared, 1);
    assert!(bob.is_empty());
    let h = held_status(&snap3, &held_cs, 0).unwrap().unwrap();
    assert_eq!(h.decision.as_deref(), Some("keep_held"));
    let detail = record_detail(&snap3, EntityType::Proposal, &p1, Some(&bob))
        .unwrap()
        .unwrap();
    let f = detail.fields.iter().find(|f| f.field.key == "pi").unwrap();
    assert_eq!(f.value.as_deref(), Some("Erika Mustermann (Bob)"));
    assert_eq!(f.version, 4);
    // only inbox/<user>/ files exist below the shared folder
    for file in files_below(&fx.shared) {
        assert!(file.starts_with("EU-Data-Explorer/inbox"), "{file:?}");
    }
}

// ------------------------------------------------------------------------- decisions

fn dump(fx: &Fx) -> Value {
    py(&["dump", fx.master.to_str().unwrap()], None)
}

/// Decisions through the Rust changeset + Python ingest end in exactly the state that applying
/// the same decisions directly in Python gives (same code path the operator CLI uses).
#[test]
fn decisions_through_changesets_match_the_python_decisions_exactly() {
    let Some(via_changeset) = setup() else { return };
    let direct = setup().unwrap();
    let snap = via_changeset.snapshot("snap1.sqlite3");
    let (p2, p4, p5, p6, j1) = (
        id_of(&snap, "proposals", "p2"),
        id_of(&snap, "proposals", "p4"),
        id_of(&snap, "proposals", "p5"),
        id_of(&snap, "proposals", "p6"),
        id_of(&snap, "projects", "j1"),
    );
    let c_resub: String = snap
        .query_row(
            "SELECT id FROM match_candidates WHERE status='open' AND kind='resubmission'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    let c_stale: String = snap
        .query_row(
            "SELECT id FROM match_candidates WHERE status='open' AND kind='same_proposal'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    // two more open candidates on both databases (the fixture has none that merges cleanly)
    let extra = format!(
        "INSERT INTO match_candidates (id, kind, left_id, right_id, score, evidence_json, status, created_at) VALUES \
         ('00000000-0000-4000-8000-00000000e001','same_proposal','{p5}','{p6}',0.9,'{{\"pi_equal\":true}}','open','2026-03-01T08:00:00Z'), \
         ('00000000-0000-4000-8000-00000000e002','proposal_project','{p2}','{j1}',0.4,'{{\"call_equal\":true}}','open','2026-03-01T08:00:00Z');"
    );
    via_changeset.sql(&extra);
    direct.sql(&extra);
    let snap = via_changeset.snapshot("snap1b.sqlite3");
    let (c_merge, c_reject) = (
        "00000000-0000-4000-8000-00000000e001",
        "00000000-0000-4000-8000-00000000e002",
    );

    // The user works through the list: accept merge, reject duplicate, accept resubmission,
    // accept a candidate whose records are already one (conflict), plus a manual match.
    let groups = list_open_candidates(&snap, None).unwrap();
    let stale = groups
        .iter()
        .flat_map(|g| &g.candidates)
        .find(|c| c.id == c_stale)
        .unwrap();
    assert!(
        stale.already_merged,
        "the fixture candidate p2/p3: p3 is merged into p2"
    );
    let mut queue = via_changeset.queue("alice");
    {
        let mut ed = Editor::new(&snap, &mut queue, 1);
        ed.decide_match(c_merge, Decision::Accept).unwrap();
        ed.decide_match(c_reject, Decision::Reject).unwrap();
        ed.decide_match(&c_resub, Decision::Accept).unwrap();
        ed.decide_match(&c_stale, Decision::Accept).unwrap();
        ed.create_match(MatchKind::Duplicate, &p4, &p2, Some("same title"))
            .unwrap();
    }
    let written = queue.flush(&via_changeset.shared, "0.0.2").unwrap();
    assert_valid_file(&written.written[0].path);
    assert_eq!(statuses(&via_changeset.ingest()), vec!["partial"]);

    let ops = json!([
        {"op": "decide_match", "candidate_id": c_merge, "decision": "accept", "base_status": "open"},
        {"op": "decide_match", "candidate_id": c_reject, "decision": "reject", "base_status": "open"},
        {"op": "decide_match", "candidate_id": c_resub, "decision": "accept", "base_status": "open"},
        {"op": "decide_match", "candidate_id": c_stale, "decision": "accept", "base_status": "open"},
        {"op": "create_match", "kind": "duplicate", "left_id": p4, "right_id": p2, "note": "same title"},
    ]);
    let direct_results = py(
        &["direct", direct.master.to_str().unwrap(), "alice"],
        Some(&ops.to_string()),
    );
    assert_eq!(direct_results[3]["status"], "conflict");
    let direct_conflicts: Vec<usize> = (0..5)
        .filter(|i| direct_results[*i]["status"] == "conflict")
        .collect();
    assert!(
        direct_conflicts.len() < 5 && direct_conflicts.contains(&3),
        "{direct_results}"
    );

    // identical final state (candidates, merges, hidden records, links, values)
    assert_eq!(dump(&via_changeset), dump(&direct));

    // and the app understands it: everything cleared except the one conflicting decision
    let after = via_changeset.snapshot("snap2.sqlite3");
    let r = reconcile(&after, &mut queue).unwrap();
    assert_eq!(
        (r.cleared, r.conflicts),
        (5 - direct_conflicts.len(), direct_conflicts.len())
    );
    let views = conflict_views(&after, &queue).unwrap();
    assert_eq!(views.len(), direct_conflicts.len());
    for (view, index) in views.iter().zip(&direct_conflicts) {
        assert_eq!(
            view.reason,
            direct_results[*index]["reason"].as_str().unwrap(),
            "the app shows the operator's reason verbatim"
        );
    }
    assert!(views
        .iter()
        .any(|v| v.candidate.as_ref().is_some_and(|c| c.id == c_stale)));

    // merged record: hidden in the list, old id resolves to the survivor
    let merges = list_merges(&after, false).unwrap();
    let merge = merges
        .iter()
        .find(|m| m.candidate_id.as_deref() == Some(c_merge))
        .expect("the accepted candidate produced a merge");
    let (survivor, absorbed) = (
        merge.survivor.as_ref().unwrap().id.clone(),
        merge.merged.as_ref().unwrap().id.clone(),
    );
    assert!([&p5, &p6].contains(&&survivor) && [&p5, &p6].contains(&&absorbed));
    let resolved = resolve_record(&after, EntityType::Proposal, &absorbed)
        .unwrap()
        .unwrap();
    assert_eq!(resolved.id, survivor);
    assert_eq!(resolved.redirected_from.as_deref(), Some(absorbed.as_str()));
    let ctx = Context::load(&after, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    let query = ctx.parse_query(&[], 500).unwrap();
    let page = run_query(&after, &query, &ctx, false).unwrap();
    let listed: Vec<&str> = page.rows.iter().map(|r| r.id.as_str()).collect();
    assert!(!listed.contains(&absorbed.as_str()) && listed.contains(&survivor.as_str()));
    let detail = record_detail(&after, EntityType::Proposal, &absorbed, None)
        .unwrap()
        .unwrap();
    assert_eq!(detail.id, survivor);
    // decided candidates leave the open list
    let open: Vec<String> = list_open_candidates(&after, None)
        .unwrap()
        .into_iter()
        .flat_map(|g| g.candidates)
        .map(|c| c.id)
        .collect();
    assert!(!open.contains(&c_merge.to_string()) && !open.contains(&c_resub));

    // undo: queue, ingest, record is visible again, the candidate stays decided
    let mut ed = Editor::new(&after, &mut queue, 2);
    let merge_id = merge.id.clone();
    ed.undo_merge(&merge_id).unwrap();
    queue.flush(&via_changeset.shared, "0.0.2").unwrap();
    assert_eq!(statuses(&via_changeset.ingest()), vec!["applied"]);
    let undone = via_changeset.snapshot("snap3.sqlite3");
    assert_eq!(reconcile(&undone, &mut queue).unwrap().cleared, 1);
    let page = run_query(
        &undone,
        &ctx.parse_query(&[], 500).unwrap(),
        &Context::load(&undone, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap(),
        false,
    )
    .unwrap();
    assert!(page.rows.iter().any(|r| r.id == absorbed));
    assert!(resolve_record(&undone, EntityType::Proposal, &absorbed)
        .unwrap()
        .unwrap()
        .redirected_from
        .is_none());
    let status: String = undone
        .query_row(
            "SELECT status FROM match_candidates WHERE id = ?1",
            [c_merge],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(
        status, "rejected",
        "after an undo the pair is not suggested again (A3)"
    );
}

#[test]
fn a_candidate_decided_by_someone_else_first_is_a_conflict_for_the_second_user() {
    let Some(fx) = setup() else { return };
    let seen = fx.snapshot("snap1.sqlite3");
    let c_resub: String = seen
        .query_row(
            "SELECT id FROM match_candidates WHERE status='open' AND kind='resubmission'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    let mut alice = fx.queue("alice");
    let mut bob = fx.queue("bob");
    Editor::new(&seen, &mut alice, 1)
        .decide_match(&c_resub, Decision::Accept)
        .unwrap();
    Editor::new(&seen, &mut bob, 1)
        .decide_match(&c_resub, Decision::Reject)
        .unwrap();
    alice.flush(&fx.shared, "0.0.2").unwrap();
    std::thread::sleep(Duration::from_millis(1100));
    bob.flush(&fx.shared, "0.0.2").unwrap();
    assert_eq!(statuses(&fx.ingest()), vec!["applied", "conflict"]);
    let after = fx.snapshot("snap2.sqlite3");
    assert_eq!(reconcile(&after, &mut alice).unwrap().cleared, 1);
    assert_eq!(reconcile(&after, &mut bob).unwrap().conflicts, 1);
    let views = conflict_views(&after, &bob).unwrap();
    assert!(
        views[0].reason.contains("already accepted by alice"),
        "{}",
        views[0].reason
    );
    assert_eq!(
        views[0].candidate.as_ref().unwrap().status,
        CandidateStatus::Accepted
    );
    assert_eq!(views[0].decision, Some(Decision::Reject));
}

// ------------------------------------------------------------------------- PI and overlay

#[test]
fn bulk_pi_goes_through_the_ingest_and_pi_missing_matches_the_query_layer() {
    let Some(fx) = setup() else { return };
    let snap = fx.snapshot("snap1.sqlite3");
    let ctx = Context::load(&snap, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    let pi_column = "field:pi";
    let list = |conn: &Connection, queue: &PendingQueue| {
        let ctx = Context::load(conn, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
        let query = ctx
            .parse_query(&[("columns".into(), format!("acronym,{pi_column}"))], 500)
            .unwrap();
        let page = run_query(conn, &query, &ctx, false).unwrap();
        (overlay_page(&ctx, &page, queue), page)
    };
    let queue = fx.queue("alice");
    let (_, page) = list(&snap, &queue);
    // "PI missing" = rows whose PI cell is empty in the query layer
    let missing_by_query: Vec<String> = {
        let mut v: Vec<String> = page
            .rows
            .iter()
            .filter(|r| r.cells[1] == Cell::Null)
            .map(|r| r.id.clone())
            .collect();
        v.sort();
        v
    };
    let missing = pi_missing_ids(&snap, EntityType::Proposal, fixture_db::ORG, None).unwrap();
    assert!(!missing.is_empty());
    assert_eq!(missing, missing_by_query);
    let _ = ctx;

    // bulk entry for all of them: one changeset, one set_value per row
    let mut queue = fx.queue("alice");
    let outcome = Editor::new(&snap, &mut queue, 1)
        .set_pi(EntityType::Proposal, &missing, "Beispiel, Max")
        .unwrap();
    assert_eq!(outcome.queued, missing.len());
    // overlay shows the pending value, the list itself is unchanged
    let (overlaid, plain) = list(&snap, &queue);
    for row in &overlaid.rows {
        let before = plain.rows.iter().find(|r| r.id == row.id).unwrap();
        if missing.contains(&row.id) {
            assert_eq!(row.cells[1], Cell::Text("Beispiel, Max".into()));
            assert_eq!(row.pending.len(), 1);
        } else {
            assert_eq!(row.cells, before.cells);
        }
    }
    assert!(
        pi_missing_ids(&snap, EntityType::Proposal, fixture_db::ORG, Some(&queue))
            .unwrap()
            .is_empty()
    );
    let report = queue.flush(&fx.shared, "0.0.2").unwrap();
    assert_eq!(report.written.len(), 1);
    assert_eq!(
        assert_valid_file(&report.written[0].path).operations.len(),
        missing.len()
    );
    assert_eq!(statuses(&fx.ingest()), vec!["applied"]);
    let after = fx.snapshot("snap2.sqlite3");
    assert_eq!(
        reconcile(&after, &mut queue).unwrap().cleared,
        missing.len()
    );
    assert!(
        pi_missing_ids(&after, EntityType::Proposal, fixture_db::ORG, None)
            .unwrap()
            .is_empty()
    );
}

#[test]
fn pi_missing_is_a_paged_filter_on_top_of_the_unchanged_query() {
    let Some(fx) = setup() else { return };
    let snap = fx.snapshot("snap1.sqlite3");
    let ctx = Context::load(&snap, Entity::Proposals, fixture_db::ORG, fixture_db::TZ).unwrap();
    let params = |page: &str| {
        vec![
            ("columns".to_string(), "acronym,field:pi".to_string()),
            ("sort".to_string(), "acronym".to_string()),
            ("dir".to_string(), "asc".to_string()),
            ("page_size".to_string(), "1".to_string()),
            ("page".to_string(), page.to_string()),
        ]
    };
    let mut queue = fx.queue("alice");
    let first = pi_missing_page(&snap, &ctx, &params("1"), Some(&queue));
    let all: Vec<String> =
        pi_missing_ids(&snap, EntityType::Proposal, fixture_db::ORG, None).unwrap();
    assert_eq!(first.total as usize, all.len());
    assert!(
        all.len() >= 2,
        "the fixture must need two pages for this test"
    );
    assert_eq!(first.rows.len(), 1);
    assert!(first.rows.iter().all(|r| r.cells[1] == Cell::Null));
    let second = pi_missing_page(&snap, &ctx, &params("2"), Some(&queue));
    let mut seen: Vec<String> = first
        .rows
        .iter()
        .chain(&second.rows)
        .map(|r| r.id.clone())
        .collect();
    seen.sort();
    assert!(seen.iter().all(|id| all.contains(id)) && seen.len() == 2);
    // the order is the query's order (acronym ascending), not the id order
    let acronyms: Vec<String> = first
        .rows
        .iter()
        .chain(&second.rows)
        .map(|r| format!("{:?}", r.cells[0]))
        .collect();
    let mut sorted = acronyms.clone();
    sorted.sort();
    assert_eq!(acronyms, sorted);
    // entering a PI removes the row from the filtered list
    let victim = first.rows[0].id.clone();
    Editor::new(&snap, &mut queue, 1)
        .set_pi(
            EntityType::Proposal,
            std::slice::from_ref(&victim),
            "Someone, New",
        )
        .unwrap();
    let after = pi_missing_page(&snap, &ctx, &params("1"), Some(&queue));
    assert_eq!(after.total as usize, all.len() - 1);
    assert!(after.rows.iter().all(|r| r.id != victim));
}

fn pi_missing_page(
    conn: &Connection,
    ctx: &Context,
    params: &[(String, String)],
    queue: Option<&PendingQueue>,
) -> explorer_core::query::Page {
    let query = ctx.parse_query(params, 50).unwrap();
    run_query_pi_missing(conn, &query, ctx, queue).unwrap()
}

#[test]
fn normalise_pi_is_identical_to_python() {
    if setup().is_none() {
        return;
    }
    let probes = [
        "Prof. Dr. Max Beispiel",
        "Beispiel, Max",
        "Müller",
        "Mueller",
        "MÜLLER-Schmidt, Ann-Kathrin",
        "  ",
        "",
        "Dr.",
        "José Núñez",
        "STRASSE Straße",
        "ǅungla",
        "Ａｌｉｃｅ Ｗｏｎｄｅｒ",
        "Ὀδυσσεύς ὈΔΥΣΣΕΎΣ",
        "σοφός ΣΟΦΟΣ",
        "ß",
        "İstanbul",
        "ﬁnn Ångström",
        "Dr. rer. nat. habil. A. B. C.",
        "O'Brien, Pat",
        "van der Berg, Jan",
        "李 小龍",
        "Ольга Иванова",
        "x_y z-w",
        "a,b,c",
        "Prof Dr",
        "Mrs. Em Hc",
        "Ⓐlice",
        "①Alice",
        "naïve café",
        "ǆ",
        "ŉ",
        "Ǆ",
        "ﷺ",
        "Ａ",
    ];
    let python = py(
        &["normalise"],
        Some(&serde_json::to_string(&probes[..]).unwrap()),
    );
    for (probe, expected) in probes.iter().zip(python.as_array().unwrap()) {
        let rust = normalise_pi(probe);
        assert_eq!(rust.as_deref(), expected.as_str(), "probe {probe:?}");
    }
}

// ------------------------------------------------------------------------- add_choices (v1.2)

fn choices(conn: &Connection, field: &str) -> Vec<String> {
    explorer_core::fields::find_field(conn, field)
        .unwrap()
        .unwrap()
        .choices
        .unwrap()
}

#[test]
fn add_choices_through_the_ingest_ends_in_the_state_the_app_predicted() {
    let Some(fx) = setup() else { return };
    let snap = fx.snapshot("snap1.sqlite3");
    let p1 = id_of(&snap, "proposals", "p1");
    let prio = field_id(&snap, "proposal", "priority");
    let to_vec = |l: &[&str]| l.iter().map(|s| s.to_string()).collect::<Vec<_>>();

    let mut alice = fx.queue("alice");
    let new_field;
    {
        let mut ed = Editor::new(&snap, &mut alice, 1);
        assert_eq!(
            ed.add_choices(&prio, &to_vec(&["urgent", "low", "blocked"]))
                .unwrap(),
            to_vec(&["urgent", "blocked"])
        );
        ed.set_value_from_input(EntityType::Proposal, &p1, &prio, "urgent")
            .unwrap();
        new_field = ed
            .define_field(explorer_core::edit::NewField {
                entity_type: EntityType::Project,
                key: "stage".into(),
                label: "Stage".into(),
                field_type: explorer_core::changeset::FieldType::Choice,
                is_match_key: false,
                choices: Some(to_vec(&["a"])),
                team: None,
                personal: false,
            })
            .unwrap();
        ed.add_choices(&new_field, &to_vec(&["b", "a"])).unwrap();
    }
    // what the app expects the field to look like once the queue is ingested
    let predicted = record_detail(&snap, EntityType::Proposal, &p1, Some(&alice))
        .unwrap()
        .unwrap()
        .fields
        .iter()
        .find(|f| f.field.id == prio)
        .and_then(|f| f.field.choices.clone())
        .unwrap();
    let written = alice.flush(&fx.shared, "0.0.2").unwrap();
    assert_valid_file(&written.written[0].path);
    assert_eq!(statuses(&fx.ingest()), vec!["applied"]);

    let after = fx.snapshot("snap2.sqlite3");
    assert_eq!(choices(&after, &prio), predicted);
    assert_eq!(
        choices(&after, &prio),
        to_vec(&["low", "medium", "high", "urgent", "blocked"])
    );
    assert_eq!(choices(&after, &new_field), to_vec(&["a", "b"]));
    let r = reconcile(&after, &mut alice).unwrap();
    assert_eq!((r.cleared, r.conflicts), (4, 0));
    assert!(alice.is_empty());
    let detail = record_detail(&after, EntityType::Proposal, &p1, None)
        .unwrap()
        .unwrap();
    let f = detail
        .fields
        .iter()
        .find(|f| f.field.key == "priority")
        .unwrap();
    assert_eq!(f.value.as_deref(), Some("urgent"));
    // the same values again: applied with no change (idempotent), nothing is queued by the app
    let mut again = fx.queue("alice");
    assert!(Editor::new(&after, &mut again, 2)
        .add_choices(&prio, &to_vec(&["urgent"]))
        .unwrap()
        .is_empty());
}

#[test]
fn add_choices_on_a_field_archived_meanwhile_is_an_ingest_conflict_the_app_shows() {
    let Some(fx) = setup() else { return };
    let snap = fx.snapshot("snap1.sqlite3");
    let prio = field_id(&snap, "proposal", "priority");
    let mut alice = fx.queue("alice");
    Editor::new(&snap, &mut alice, 1)
        .add_choices(&prio, &["urgent".to_string()])
        .unwrap();
    alice.flush(&fx.shared, "0.0.2").unwrap();
    fx.sql("UPDATE field_definitions SET archived_at='2026-04-01T00:00:00Z' WHERE key='priority'");
    assert_eq!(statuses(&fx.ingest()), vec!["conflict"]);
    let after = fx.snapshot("snap2.sqlite3");
    assert_eq!(choices(&after, &prio), vec!["low", "medium", "high"]);
    let r = reconcile(&after, &mut alice).unwrap();
    assert_eq!((r.cleared, r.conflicts), (0, 1));
    let views = conflict_views(&after, &alice).unwrap();
    assert_eq!(views[0].reason, "field is archived");
}

#[test]
fn the_list_answer_overlays_pending_values_and_serves_the_pi_missing_filter() {
    use explorer_core::editing_view::answer_query;
    use explorer_core::query::view::QueryRequest;
    let Some(fx) = setup() else { return };
    let snap = fx.snapshot("snap1.sqlite3");
    let mut queue = fx.queue("alice");
    let request = |value: Value| -> QueryRequest { serde_json::from_value(value).unwrap() };
    let plain = |r: &QueryRequest, missing: bool, q: Option<&PendingQueue>| {
        answer_query(&snap, r, fixture_db::ORG, false, missing, q).unwrap()
    };
    // exactly what the UI sends for "select all": no columns, a large page
    let all = request(json!({"entity": "proposals", "columns": [], "page_size": 500}));
    let before = plain(&all, true, Some(&queue));
    assert!(before.view.total >= 2, "the fixture needs two PI-less rows");
    assert_eq!(before.view.rows.len() as u64, before.view.total);

    let victim = before.view.rows[0].id.clone();
    Editor::new(&snap, &mut queue, 1)
        .set_pi(
            EntityType::Proposal,
            std::slice::from_ref(&victim),
            "Someone, New",
        )
        .unwrap();
    // the filtered list drops the row at once, the total follows
    let after = plain(&all, true, Some(&queue));
    assert_eq!(after.view.total, before.view.total - 1);
    assert!(after.view.rows.iter().all(|r| r.id != victim));

    // the plain list keeps the row, shows the pending PI in its cell and reports the mark
    let listed = request(
        json!({"entity": "proposals", "columns": ["acronym", "field:pi"], "page_size": 500}),
    );
    let list = plain(&listed, false, Some(&queue));
    let pi_col = list
        .view
        .columns
        .iter()
        .position(|c| c == "field:pi")
        .unwrap();
    let row = list.view.rows.iter().find(|r| r.id == victim).unwrap();
    assert_eq!(row.cells[pi_col], Cell::Text("Someone, New".into()));
    assert!(list
        .pending
        .iter()
        .any(|m| m.row == victim && m.column == "field:pi"));
    // without a queue nothing is marked
    assert!(plain(&listed, false, None).pending.is_empty());
    // paging of the filtered list
    let page2 = plain(
        &request(json!({"entity": "proposals", "columns": ["acronym"], "page_size": 1, "page": 2})),
        true,
        Some(&queue),
    );
    assert_eq!(page2.view.rows.len(), usize::from(after.view.total >= 2));
    assert_eq!(page2.view.total, after.view.total);
}
