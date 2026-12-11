//! Rehearsal of gateway G7 (the end-to-end loop) with synthetic data only: the REAL Rust app side
//! (`PendingQueue`, `Editor`, flush to `inbox/<user>/`, `snapshot::Loader` with signature check,
//! `reconcile`, `answer_query`, `record_detail`) against the REAL Python operator side
//! (`portal-sync` phases through `ops.cycle.run_cycle`, `fields apply`, `recover --from-snapshot`,
//! publishing with a throw-away TEST key pair created inside the temp directory).
//!
//! The shared folder is `<tmp>/shared/EU-Data-Explorer/`. Pilot devices, OneDrive sync delays and
//! the UI are NOT covered (see `docs/status/G7-rehearsal.md`).
//!
//! Skipped (with a message) when no Python is available; CI sets `REQUIRE_PYTHON_PUBLISHER=1`,
//! which turns the skip into a failure. Python side: `tests/support/g7_helper.py`.

mod edit_support;
mod fixture_db;

use std::collections::BTreeSet;
use std::path::PathBuf;
use std::process::Command;
use std::time::Duration;

use edit_support::{assert_valid_file, files_below};
use explorer_core::changeset::{Decision, EntityType, MatchKind};
use explorer_core::db::open_readonly;
use explorer_core::edit::Editor;
use explorer_core::editing_view::answer_query;
use explorer_core::matches::{
    list_merges, list_open_candidates, open_candidate_count, resolve_record,
};
use explorer_core::pending::{ConflictOrigin, PendingQueue};
use explorer_core::query::detail::record_detail as project_detail;
use explorer_core::query::view::QueryRequest;
use explorer_core::query::{Cell, Context, Entity};
use explorer_core::reconcile::{
    conflict_views, reconcile, resolve_conflict, ConflictAction, Resolution,
};
use explorer_core::signing::parse_public_key;
use explorer_core::snapshot::{Loader, Source};
use rusqlite::Connection;
use semver::Version;
use serde_json::Value;

const APP_VERSION: &str = "0.0.3";

struct Rehearsal {
    _tmp: tempfile::TempDir,
    work: PathBuf,
    shared: PathBuf,
    key: Option<String>,
}

/// One app user: own queue and own snapshot cache, like one device.
struct Member {
    name: &'static str,
    queue: PendingQueue,
}

/// What a freshly loaded snapshot looks like to the app.
struct View {
    conn: Connection,
    seq: u64,
}

impl Rehearsal {
    fn new() -> Rehearsal {
        let tmp = tempfile::tempdir().unwrap();
        let work = tmp.path().to_path_buf();
        Rehearsal {
            shared: work.join("shared"),
            work,
            _tmp: tmp,
            key: None,
        }
    }

    /// Run a helper command; `None` when Python is unavailable (skip policy as elsewhere).
    fn helper(&self, cmd: &str) -> Option<Value> {
        let root = fixture_db::repo_root();
        let out = Command::new(fixture_db::python())
            // `portal_sync` must come from THIS checkout, not from an editable install elsewhere.
            .env("PYTHONPATH", root.join("sync/src"))
            .arg(root.join("explorer/crates/explorer-core/tests/support/g7_helper.py"))
            .arg(cmd)
            .arg(&self.work)
            .output();
        match out {
            Ok(out) if out.status.success() => Some(serde_json::from_slice(&out.stdout).unwrap()),
            other => {
                assert!(
                    std::env::var("REQUIRE_PYTHON_PUBLISHER").is_err(),
                    "G7 helper `{cmd}` failed but REQUIRE_PYTHON_PUBLISHER is set: {other:?}"
                );
                eprintln!("SKIPPED: G7 helper `{cmd}` unavailable: {other:?}");
                None
            }
        }
    }

    /// One operator `cycle` (all phases); returns the report. Exit code 0 is asserted.
    fn cycle(&self, cmd: &str) -> Value {
        let report = self.helper(cmd).expect("helper available after init");
        assert_eq!(report["exit_code"], 0, "{}", report["text"]);
        report
    }

    fn member(&self, name: &'static str) -> Member {
        Member {
            name,
            queue: PendingQueue::open(&self.work.join("appdata"), name).unwrap(),
        }
    }

