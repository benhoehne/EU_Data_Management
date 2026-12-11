//! Match review (plan B6a): open candidates with evidence, decisions, manual matches, undo,
//! and the resolution of merged records.
//!
//! Read side: everything comes from the snapshot (`match_candidates`, `merge_log`, the record
//! tables) and the local queue (pending decisions are marked, never applied locally). Write
//! side: `Editor::decide_match`, `create_match`, `undo_merge` only queue contract operations;
//! the operator's ingest applies them (the first ingested decision of a candidate wins).

use rusqlite::{Connection, OptionalExtension};
use serde::Serialize;
use serde_json::Value;

use crate::changeset::{CandidateStatus, Decision, EntityType, MatchKind, Operation};
use crate::edit::Editor;
use crate::error::{Error, Result};
use crate::fields::{entity_type_from_db, pi_field, stored_value, table_exists, table_of};
use crate::pending::{EntryState, PendingEntry, PendingQueue};

const MERGE_CHAIN_LIMIT: usize = 50;

fn edit<T>(message: impl Into<String>) -> Result<T> {
    Err(Error::Edit(message.into()))
}

pub const KIND_ORDER: [MatchKind; 4] = [
    MatchKind::SameProposal,
    MatchKind::Duplicate,
    MatchKind::Resubmission,
    MatchKind::ProposalProject,
];

pub fn kind_from_db(text: &str) -> Option<MatchKind> {
    match text {
        "same_proposal" => Some(MatchKind::SameProposal),
        "duplicate" => Some(MatchKind::Duplicate),
        "resubmission" => Some(MatchKind::Resubmission),
        "proposal_project" => Some(MatchKind::ProposalProject),
        _ => None,
    }
}

/// Entity types of (left, right) of a candidate of this kind.
pub fn kind_entities(kind: MatchKind) -> (EntityType, EntityType) {
    match kind {
        MatchKind::ProposalProject => (EntityType::Proposal, EntityType::Project),
        _ => (EntityType::Proposal, EntityType::Proposal),
    }
}

/// Does accepting this kind merge the two records (instead of only linking them)?
pub fn kind_merges(kind: MatchKind) -> bool {
    matches!(kind, MatchKind::SameProposal | MatchKind::Duplicate)
}

// ----------------------------------------------------------------------------- resolution

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Resolved {
    /// The visible record (the survivor after following `merged_into`).
    pub id: String,
    /// Set when the id that was asked for is a merged (hidden) record.
    pub redirected_from: Option<String>,
}

/// Follow `merged_into` to the visible record (chain length >= 1, until NULL). `None` when the
/// record does not exist; a cyclic or absurdly long chain is an error.
pub fn resolve_record(
    conn: &Connection,
    entity: EntityType,
    entity_id: &str,
) -> Result<Option<Resolved>> {
    let sql = format!("SELECT merged_into FROM {} WHERE id = ?1", table_of(entity));
    let mut current = entity_id.to_string();
    let mut seen = vec![current.clone()];
    for _ in 0..MERGE_CHAIN_LIMIT {
        let row: Option<Option<String>> =
            conn.query_row(&sql, [&current], |r| r.get(0)).optional()?;
        match row {
            None => return Ok(None),
            Some(None) => {
                return Ok(Some(Resolved {
                    redirected_from: (current != entity_id).then(|| entity_id.to_string()),
                    id: current,
                }))
            }
            Some(Some(next)) => {
                if seen.contains(&next) {
                    return edit(format!("merge loop at {current}"));
                }
                seen.push(next.clone());
                current = next;
            }
        }
    }
    edit("merge chain too long")
}

// ----------------------------------------------------------------------------- views

/// The few facts that identify a record in a list or next to a candidate.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct RecordBrief {
    pub id: String,
    pub entity_type: EntityType,
    pub acronym: Option<String>,
    pub title: Option<String>,
    pub source_number: Option<String>,
    pub status_code: Option<String>,
    pub call_identifier: Option<String>,
    pub pi: Option<String>,
    /// Non-NULL: the record is merged away (hidden in lists).
    pub merged_into: Option<String>,
}

