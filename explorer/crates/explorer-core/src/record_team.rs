//! The team of a proposal or project (contract v1.8, plan B14).
//!
//! A snapshot may list `record_teams` (`entity_type`, `entity_id`, `team_key`, `version`, ...;
//! absent in older snapshots: nobody has a team). `team_key` NULL = released; a key that is not
//! in `teams` counts as **not assigned**. A project without an own team inherits the own team of
//! ONE linked proposal (not merged, latest `submission_date` (integer, NULL last), lowest id).
//!
//! [`TeamWorld`] is the one implementation of the **prediction rule** of
//! `contracts/schema.md` ("Prediction rule for `assign_team`") that the app uses: for the peer
//! overlay (`peer.rs`) and for the user's own edits (`edit.rs`). Twin of
//! `sync/src/portal_sync/services/record_teams.py`; the shared cases in
//! `contracts/fixtures/assign_team_cases.json` run against both.

use std::collections::{HashMap, HashSet};

use rusqlite::{Connection, OptionalExtension};
use serde::Serialize;

use crate::changeset::EntityType;
use crate::error::Result;
use crate::fields::{column_exists, table_exists};
use crate::teams::{is_member_with, load_teams, PendingTeam};

/// `held_operations.field_id` of a held assignment (the column is NOT NULL and published).
pub const HELD_TEAM_MARKER: &str = "__team__";

/// The own row of a record: `version` 0 = no row.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize)]
pub struct OwnTeam {
    /// The stored key (may name a team that no longer exists; see [`TeamWorld::own_known`]).
    pub team_key: Option<String>,
    pub version: u64,
    pub updated_by: Option<String>,
    pub updated_at: Option<String>,
}

/// The team everybody sees for a record, and why.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize)]
pub struct Effective {
    /// A team that exists, else `None` (unassigned).
    pub team_key: Option<String>,
    /// A project that takes the team of its linked proposal.
    pub inherited: bool,
    /// The proposal it is inherited from.
    pub from: Option<String>,
}

/// Result of the prediction rule for one `assign_team` operation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Decision {
    /// `applied` | `noop` | `conflict` | `held`
    pub status: &'static str,
    pub reason: Option<String>,
}

impl Decision {
    fn new(status: &'static str, reason: impl Into<Option<String>>) -> Self {
        Self {
            status,
            reason: reason.into(),
        }
    }
}

/// Own rows that differ from the snapshot (earlier predicted operations): `(team_key, version)`.
pub type TeamOverrides = HashMap<(EntityType, String), (Option<String>, u64)>;

/// A snapshot plus the changes predicted on top of it.
pub struct TeamWorld<'a> {
    conn: &'a Connection,
    labels: HashMap<String, String>,
    known: HashSet<String>,
    has_table: bool,
    pub overrides: TeamOverrides,
}

impl<'a> TeamWorld<'a> {
    pub fn load(conn: &'a Connection) -> Result<Self> {
        let teams = load_teams(conn)?;
        Ok(Self {
            conn,
            known: teams.iter().map(|t| t.key.clone()).collect(),
            labels: teams.into_iter().map(|t| (t.key, t.label)).collect(),
            has_table: table_exists(conn, "record_teams")?,
            overrides: TeamOverrides::new(),
        })
    }

    pub fn is_known(&self, key: &str) -> bool {
        self.known.contains(key)
    }

    pub fn label(&self, key: &str) -> String {
        self.labels.get(key).cloned().unwrap_or_else(|| key.into())
    }

    /// The own row, a predicted override first.
    pub fn own(&self, entity: EntityType, id: &str) -> Result<OwnTeam> {
        if let Some((team_key, version)) = self.overrides.get(&(entity, id.to_string())) {
            return Ok(OwnTeam {
                team_key: team_key.clone(),
                version: *version,
                ..OwnTeam::default()
            });
        }
        self.stored(entity, id)
    }