    /// Load the current snapshot the way the app does: manifest signature, SHA-256, schema and
    /// app-version checks, local cache per user.
    fn load(&self, who: &Member) -> View {
        let public_key = parse_public_key(self.key.as_ref().expect("key")).unwrap();
        let loader = Loader {
            public_key: &public_key,
            cache_dir: self.work.join("cache").join(who.name),
            app_version: Version::parse(APP_VERSION).unwrap(),
        };
        let loaded = loader.load(&self.shared).expect("verified snapshot");
        assert_eq!(
            loaded.source,
            Source::Fresh,
            "served from the shared folder"
        );
        View {
            conn: open_readonly(&loaded.path).unwrap(),
            seq: loaded.seq,
        }
    }

    fn flush(&self, who: &mut Member) -> Vec<PathBuf> {
        let report = who.queue.flush(&self.shared, APP_VERSION).unwrap();
        report
            .written
            .iter()
            .map(|w| {
                assert_valid_file(&w.path);
                w.path.clone()
            })
            .collect()
    }
}

fn q<T: rusqlite::types::FromSql>(conn: &Connection, sql: &str, p: &[&str]) -> T {
    conn.query_row(sql, rusqlite::params_from_iter(p), |r| r.get(0))
        .unwrap()
}

fn record(conn: &Connection, entity: Entity, acronym: &str) -> String {
    q(
        conn,
        &format!("SELECT id FROM {} WHERE acronym = ?1", entity.as_str()),
        &[acronym],
    )
}

fn field(conn: &Connection, entity: &str, key: &str) -> String {
    q(
        conn,
        "SELECT id FROM field_definitions WHERE entity_type = ?1 AND key = ?2",
        &[entity, key],
    )
}

/// Stored value and version of a user field, straight from the snapshot table.
fn stored(conn: &Connection, record: &str, field: &str) -> Option<(String, i64)> {
    conn.query_row(
        "SELECT value, value_version FROM entity_field_values WHERE entity_id = ?1 AND field_id = ?2",
        [record, field],
        |r| Ok((r.get(0)?, r.get(1)?)),
    )
    .ok()
}

fn all_values(conn: &Connection) -> Vec<(String, String, Option<String>, i64)> {
    let mut st = conn
        .prepare("SELECT entity_id, field_id, value, value_version FROM entity_field_values ORDER BY 1, 2")
        .unwrap();
    st.query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)))
        .unwrap()
        .map(Result::unwrap)
        .collect()
}

/// The value the app shows in the list cell `column` of the row with this acronym
/// (`None` = the record is not in the list, e.g. hidden because merged away).
fn list_cell(
    conn: &Connection,
    entity: Entity,
    acronym: &str,
    column: &str,
) -> Option<Option<String>> {
    let request: QueryRequest = serde_json::from_value(serde_json::json!({
        "entity": entity.as_str(), "page_size": 200,
        "columns": ["acronym", "title", column],
    }))
    .unwrap();
    let answer = answer_query(conn, &request, fixture_db::ORG, false, false, None).unwrap();
    let text = |c: &Cell| match c {
        Cell::Text(t) => Some(t.clone()),
        Cell::Null => None,
        other => Some(format!("{other:?}")),
    };
    let ix = |key: &str| answer.view.columns.iter().position(|c| c == key).unwrap();
    answer
        .view
        .rows
        .iter()
        .find(|row| text(&row.cells[ix("acronym")]).as_deref() == Some(acronym))
        .map(|row| text(&row.cells[ix(column)]))
}

fn titles(conn: &Connection, entity: Entity) -> BTreeSet<String> {
    let request: QueryRequest = serde_json::from_value(serde_json::json!({
        "entity": entity.as_str(), "page_size": 200, "columns": ["acronym"],
    }))
    .unwrap();
    let answer = answer_query(conn, &request, fixture_db::ORG, false, false, None).unwrap();
    answer
        .view
        .rows
        .iter()
        .filter_map(|r| match &r.cells[0] {
            Cell::Text(t) => Some(t.clone()),
            _ => None,
        })
        .collect()
}

/// Inspector of a project: (value, inherited_from) of one user field.
fn project_field(conn: &Connection, project: &str, key: &str) -> (Option<String>, Option<String>) {
    let ctx = Context::load(conn, Entity::Projects, fixture_db::ORG, fixture_db::TZ).unwrap();
    let detail = project_detail(conn, &ctx, project).unwrap();
    let f = detail
        .user_fields
        .into_iter()
        .find(|f| f.key == key)
        .unwrap_or_else(|| panic!("project field {key}"));
    (f.value, f.inherited_from)
}