pub fn record_brief(
    conn: &Connection,
    entity: EntityType,
    id: &str,
) -> Result<Option<RecordBrief>> {
    let found = conn
        .query_row(
            &format!(
                "SELECT acronym, title, source_number, status_code, call_identifier, merged_into \
                 FROM {} WHERE id = ?1",
                table_of(entity)
            ),
            [id],
            |r| {
                Ok((
                    r.get::<_, Option<String>>(0)?,
                    r.get::<_, Option<String>>(1)?,
                    r.get::<_, Option<String>>(2)?,
                    r.get::<_, Option<String>>(3)?,
                    r.get::<_, Option<String>>(4)?,
                    r.get::<_, Option<String>>(5)?,
                ))
            },
        )
        .optional()?;
    let Some((acronym, title, source_number, status_code, call_identifier, merged_into)) = found
    else {
        return Ok(None);
    };
    let pi = match pi_field(conn, entity)? {
        Some(def) => stored_value(conn, entity, id, &def.id)?
            .value
            .filter(|v| !v.trim().is_empty()),
        None => None,
    };
    Ok(Some(RecordBrief {
        id: id.to_string(),
        entity_type: entity,
        acronym,
        title,
        source_number,
        status_code,
        call_identifier,
        pi,
        merged_into,
    }))
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Signal {
    pub name: String,
    pub value: Value,
}

/// A decision of this user that is waiting in the queue.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct PendingDecision {
    pub entry_id: String,
    pub decision: Decision,
    pub sent: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct CandidateView {
    pub id: String,
    pub kind: MatchKind,
    pub status: CandidateStatus,
    pub score: f64,
    /// Raw `evidence_json` as JSON (`Null` when absent or unreadable).
    pub evidence: Value,
    /// The signals that produced the score (the keys of the evidence object).
    pub signals: Vec<Signal>,
    pub left: Option<RecordBrief>,
    pub right: Option<RecordBrief>,
    /// Accepting would be a no-op conflict: both records already resolve to the same record.
    pub already_merged: bool,
    pub decided_by: Option<String>,
    pub pending: Option<PendingDecision>,
    /// True for candidates made by `create_match` (evidence `created_by_user`).
    pub created_by_user: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct CandidateGroup {
    pub kind: MatchKind,
    pub candidates: Vec<CandidateView>,
}

fn status_from_db(text: &str) -> Option<CandidateStatus> {
    match text {
        "open" => Some(CandidateStatus::Open),
        "accepted" => Some(CandidateStatus::Accepted),
        "rejected" => Some(CandidateStatus::Rejected),
        "superseded" => Some(CandidateStatus::Superseded),
        _ => None,
    }
}

struct RawCandidate {
    id: String,
    kind: MatchKind,
    left_id: String,
    right_id: String,
    score: f64,
    evidence: Option<String>,
    status: CandidateStatus,
    decided_by: Option<String>,
}

fn raw_candidates(conn: &Connection, only_id: Option<&str>) -> Result<Vec<RawCandidate>> {
    if !table_exists(conn, "match_candidates")? {
        return Ok(Vec::new());
    }
    let mut statement = conn.prepare(
        "SELECT id, kind, left_id, right_id, score, evidence_json, status, decided_by \
         FROM match_candidates WHERE (?1 IS NULL OR id = ?1) ORDER BY score DESC, id",
    )?;
    let rows = statement.query_map([only_id], |r| {
        Ok((
            r.get::<_, String>(0)?,
            r.get::<_, String>(1)?,
            r.get::<_, String>(2)?,
            r.get::<_, String>(3)?,
            r.get::<_, Option<f64>>(4)?,
            r.get::<_, Option<String>>(5)?,
            r.get::<_, String>(6)?,
            r.get::<_, Option<String>>(7)?,
        ))
    })?;
    let mut out = Vec::new();
    for row in rows {
        let (id, kind, left_id, right_id, score, evidence, status, decided_by) = row?;
        // unknown kinds/statuses of a later contract minor are ignored
        let (Some(kind), Some(status)) = (kind_from_db(&kind), status_from_db(&status)) else {
            continue;
        };
        out.push(RawCandidate {
            id,
            kind,
            left_id,
            right_id,
            score: score.unwrap_or(0.0),
            evidence,
            status,
            decided_by,
        });
    }
    Ok(out)
}

fn pending_decision(queue: Option<&PendingQueue>, candidate_id: &str) -> Option<PendingDecision> {
    let queue = queue?;
    queue
        .entries()
        .iter()
        .rev()
        .find_map(|e| match (&e.operation, &e.state) {
            (_, EntryState::Conflict(_)) => None,
            (
                Operation::DecideMatch {
                    candidate_id: c,
                    decision,
                    ..
                },
                state,
            ) if c == candidate_id => Some(PendingDecision {
                entry_id: e.id.clone(),
                decision: *decision,
                sent: matches!(state, EntryState::Sent { .. }),
            }),
            _ => None,
        })
}

fn view(
    conn: &Connection,
    queue: Option<&PendingQueue>,
    raw: RawCandidate,
) -> Result<CandidateView> {
    let (left_type, right_type) = kind_entities(raw.kind);
    let evidence: Value = raw
        .evidence
        .as_deref()
        .and_then(|e| serde_json::from_str(e).ok())
        .unwrap_or(Value::Null);
    let signals = match &evidence {
        Value::Object(map) => map
            .iter()
            .map(|(name, value)| Signal {
                name: name.clone(),
                value: value.clone(),
            })
            .collect(),
        _ => Vec::new(),
    };
    let already_merged = kind_merges(raw.kind)
        && match (
            resolve_record(conn, left_type, &raw.left_id)?,
            resolve_record(conn, right_type, &raw.right_id)?,
        ) {
            (Some(a), Some(b)) => a.id == b.id,
            _ => false,
        };
    Ok(CandidateView {
        created_by_user: evidence
            .get("created_by_user")
            .and_then(Value::as_bool)
            .unwrap_or(false),
        pending: pending_decision(queue, &raw.id),
        left: record_brief(conn, left_type, &raw.left_id)?,
        right: record_brief(conn, right_type, &raw.right_id)?,
        id: raw.id,
        kind: raw.kind,
        status: raw.status,
        score: raw.score,
        evidence,
        signals,
        already_merged,
        decided_by: raw.decided_by,
    })
}

/// Open candidates grouped by kind (fixed order `KIND_ORDER`, every kind present), each group
/// sorted by score, best first. Decisions of this user that wait in the queue are marked.
pub fn list_open_candidates(
    conn: &Connection,
    queue: Option<&PendingQueue>,
) -> Result<Vec<CandidateGroup>> {
    let mut groups: Vec<CandidateGroup> = KIND_ORDER
        .iter()
        .map(|kind| CandidateGroup {
            kind: *kind,
            candidates: Vec::new(),
        })
        .collect();
    for raw in raw_candidates(conn, None)? {
        if raw.status != CandidateStatus::Open {
            continue;
        }
        let kind = raw.kind;
        let candidate = view(conn, queue, raw)?;
        groups
            .iter_mut()
            .find(|g| g.kind == kind)
            .expect("all kinds present")
            .candidates
            .push(candidate);
    }
    Ok(groups)
}

/// Number of open candidates (sidebar badge).
pub fn open_candidate_count(conn: &Connection) -> Result<u64> {
    if !table_exists(conn, "match_candidates")? {
        return Ok(0);
    }
    Ok(conn.query_row(
        "SELECT count(*) FROM match_candidates WHERE status = 'open'",
        [],
        |r| r.get::<_, i64>(0),
    )? as u64)
}

/// One candidate of any status (e.g. to explain a conflict).
pub fn candidate(
    conn: &Connection,
    queue: Option<&PendingQueue>,
    candidate_id: &str,
) -> Result<Option<CandidateView>> {
    raw_candidates(conn, Some(candidate_id))?
        .into_iter()
        .next()
        .map(|raw| view(conn, queue, raw))
        .transpose()
}

/// A merge of the merge log.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct MergeView {
    pub id: String,
    pub entity_type: EntityType,
    pub survivor: Option<RecordBrief>,
    pub merged: Option<RecordBrief>,
    pub candidate_id: Option<String>,
    pub merged_by: Option<String>,
    pub merged_at: Option<String>,
    pub undone_at: Option<String>,
    pub undone_by: Option<String>,
}

/// Merges, newest first; reversed ones only with `include_undone`.
pub fn list_merges(conn: &Connection, include_undone: bool) -> Result<Vec<MergeView>> {
    if !table_exists(conn, "merge_log")? {
        return Ok(Vec::new());
    }
    let mut statement = conn.prepare(
        "SELECT id, entity_type, survivor_id, merged_id, candidate_id, merged_by, merged_at, \
         undone_at, undone_by FROM merge_log \
         WHERE (?1 OR undone_at IS NULL) ORDER BY merged_at DESC, id",
    )?;
    let rows = statement.query_map([include_undone], |r| {
        Ok((
            r.get::<_, String>(0)?,
            r.get::<_, String>(1)?,
            r.get::<_, String>(2)?,
            r.get::<_, String>(3)?,
            r.get::<_, Option<String>>(4)?,
            r.get::<_, Option<String>>(5)?,
            r.get::<_, Option<String>>(6)?,
            r.get::<_, Option<String>>(7)?,
            r.get::<_, Option<String>>(8)?,
        ))
    })?;
    let mut out = Vec::new();
    for row in rows {
        let (id, etype, survivor, merged, candidate_id, merged_by, merged_at, undone_at, undone_by) =
            row?;
        let Some(entity_type) = entity_type_from_db(&etype) else {
            continue;
        };
        out.push(MergeView {
            id,
            entity_type,
            survivor: record_brief(conn, entity_type, &survivor)?,
            merged: record_brief(conn, entity_type, &merged)?,
            candidate_id,
            merged_by,
            merged_at,
            undone_at,
            undone_by,
        });
    }
    Ok(out)
}

// ----------------------------------------------------------------------------- operations

fn unsent_or_sent(
    queue: &PendingQueue,
    mut matches: impl FnMut(&Operation) -> bool,
) -> Vec<&PendingEntry> {
    queue
        .entries()
        .iter()
        .filter(|e| !matches!(e.state, EntryState::Conflict(_)) && matches(&e.operation))
        .collect()
}

impl Editor<'_> {
    /// Accept or reject an open candidate. Only `open` candidates can be decided (contract
    /// `base_status` is the constant `open`). Deciding again before the flush replaces the
    /// earlier decision. Returns the id of the queue entry.
    pub fn decide_match(&mut self, candidate_id: &str, decision: Decision) -> Result<String> {
        let Some(raw) = raw_candidates(self.conn, Some(candidate_id))?
            .into_iter()
            .next()
        else {
            return edit("unknown candidate");
        };
        if raw.status != CandidateStatus::Open {
            let who = raw
                .decided_by
                .map(|w| format!(" by {w}"))
                .unwrap_or_default();
            return edit(format!(
                "candidate is already {}{who}",
                format!("{:?}", raw.status).to_lowercase()
            ));
        }
        let operation = Operation::DecideMatch {
            candidate_id: candidate_id.to_string(),
            decision,
            base_status: CandidateStatus::Open,
        };
        let same_candidate = |op: &Operation| matches!(op, Operation::DecideMatch { candidate_id: c, .. } if c == candidate_id);
        // an earlier conflict of this candidate is superseded by a fresh decision
        let stale: Vec<String> = self
            .queue
            .entries()
            .iter()
            .filter(|e| matches!(e.state, EntryState::Conflict(_)) && same_candidate(&e.operation))
            .map(|e| e.id.clone())
            .collect();
        let existing = unsent_or_sent(self.queue, same_candidate);
        if let Some(entry) = existing.last() {
            if !entry.state.is_unsent() {
                return edit("a decision for this candidate was already sent");
            }
            let id = entry.id.clone();
            self.queue.apply_batch(
                &stale,
                vec![(id.clone(), operation)],
                Vec::new(),
                self.snapshot_seq,
            )?;
            return Ok(id);
        }
        let ids = self.queue.apply_batch(
            &stale,
            Vec::new(),
            vec![(operation, None)],
            self.snapshot_seq,
        )?;
        Ok(ids.into_iter().next().expect("one id"))
    }

    /// The user found a pair the matcher missed; the author's own accepted decision on ingest.
    /// For `proposal_project` left is the proposal and right the project.
    pub fn create_match(
        &mut self,
        kind: MatchKind,
        left_id: &str,
        right_id: &str,
        note: Option<&str>,
    ) -> Result<String> {
        let (left_type, right_type) = kind_entities(kind);
        let Some(left) = resolve_record(self.conn, left_type, left_id)? else {
            return edit(format!("unknown {} {left_id}", table_of(left_type)));
        };
        let Some(right) = resolve_record(self.conn, right_type, right_id)? else {
            return edit(format!("unknown {} {right_id}", table_of(right_type)));
        };
        if left_type == right_type && left.id == right.id {
            return edit("a record cannot be matched with itself (or with one it was merged into)");
        }
        let note = note
            .map(str::trim)
            .filter(|n| !n.is_empty())
            .map(str::to_string);
        let operation = Operation::CreateMatch {
            kind,
            left_id: left.id.clone(),
            right_id: right.id.clone(),
            note,
        };
        operation.validate(0)?;
        let same_pair = |op: &Operation| {
            matches!(op, Operation::CreateMatch { kind: k, left_id: l, right_id: r, .. }
                if *k == kind && ((*l == left.id && *r == right.id)
                    || (left_type == right_type && *l == right.id && *r == left.id)))
        };
        if let Some(existing) = unsent_or_sent(self.queue, same_pair).last() {
            return Ok(existing.id.clone());
        }
        let ids =
            self.queue
                .apply_batch(&[], Vec::new(), vec![(operation, None)], self.snapshot_seq)?;
        Ok(ids.into_iter().next().expect("one id"))
    }

    /// Ask to reverse a merge (`merge_log.id`).
    pub fn undo_merge(&mut self, merge_id: &str) -> Result<String> {
        if !table_exists(self.conn, "merge_log")? {
            return edit("this snapshot has no merges");
        }
        let undone: Option<Option<String>> = self
            .conn
            .query_row(
                "SELECT undone_at FROM merge_log WHERE id = ?1",
                [merge_id],
                |r| r.get(0),
            )
            .optional()?;
        match undone {
            None => return edit("unknown merge"),
            Some(Some(_)) => return edit("this merge was already undone"),
            Some(None) => {}
        }
        let same =
            |op: &Operation| matches!(op, Operation::UndoMerge { merge_id: m } if m == merge_id);
        if let Some(existing) = unsent_or_sent(self.queue, same).last() {
            return Ok(existing.id.clone());
        }
        let ids = self.queue.apply_batch(
            &[],
            Vec::new(),
            vec![(
                Operation::UndoMerge {
                    merge_id: merge_id.to_string(),
                },
                None,
            )],
            self.snapshot_seq,
        )?;
        Ok(ids.into_iter().next().expect("one id"))
    }
}