    /// The row of the snapshot, overrides ignored.
    pub fn stored(&self, entity: EntityType, id: &str) -> Result<OwnTeam> {
        if !self.has_table {
            return Ok(OwnTeam::default());
        }
        let row = self
            .conn
            .query_row(
                "SELECT team_key, version, updated_by, updated_at FROM record_teams \
                 WHERE entity_type = ?1 AND entity_id = ?2",
                [entity_name(entity), id],
                |r| {
                    Ok(OwnTeam {
                        team_key: r.get(0)?,
                        version: r.get::<_, i64>(1)?.max(0) as u64,
                        updated_by: r.get(2)?,
                        updated_at: r.get(3)?,
                    })
                },
            )
            .optional()?;
        Ok(row.unwrap_or_default())
    }

    /// The own team if the row names an existing team (an unknown key = not assigned).
    pub fn own_known(&self, entity: EntityType, id: &str) -> Result<Option<String>> {
        Ok(self
            .own(entity, id)?
            .team_key
            .filter(|key| self.known.contains(key)))
    }

    /// The proposal a project inherits from.
    pub fn linked_proposal(&self, project_id: &str) -> Result<Option<String>> {
        if !table_exists(self.conn, "proposal_project_links")? {
            return Ok(None);
        }
        // a snapshot without the column (older or miniature) orders by id only
        let order = if column_exists(self.conn, "proposals", "submission_date")? {
            "CAST(pr.submission_date AS INTEGER) DESC, pr.id"
        } else {
            "pr.id"
        };
        Ok(self
            .conn
            .query_row(
                &format!(
                    "SELECT pr.id FROM proposal_project_links l \
                     JOIN proposals pr ON pr.id = l.proposal_id \
                     WHERE l.project_id = ?1 AND pr.merged_into IS NULL \
                     ORDER BY {order} LIMIT 1"
                ),
                [project_id],
                |r| r.get::<_, String>(0),
            )
            .optional()?)
    }

    pub fn effective(&self, entity: EntityType, id: &str) -> Result<Effective> {
        if let Some(team_key) = self.own_known(entity, id)? {
            return Ok(Effective {
                team_key: Some(team_key),
                ..Effective::default()
            });
        }
        if entity == EntityType::Project {
            if let Some(proposal) = self.linked_proposal(id)? {
                if let Some(team_key) = self.own_known(EntityType::Proposal, &proposal)? {
                    return Ok(Effective {
                        team_key: Some(team_key),
                        inherited: true,
                        from: Some(proposal),
                    });
                }
            }
        }
        Ok(Effective::default())
    }

    /// Record the effect of an applied (predicted) assignment.
    pub fn set(&mut self, entity: EntityType, id: &str, team_key: Option<String>, version: u64) {
        self.overrides
            .insert((entity, id.to_string()), (team_key, version));
    }

    /// Rules 2-7 of the prediction rule for an existing record (rule 1, unknown record and the
    /// merge redirect, is the caller's). `pending` is the author's own queued/peer `set_team`.
    pub fn decide(
        &self,
        entity: EntityType,
        target: &str,
        team_key: Option<&str>,
        base_version: u64,
        author: &str,
        pending: PendingTeam<'_>,
    ) -> Result<Decision> {
        if let Some(key) = team_key {
            if !self.known.contains(key) {
                return Ok(Decision::new("conflict", format!("unknown team '{key}'")));
            }
        }
        let own = self.own(entity, target)?;
        if team_key == own.team_key.as_deref() {
            return Ok(Decision::new("noop", "team already set".to_string()));
        }
        let current = self.effective(entity, target)?.team_key;
        if let Some(key) = team_key {
            if current.is_none() && !is_member_with(self.conn, key, author, pending)? {
                return Ok(Decision::new(
                    "conflict",
                    format!(
                        "only members of {} can assign a record to that team",
                        self.label(key)
                    ),
                ));
            }
        }
        if base_version != own.version {
            return Ok(Decision::new(
                "held",
                format!(
                    "held for the operator: base_version {base_version} != current {} and the team differs",
                    own.version
                ),
            ));
        }
        if let Some(current) = current {
            if !is_member_with(self.conn, &current, author, pending)? {
                return Ok(Decision::new(
                    "conflict",
                    format!(
                        "only members of {} can reassign or release this record",
                        self.label(&current)
                    ),
                ));
            }
        }
        Ok(Decision::new("applied", None))
    }
}

/// The singular name of an entity type as `record_teams.entity_type` stores it.
pub fn entity_name(entity: EntityType) -> &'static str {
    match entity {
        EntityType::Proposal => "proposal",
        EntityType::Project => "project",
    }
}