fn applied_statuses(conn: &Connection) -> Vec<(String, String)> {
    let mut st = conn
        .prepare("SELECT author, status FROM applied_changesets ORDER BY applied_at, author")
        .unwrap();
    st.query_map([], |r| Ok((r.get(0)?, r.get(1)?)))
        .unwrap()
        .map(Result::unwrap)
        .collect()
}

fn wait_for_next_second() {
    // changeset `created_at` has a resolution of 1 s and the operator applies in that order
    std::thread::sleep(Duration::from_millis(1100));
}

#[test]
fn g7_loop_rehearsal() {
    let mut rh = Rehearsal::new();

    // ---------------------------------------------------------------- 1. operator: master + fields
    let Some(init) = rh.helper("init") else {
        return;
    };
    assert_eq!(init["exit_code"], 0, "{}", init["text"]);
    assert_eq!(init["published"], 1);
    assert_eq!(init["fields_apply"].as_array().unwrap().len(), 4, "{init}");
    rh.key = Some(init["public_key"].as_str().unwrap().to_string());

    let mut alice = rh.member("alice");
    let mut bob = rh.member("bob");

    // ---------------------------------------------------------------- 2. A edits, B edits the same text
    let v1 = rh.load(&alice);
    assert_eq!(v1.seq, 1);
    assert_eq!(
        open_candidate_count(&v1.conn).unwrap(),
        0,
        "no PI, no candidate yet"
    );
    let (alpha, solar, wind) = (
        record(&v1.conn, Entity::Proposals, "ALPHA"),
        record(&v1.conn, Entity::Proposals, "SOLARNET"),
        record(&v1.conn, Entity::Proposals, "SOLARGRID"),
    );
    let solar_prj = record(&v1.conn, Entity::Projects, "SOLARPRJ");
    let (review, remark, pi) = (
        field(&v1.conn, "proposal", "review_state"),
        field(&v1.conn, "proposal", "remark"),
        field(&v1.conn, "proposal", "pi"),
    );
    let v1b = rh.load(&bob);
    assert_eq!(
        v1b.seq, 1,
        "B sees the same snapshot (old version of the text)"
    );

    let before_app: BTreeSet<PathBuf> = files_below(&rh.shared).into_iter().collect();
    {
        let mut ed = Editor::new(&v1.conn, &mut alice.queue, v1.seq);
        ed.set_value_from_input(EntityType::Proposal, &alpha, &review, "in_review")
            .unwrap();
        ed.set_value_from_input(EntityType::Proposal, &alpha, &remark, "A: first remark")
            .unwrap();
        // the choice is validated against the field's choices
        assert!(ed
            .set_value_from_input(EntityType::Proposal, &alpha, &review, "nonsense")
            .is_err());
    }
    Editor::new(&v1b.conn, &mut bob.queue, v1b.seq)
        .set_value_from_input(EntityType::Proposal, &alpha, &remark, "B: second remark")
        .unwrap();
    rh.flush(&mut alice);
    wait_for_next_second();
    rh.flush(&mut bob);
    // the app wrote only below inbox/<user>/
    let after_app: BTreeSet<PathBuf> = files_below(&rh.shared).into_iter().collect();
    let new: Vec<_> = after_app.difference(&before_app).collect();
    assert_eq!(new.len(), 2, "{new:?}");
    for file in new {
        assert!(file.starts_with("EU-Data-Explorer/inbox"), "{file:?}");
    }

    // ---------------------------------------------------------------- 3. cycle: A applied, B conflict
    let report = rh.cycle("cycle");
    assert_eq!(report["published"], 2);
    let v2 = rh.load(&alice);
    assert_eq!(v2.seq, 2);
    assert_eq!(
        applied_statuses(&v2.conn),
        vec![
            ("alice".into(), "applied".into()),
            ("bob".into(), "conflict".into())
        ]
    );
    let r = reconcile(&v2.conn, &mut alice.queue).unwrap();
    assert_eq!((r.cleared, r.conflicts), (2, 0));
    assert!(alice.queue.is_empty());
    assert_eq!(
        stored(&v2.conn, &alpha, &review),
        Some(("in_review".into(), 1))
    );
    assert_eq!(
        stored(&v2.conn, &alpha, &remark),
        Some(("A: first remark".into(), 1))
    );

    let r = reconcile(&v2.conn, &mut bob.queue).unwrap();
    assert_eq!((r.cleared, r.conflicts), (0, 1));
    let views = conflict_views(&v2.conn, &bob.queue).unwrap();
    assert_eq!(views.len(), 1);
    let c = &views[0];
    assert_eq!(c.origin, ConflictOrigin::Ingest);
    assert!(c.reason.contains("base_value_version"), "{}", c.reason);
    // base = what B saw (nothing was entered yet), yours, current = A's value
    assert_eq!(c.base, None);
    assert_eq!(c.yours.as_deref(), Some("B: second remark"));
    let current = c.current.as_ref().unwrap();
    assert_eq!(current.value.as_deref(), Some("A: first remark"));
    assert_eq!(
        (current.version, current.updated_by.as_deref()),
        (1, Some("alice"))
    );
    let entry = c.entry_id.clone();
    assert_eq!(
        resolve_conflict(
            &v2.conn,
            &mut bob.queue,
            &entry,
            ConflictAction::ReapplyOnCurrent,
            v2.seq
        )
        .unwrap(),
        Resolution::Requeued
    );
    rh.flush(&mut bob);
    rh.cycle("cycle");
    let v3 = rh.load(&bob);
    assert_eq!(v3.seq, 3);
    assert_eq!(reconcile(&v3.conn, &mut bob.queue).unwrap().cleared, 1);
    assert!(bob.queue.is_empty());
    assert_eq!(
        stored(&v3.conn, &alpha, &remark),
        Some(("B: second remark".into(), 2))
    );
    assert_eq!(
        list_cell(&v3.conn, Entity::Proposals, "ALPHA", "field:remark"),
        Some(Some("B: second remark".into()))
    );

    // ---------------------------------------------------------------- 4. PIs -> candidate -> accept -> merge
    {
        let mut ed = Editor::new(&v3.conn, &mut alice.queue, v3.seq);
        let out = ed
            .set_pi(
                EntityType::Proposal,
                &[solar.clone(), wind.clone()],
                "Beispiel, Eva",
            )
            .unwrap();
        assert_eq!(out.queued, 2);
        ed.set_value_from_input(EntityType::Proposal, &solar, &remark, "solar remark")
            .unwrap();
        ed.set_value_from_input(EntityType::Proposal, &wind, &remark, "wind remark")
            .unwrap();
        ed.set_value_from_input(EntityType::Proposal, &wind, &review, "done")
            .unwrap();
    }
    rh.flush(&mut alice);
    let report = rh.cycle("cycle");
    assert!(
        report["phases"][3]["detail"]
            .as_str()
            .unwrap()
            .contains("duplicate=1"),
        "{}",
        report["text"]
    );
    let v4 = rh.load(&bob);
    assert_eq!(v4.seq, 4);
    assert_eq!(reconcile(&v4.conn, &mut alice.queue).unwrap().cleared, 5);
    let groups = list_open_candidates(&v4.conn, None).unwrap();
    let candidates: Vec<_> = groups.iter().flat_map(|g| &g.candidates).collect();
    assert_eq!(candidates.len(), 1);
    let cand = candidates[0];
    assert_eq!(cand.kind, MatchKind::Duplicate);
    let pair: BTreeSet<_> = [
        cand.left.as_ref().unwrap().id.clone(),
        cand.right.as_ref().unwrap().id.clone(),
    ]
    .into_iter()
    .collect();
    assert_eq!(pair, BTreeSet::from([solar.clone(), wind.clone()]));
    let pre_merge = all_values(&v4.conn);
    let cand_id = cand.id.clone();

    Editor::new(&v4.conn, &mut bob.queue, v4.seq)
        .decide_match(&cand_id, Decision::Accept)
        .unwrap();
    rh.flush(&mut bob);
    rh.cycle("cycle");
    let v5 = rh.load(&alice);
    assert_eq!(v5.seq, 5);
    assert_eq!(reconcile(&v5.conn, &mut bob.queue).unwrap().cleared, 1);
    let merges = list_merges(&v5.conn, false).unwrap();
    assert_eq!(merges.len(), 1);
    let merge = &merges[0];
    assert_eq!(merge.merged_by.as_deref(), Some("bob"));
    // the record with the portal number survives (merge.py `choose_survivor`)
    assert_eq!(merge.survivor.as_ref().unwrap().id, solar);
    assert_eq!(merge.merged.as_ref().unwrap().id, wind);
    let merge_id = merge.id.clone();
    // the old id resolves to the survivor; the merged record is hidden for everyone
    assert_eq!(
        resolve_record(&v5.conn, EntityType::Proposal, &wind)
            .unwrap()
            .unwrap()
            .id,
        solar
    );
    assert!(!titles(&v5.conn, Entity::Proposals).contains("SOLARGRID"));
    // user fields of both records are preserved: non-colliding moved to the survivor, the
    // collision keeps the survivor's value and the discarded one stays on the absorbed record
    assert_eq!(stored(&v5.conn, &solar, &remark).unwrap().0, "solar remark");
    assert_eq!(stored(&v5.conn, &solar, &review).unwrap().0, "done");
    assert_eq!(stored(&v5.conn, &solar, &pi).unwrap().0, "Beispiel, Eva");
    assert_eq!(stored(&v5.conn, &wind, &remark).unwrap().0, "wind remark");
    assert_eq!(
        q::<i64>(
            &v5.conn,
            "SELECT COUNT(*) FROM edit_log WHERE op = 'merge_field_conflict'",
            &[]
        ),
        1
    );
    // the project linked by number shows the survivor's values through carry-over
    let link: String = q(
        &v5.conn,
        "SELECT proposal_id FROM proposal_project_links WHERE project_id = ?1",
        &[&solar_prj],
    );
    assert_eq!(link, solar);
    assert_eq!(
        project_field(&v5.conn, &solar_prj, "remark"),
        (Some("solar remark".into()), Some(solar.clone()))
    );
    assert_eq!(
        project_field(&v5.conn, &solar_prj, "review_state"),
        (Some("done".into()), Some(solar.clone()))
    );
    assert_eq!(
        list_cell(&v5.conn, Entity::Projects, "SOLARPRJ", "field:review_state"),
        Some(Some("done".into()))
    );

    // ---------------------------------------------------------------- 5. undo the merge
    Editor::new(&v5.conn, &mut alice.queue, v5.seq)
        .undo_merge(&merge_id)
        .unwrap();
    rh.flush(&mut alice);
    rh.cycle("cycle");
    let v6 = rh.load(&bob);
    assert_eq!(v6.seq, 6);
    assert_eq!(reconcile(&v6.conn, &mut alice.queue).unwrap().cleared, 1);
    assert!(list_merges(&v6.conn, false).unwrap().is_empty());
    let undone = list_merges(&v6.conn, true).unwrap();
    assert_eq!(undone.len(), 1);
    assert_eq!(undone[0].undone_by.as_deref(), Some("alice"));
    let names = titles(&v6.conn, Entity::Proposals);
    assert!(
        names.contains("SOLARNET") && names.contains("SOLARGRID"),
        "{names:?}"
    );
    assert_eq!(
        all_values(&v6.conn),
        pre_merge,
        "user data exactly as before the merge"
    );
    assert_eq!(
        resolve_record(&v6.conn, EntityType::Proposal, &wind)
            .unwrap()
            .unwrap()
            .id,
        wind
    );
    // the carry-over follows: the project shows the survivor's own values again
    assert_eq!(
        project_field(&v6.conn, &solar_prj, "review_state"),
        (None, None)
    );
    // the pair is not suggested again, also not after another cycle
    rh.cycle("cycle");
    let v6b = rh.load(&bob);
    assert_eq!(open_candidate_count(&v6b.conn).unwrap(), 0);
    let status: String = q(
        &v6b.conn,
        "SELECT status FROM match_candidates WHERE id = ?1",
        &[&cand_id],
    );
    assert_eq!(status, "rejected");
    assert_eq!(
        q::<i64>(&v6b.conn, "SELECT COUNT(*) FROM match_candidates", &[]),
        1
    );
    let before_weekly = all_values(&v6b.conn);

    // ---------------------------------------------------------------- 6. weekly fetch, changed portal data
    let report = rh.cycle("weekly");
    assert_eq!(report["phases"][2]["status"], "ok", "{}", report["text"]);
    let v7 = rh.load(&alice);
    assert_eq!(v7.seq, v6b.seq + 1);
    assert_eq!(
        all_values(&v7.conn),
        before_weekly,
        "all user fields intact"
    );
    assert_eq!(
        list_cell(&v7.conn, Entity::Proposals, "ALPHA", "title"),
        Some(Some("Alpha proposal (retitled by the portal)".into()))
    );
    assert_eq!(
        list_cell(&v7.conn, Entity::Proposals, "ALPHA", "field:remark"),
        Some(Some("B: second remark".into()))
    );
    let delta = record(&v7.conn, Entity::Proposals, "DELTA");
    let beta = record(&v7.conn, Entity::Proposals, "BETA");
    let beta_prj = record(&v7.conn, Entity::Projects, "BETAPRJ");
    let new_link: i64 = q(
        &v7.conn,
        "SELECT COUNT(*) FROM proposal_project_links WHERE proposal_id = ?1 AND project_id = ?2",
        &[&beta, &beta_prj],
    );
    assert_eq!(
        new_link, 1,
        "the project that appeared for BETA's number is linked"
    );
    assert_eq!(
        q::<i64>(&v7.conn, "SELECT COUNT(*) FROM proposal_project_links", &[]),
        2
    );
    assert_eq!(
        open_candidate_count(&v7.conn).unwrap(),
        0,
        "rejected pair stays rejected"
    );

    // ---------------------------------------------------------------- 7. add_choices by a user
    let v7b = rh.load(&bob);
    assert!(
        Editor::new(&v7b.conn, &mut bob.queue, v7b.seq)
            .set_value_from_input(EntityType::Proposal, &delta, &review, "blocked")
            .is_err(),
        "not a choice yet"
    );
    let added = Editor::new(&v7.conn, &mut alice.queue, v7.seq)
        .add_choices(&review, &["blocked".to_string()])
        .unwrap();
    assert_eq!(added, vec!["blocked".to_string()]);
    rh.flush(&mut alice);
    rh.cycle("cycle");
    let v8 = rh.load(&bob);
    assert_eq!(reconcile(&v8.conn, &mut alice.queue).unwrap().cleared, 1);
    let choices: String = q(
        &v8.conn,
        "SELECT choices_json FROM field_definitions WHERE id = ?1",
        &[&review],
    );
    assert_eq!(
        serde_json::from_str::<Vec<String>>(&choices).unwrap(),
        ["open", "in_review", "done", "blocked"]
    );
    Editor::new(&v8.conn, &mut bob.queue, v8.seq)
        .set_value_from_input(EntityType::Proposal, &delta, &review, "blocked")
        .unwrap();
    rh.flush(&mut bob);
    rh.cycle("cycle");
    let v9 = rh.load(&alice);
    assert_eq!(reconcile(&v9.conn, &mut bob.queue).unwrap().cleared, 1);
    assert_eq!(
        stored(&v9.conn, &delta, &review),
        Some(("blocked".into(), 1))
    );
    assert!(alice.queue.is_empty() && bob.queue.is_empty());

    // ---------------------------------------------------------------- 8. recover --from-snapshot
    let before = rh.helper("dump").unwrap();
    let published = v9.seq;
    let values_before = all_values(&v9.conn);
    let recovered = rh.helper("recover").unwrap();
    assert!(
        recovered["counts"]["entity_field_values"].as_u64().unwrap() > 0,
        "{recovered}"
    );
    let after_recover = rh.helper("dump").unwrap();
    assert_eq!(
        after_recover, before,
        "recovered master = master before the loss"
    );
    let report = rh.cycle("cycle");
    eprintln!("cycle after recovery: {}", report["phases"][7]["detail"]);
    let v10 = rh.load(&alice);
    assert!(
        v10.seq >= published && v10.seq <= published + 1,
        "seq {} after {published}",
        v10.seq
    );
    assert_eq!(
        all_values(&v10.conn),
        values_before,
        "no version bumps, user data unchanged"
    );
    assert_eq!(rh.helper("dump").unwrap(), before, "{}", report["text"]);
    // and a user still on the old snapshot sees nothing odd: no pending entries, no conflicts
    assert_eq!(reconcile(&v10.conn, &mut bob.queue).unwrap().conflicts, 0);

    // the operator side never needed anything outside the temp dir; the shared folder holds only
    // the manifest, snapshots and inbox folders
    for file in files_below(&rh.shared) {
        assert!(file.starts_with("EU-Data-Explorer"), "{file:?}");
    }
}
