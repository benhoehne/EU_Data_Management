//! Changesets: the only thing the app writes into the shared folder, and only below
//! `inbox/<user>/` (rule 6 of the plan).
//!
//! Format: `contracts/changeset.schema.json` (contract draft until gateway G3). The serde types
//! are strict (`deny_unknown_fields`); `Changeset::validate` adds the pattern and range rules of
//! the schema, and `write_to_inbox` refuses to write anything that does not validate.

use std::collections::HashSet;
use std::path::{Path, PathBuf};

use chrono::{SecondsFormat, Utc};
use serde::{Deserialize, Serialize};
use uuid::Uuid;

use crate::error::{Error, Result};
use crate::fsutil::{atomic_write, sanitize_user};
use crate::snapshot::data_root;

pub const FORMAT_VERSION: u32 = 1;
/// Upper bound of operations per changeset (`maxItems` of the schema).
pub const MAX_OPERATIONS: usize = 5000;
/// Longest accepted author name (path-length budget, plan D16).
pub const MAX_AUTHOR_LEN: usize = 40;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum EntityType {
    Proposal,
    Project,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FieldType {
    Text,
    Number,
    Date,
    Bool,
    Choice,
    User,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum MatchKind {
    SameProposal,
    Duplicate,
    Resubmission,
    ProposalProject,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Decision {
    Accept,
    Reject,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CandidateStatus {
    Open,
    Accepted,
    Rejected,
    Superseded,
}

/// The nine operations of the contract (`add_choices` since v1.2, `set_team` since v1.6, `assign_team` since v1.8). Unknown keys are refused so that a typo cannot silently
/// change the meaning of a file.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
pub enum Operation {
    /// Set (or clear with `null`) one user-field value; conflict if the stored
    /// `value_version` differs from `base_value_version` (0 = no value yet).
    SetValue {
        entity_type: EntityType,
        entity_id: String,
        field_id: String,
        base_value_version: u64,
        /// string, number, boolean or null
        value: serde_json::Value,
    },
    /// Create a user field; `field_id` is chosen by the client (UUID).
    DefineField {
        field_id: String,
        entity_type: EntityType,
        key: String,
        label: String,
        #[serde(rename = "type")]
        field_type: FieldType,
        #[serde(default)]
        is_match_key: bool,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        choices: Option<Vec<String>>,
        /// Contract v1.3: key of a team; the field is then a team field (only its members can
        /// change it). `None` = global field.
        #[serde(default, skip_serializing_if = "Option::is_none")]
        team: Option<String>,
        /// Contract v1.4: a personal field; the owner is the changeset author (never sent),
        /// only the owner can change it. Exclusive with `team` and `is_match_key`.
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        personal: bool,
    },
    ArchiveField {
        field_id: String,
    },
    /// Append values to an existing choice field (contract v1.2). Never removes or renames;
    /// values that exist already are ignored by the ingest.
    AddChoices {
        field_id: String,
        choices: Vec<String>,
    },
    DecideMatch {
        candidate_id: String,
        decision: Decision,
        base_status: CandidateStatus,
    },
    CreateMatch {
        kind: MatchKind,
        left_id: String,
        right_id: String,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        note: Option<String>,
    },
    UndoMerge {
        merge_id: String,
    },
    /// Contract v1.6: the author joins one team (`Some(key)`, leaving any other) or leaves
    /// every team (`None`, serialised as `null`). Applied by the ingest in operation order.
    SetTeam {
        team_key: Option<String>,
    },
    /// Contract v1.8: assign a proposal or project to one team (`Some(key)`) or release it
    /// (`None`, serialised as `null`). `base_version` is the `record_teams.version` of the own
    /// row the author saw (0 = no row). Old apps cannot parse this operation, so the app writes
    /// it into its own changeset file (see `pending::flush`).
    AssignTeam {
        entity_type: EntityType,
        entity_id: String,
        team_key: Option<String>,
        base_version: u64,
    },
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Changeset {
    /// UUIDv7: time-ordered, unique; makes ingest idempotent.
    pub changeset_id: String,
    pub format_version: u32,
    pub author: String,
    pub created_at: String,
    pub app_version: String,
    pub base_snapshot_seq: u64,
    pub operations: Vec<Operation>,
}

fn invalid(message: impl Into<String>) -> Error {
    Error::Other(format!("invalid changeset: {}", message.into()))
}

/// `8-4-4-4-12` hex digits; `lower_only` for the UUIDv7 changeset id.
pub(crate) fn is_uuid(text: &str, lower_only: bool) -> bool {
    let lengths: Vec<usize> = text.split('-').map(str::len).collect();
    lengths == [8, 4, 4, 4, 12]
        && text.bytes().all(|b| {
            b == b'-'
                || b.is_ascii_digit()
                || (b'a'..=b'f').contains(&b)
                || (!lower_only && (b'A'..=b'F').contains(&b))
        })
}

fn is_uuid_v7(text: &str) -> bool {
    is_uuid(text, true)
        && text.as_bytes()[14] == b'7'
        && matches!(text.as_bytes()[19], b'8' | b'9' | b'a' | b'b')
}

/// `^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$`
pub(crate) fn is_utc_timestamp(text: &str) -> bool {
    let Some(body) = text.strip_suffix('Z') else {
        return false;
    };
    let (main, fraction) = match body.split_once('.') {
        Some((main, fraction)) => (main, Some(fraction)),
        None => (body, None),
    };
    let shape = "dddd-dd-ddTdd:dd:dd";
    let main_ok = main.len() == shape.len()
        && main.chars().zip(shape.chars()).all(|(c, s)| match s {
            'd' => c.is_ascii_digit(),
            other => c == other,
        });
    let fraction_ok = fraction
        .map(|f| (1..=6).contains(&f.len()) && f.bytes().all(|b| b.is_ascii_digit()))
        .unwrap_or(true);
    main_ok && fraction_ok
}

/// `^[a-z][a-z0-9_]{0,63}$`
fn is_field_key(key: &str) -> bool {
    let mut bytes = key.bytes();
    key.len() <= 64
        && bytes.next().is_some_and(|b| b.is_ascii_lowercase())
        && bytes.all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
}

fn char_len(text: &str) -> usize {
    text.chars().count()
}

impl Operation {
    /// Contract rules of one operation; `index` only feeds the error message.
    pub(crate) fn validate(&self, index: usize) -> Result<()> {
        let at = |message: &str| invalid(format!("operations[{index}]: {message}"));
        match self {
            Operation::SetValue {
                entity_id,
                field_id,
                value,
                ..
            } => {
                if !is_uuid(entity_id, false) || !is_uuid(field_id, false) {
                    return Err(at("entity_id and field_id must be UUIDs"));
                }
                if !(value.is_string()
                    || value.is_number()
                    || value.is_boolean()
                    || value.is_null())
                {
                    return Err(at("value must be a string, number, boolean or null"));
                }
            }
            Operation::DefineField {
                field_id,
                key,
                label,
                field_type,
                choices,
                team,
                personal,
                is_match_key,
                ..
            } => {
                if !is_uuid(field_id, false) {
                    return Err(at("field_id must be a UUID"));
                }
                if !is_field_key(key) {
                    return Err(at("key must match ^[a-z][a-z0-9_]{0,63}$"));
                }
                if team.as_deref().is_some_and(|t| !is_field_key(t)) {
                    return Err(at("team must match ^[a-z][a-z0-9_]{0,63}$"));
                }
                if *personal && team.is_some() {
                    return Err(at("a field cannot be both personal and a team field"));
                }
                if *personal && *is_match_key {
                    return Err(at("a match key cannot be a personal field"));
                }
                if !(1..=100).contains(&char_len(label)) {
                    return Err(at("label must have 1..=100 characters"));
                }
                match (field_type, choices) {
                    (FieldType::Choice, None) => return Err(at("choice fields need choices")),
                    (FieldType::Choice, Some(list)) => {
                        let mut seen = HashSet::new();
                        let ok = !list.is_empty()
                            && list
                                .iter()
                                .all(|c| (1..=100).contains(&char_len(c)) && seen.insert(c));
                        if !ok {
                            return Err(at(
                                "choices must be unique, non-empty and at most 100 characters",
                            ));
                        }
                    }
                    (_, Some(_)) => return Err(at("only choice fields may have choices")),
                    (_, None) => {}
                }
            }
            Operation::ArchiveField { field_id } => {
                if !is_uuid(field_id, false) {
                    return Err(at("field_id must be a UUID"));
                }
            }
            Operation::AddChoices { field_id, choices } => {
                if !is_uuid(field_id, false) {
                    return Err(at("field_id must be a UUID"));
                }
                let mut seen = HashSet::new();
                let ok = !choices.is_empty()
                    && choices
                        .iter()
                        .all(|c| (1..=100).contains(&char_len(c)) && seen.insert(c));
                if !ok {
                    return Err(at(
                        "choices must be unique, non-empty and at most 100 characters",
                    ));
                }
            }
            Operation::DecideMatch {
                candidate_id,
                base_status,
                ..
            } => {
                if !is_uuid(candidate_id, false) {
                    return Err(at("candidate_id must be a UUID"));
                }
                // contract v1: only open candidates can be decided
                if *base_status != CandidateStatus::Open {
                    return Err(at("base_status must be \"open\""));
                }
            }
            Operation::CreateMatch {
                left_id,
                right_id,
                note,
                ..
            } => {
                if !is_uuid(left_id, false) || !is_uuid(right_id, false) {
                    return Err(at("left_id and right_id must be UUIDs"));
                }
                if note.as_deref().is_some_and(|n| char_len(n) > 1000) {
                    return Err(at("note is limited to 1000 characters"));
                }
            }
            Operation::UndoMerge { merge_id } => {
                if !is_uuid(merge_id, false) {
                    return Err(at("merge_id must be a UUID"));
                }
            }
            Operation::SetTeam { team_key } => {
                if team_key.as_deref().is_some_and(|t| !is_field_key(t)) {
                    return Err(at("team_key must match ^[a-z][a-z0-9_]{0,63}$ or be null"));
                }
            }
            Operation::AssignTeam {
                entity_id,
                team_key,
                ..
            } => {
                if !is_uuid(entity_id, false) {
                    return Err(at("entity_id must be a UUID"));
                }
                if team_key.as_deref().is_some_and(|t| !is_field_key(t)) {
                    return Err(at("team_key must match ^[a-z][a-z0-9_]{0,63}$ or be null"));
                }
            }
        }
        Ok(())
    }
}

impl Changeset {
    pub fn new(
        author: &str,
        app_version: &str,
        base_snapshot_seq: u64,
        operations: Vec<Operation>,
    ) -> Self {
        Self {
            changeset_id: Uuid::now_v7().to_string(),
            format_version: FORMAT_VERSION,
            author: author.to_string(),
            created_at: Utc::now().to_rfc3339_opts(SecondsFormat::Secs, true),
            app_version: app_version.to_string(),
            base_snapshot_seq,
            operations,
        }
    }

    /// Parse a changeset file and check it against the rules of the JSON schema.
    pub fn parse(bytes: &[u8]) -> Result<Self> {
        let changeset: Changeset = serde_json::from_slice(bytes).map_err(|source| Error::Json {
            what: "changeset".into(),
            source,
        })?;
        changeset.validate()?;
        Ok(changeset)
    }

    /// Everything `contracts/changeset.schema.json` states beyond the types.
    pub fn validate(&self) -> Result<()> {
        if self.format_version != FORMAT_VERSION {
            return Err(Error::UnsupportedFormat {
                what: "changeset".into(),
                found: self.format_version,
            });
        }
        if !is_uuid_v7(&self.changeset_id) {
            return Err(invalid("changeset_id must be a lower-case UUIDv7"));
        }
        let author_len = char_len(&self.author);
        if author_len == 0
            || author_len > MAX_AUTHOR_LEN
            || self
                .author
                .chars()
                .any(|c| c.is_control() || "\\/:*?\"<>|".contains(c))
        {
            return Err(invalid(
                "author must have 1..=40 characters without path or control characters",
            ));
        }
        if !is_utc_timestamp(&self.created_at) {
            return Err(invalid(
                "created_at must be an ISO-8601 UTC timestamp ending in Z",
            ));
        }
        if semver::Version::parse(&self.app_version).is_err() {
            return Err(invalid("app_version must be a semantic version"));
        }
        if self.operations.is_empty() || self.operations.len() > MAX_OPERATIONS {
            return Err(invalid(format!(
                "operations must contain 1..={MAX_OPERATIONS} items"
            )));
        }
        for (index, operation) in self.operations.iter().enumerate() {
            operation.validate(index)?;
        }
        Ok(())
    }
}

/// `<root>/EU-Data-Explorer/inbox/<user>`; the user name is reduced to short ASCII.
pub fn inbox_dir(shared_root: &Path, user: &str) -> PathBuf {
    data_root(shared_root)
        .join("inbox")
        .join(sanitize_user(user))
}

/// Write the changeset atomically (temp file + rename) and return its path. The file name is
/// the changeset id, so a retry after a lost response cannot create a second logical change.
/// A changeset that violates the contract is refused before anything is written.
pub fn write_to_inbox(shared_root: &Path, user: &str, changeset: &Changeset) -> Result<PathBuf> {
    if !shared_root.is_dir() {
        return Err(Error::FolderMissing(shared_root.to_path_buf()));
    }
    changeset.validate()?;
    let json = serde_json::to_vec_pretty(changeset).map_err(|source| Error::Json {
        what: "changeset".into(),
        source,
    })?;
    let path = inbox_dir(shared_root, user).join(format!("{}.json", changeset.changeset_id));
    atomic_write(&path, &json)?;
    Ok(path)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};

    const SAMPLE: &str = include_str!("../../../../contracts/examples/changeset.sample.json");

    #[test]
    fn set_team_serialises_null_for_leaving_and_validates_the_key() {
        let leave = Operation::SetTeam { team_key: None };
        assert_eq!(
            serde_json::to_value(&leave).unwrap(),
            json!({"op": "set_team", "team_key": null})
        );
        let join: Operation =
            serde_json::from_value(json!({"op": "set_team", "team_key": "team_a"})).unwrap();
        assert!(join.validate(0).is_ok() && leave.validate(0).is_ok());
        let bad = Operation::SetTeam {
            team_key: Some("Team A".into()),
        };
        assert!(bad.validate(0).is_err());
        // unknown keys are refused like everywhere else
        assert!(serde_json::from_value::<Operation>(
            json!({"op": "set_team", "team_key": null, "x": 1})
        )
        .is_err());
    }

    fn sample() -> Changeset {
        Changeset::new(
            "tester",
            "0.0.1",
            3,
            vec![Operation::SetValue {
                entity_type: EntityType::Proposal,
                entity_id: "11111111-1111-4111-8111-111111111111".into(),
                field_id: "22222222-2222-4222-8222-222222222222".into(),
                base_value_version: 0,
                value: json!("Prof. Dr. Müller"),
            }],
        )
    }

    #[test]
    fn contract_example_parses_and_round_trips_losslessly() {
        let cs = Changeset::parse(SAMPLE.as_bytes()).unwrap();
        assert_eq!(cs.operations.len(), 9 + 2); // all nine operations, set_value and define_field twice
        let kinds: Vec<&str> = cs
            .operations
            .iter()
            .map(|o| match o {
                Operation::SetValue { .. } => "set_value",
                Operation::DefineField { .. } => "define_field",
                Operation::ArchiveField { .. } => "archive_field",
                Operation::AddChoices { .. } => "add_choices",
                Operation::DecideMatch { .. } => "decide_match",
                Operation::CreateMatch { .. } => "create_match",
                Operation::UndoMerge { .. } => "undo_merge",
                Operation::SetTeam { .. } => "set_team",
                Operation::AssignTeam { .. } => "assign_team",
            })
            .collect();
        for op in [
            "set_value",
            "define_field",
            "archive_field",
            "add_choices",
            "decide_match",
            "create_match",
            "undo_merge",
            "set_team",
            "assign_team",
        ] {
            assert!(kinds.contains(&op), "{op}");
        }
        // Serialising gives exactly the JSON of the example (key order aside).
        let again: Value = serde_json::to_value(&cs).unwrap();
        let original: Value = serde_json::from_str(SAMPLE).unwrap();
        assert_eq!(again, original);
        assert_eq!(
            Changeset::parse(&serde_json::to_vec(&cs).unwrap()).unwrap(),
            cs
        );
    }

    fn sample_json() -> Value {
        serde_json::from_str(SAMPLE).unwrap()
    }

    fn rejected(mutate: impl FnOnce(&mut Value)) -> bool {
        let mut value = sample_json();
        mutate(&mut value);
        Changeset::parse(value.to_string().as_bytes()).is_err()
    }

    #[test]
    fn schema_violations_are_refused() {
        assert!(rejected(|v| v["extra"] = json!(1)));
        assert!(rejected(|v| v["operations"][0]["extra"] = json!(1)));
        assert!(rejected(|v| v["format_version"] = json!(2)));
        assert!(rejected(|v| v["changeset_id"] = json!("not-a-uuid")));
        // v4 instead of v7, and upper case
        assert!(rejected(
            |v| v["changeset_id"] = json!("01900000-0000-4000-8000-000000000042")
        ));
        assert!(rejected(
            |v| v["changeset_id"] = json!("01900000-0000-7000-8000-00000000004A")
        ));
        assert!(rejected(|v| v["author"] = json!("")));
        assert!(rejected(|v| v["author"] = json!("a".repeat(41))));
        assert!(rejected(|v| v["author"] = json!("a/b")));
        assert!(rejected(
            |v| v["created_at"] = json!("2026-03-15T09:30:00+00:00")
        ));
        assert!(rejected(|v| v["app_version"] = json!("latest")));
        assert!(rejected(|v| v["operations"] = json!([])));
        assert!(rejected(|v| v["operations"][0]["op"] = json!("explode")));
        assert!(rejected(
            |v| v["operations"][0]["entity_type"] = json!("proposals")
        ));
        assert!(rejected(|v| v["operations"][0]["key"] = json!("Bad Key")));
        // choice needs choices; non-choice must not have them; no duplicates
        assert!(rejected(|v| {
            v["operations"][0]
                .as_object_mut()
                .unwrap()
                .remove("choices");
        }));
        // contract v1.3: the team of a field is a key
        assert!(rejected(|v| v["operations"][0]["team"] = json!("Team A")));
        assert!(rejected(|v| v["operations"][0]["team"] = json!("")));
        assert!(rejected(|v| v["operations"][0]["team"] = json!(["team_a"])));
        // contract v1.4: personal is a boolean, exclusive with team and match keys, no owner
        assert!(rejected(|v| v["operations"][8]["personal"] = json!("yes")));
        assert!(rejected(|v| v["operations"][8]["team"] = json!("team_a")));
        assert!(rejected(
            |v| v["operations"][8]["is_match_key"] = json!(true)
        ));
        assert!(rejected(|v| v["operations"][8]["owner"] = json!("bob")));
        assert!(rejected(|v| v["operations"][0]["type"] = json!("text")));
        assert!(rejected(
            |v| v["operations"][0]["choices"] = json!(["a", "a"])
        ));
        assert!(rejected(|v| v["operations"][1]["value"] = json!(["list"])));
        assert!(rejected(|v| v["operations"][1]["entity_id"] = json!("x")));
        assert!(rejected(|v| v["operations"][4]["decision"] = json!("maybe")));
        // contract v1: decisions only on open candidates
        for status in ["accepted", "rejected", "superseded"] {
            assert!(rejected(
                |v| v["operations"][4]["base_status"] = json!(status)
            ));
        }
        assert!(rejected(|v| v["operations"][5]["kind"] = json!("other")));
        assert!(rejected(
            |v| v["operations"][5]["note"] = json!("x".repeat(1001))
        ));
        assert!(rejected(|v| {
            v["operations"][6]
                .as_object_mut()
                .unwrap()
                .remove("merge_id");
        }));
        // missing required top-level key
        assert!(rejected(|v| {
            v.as_object_mut().unwrap().remove("base_snapshot_seq");
        }));
    }

    #[test]
    fn written_below_inbox_user_and_round_trips() {
        let tmp = tempfile::tempdir().unwrap();
        let cs = sample();
        let path = write_to_inbox(tmp.path(), "Jürgen Müller", &cs).unwrap();
        assert!(path.starts_with(tmp.path().join("EU-Data-Explorer").join("inbox")));
        assert_eq!(path.parent().unwrap().file_name().unwrap(), "J_rgen_M_ller");
        let back = Changeset::parse(&std::fs::read(&path).unwrap()).unwrap();
        assert_eq!(back, cs);
        assert!(path
            .file_name()
            .unwrap()
            .to_string_lossy()
            .ends_with(".json"));
    }

    #[test]
    fn an_invalid_changeset_is_never_written() {
        let tmp = tempfile::tempdir().unwrap();
        let mut cs = sample();
        cs.operations.clear();
        assert!(write_to_inbox(tmp.path(), "u", &cs).is_err());
        assert!(!tmp.path().join("EU-Data-Explorer").exists());
    }

    #[test]
    fn no_temp_file_is_left_behind() {
        let tmp = tempfile::tempdir().unwrap();
        let path = write_to_inbox(tmp.path(), "u", &sample()).unwrap();
        let names: Vec<_> = std::fs::read_dir(path.parent().unwrap())
            .unwrap()
            .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
            .collect();
        assert_eq!(names.len(), 1, "{names:?}");
    }

    #[test]
    fn user_name_cannot_escape_the_inbox() {
        let tmp = tempfile::tempdir().unwrap();
        let path = write_to_inbox(tmp.path(), "..\\..\\evil", &sample()).unwrap();
        assert!(path.starts_with(tmp.path().join("EU-Data-Explorer").join("inbox")));
    }

    #[test]
    fn ids_are_unique_uuid_v7() {
        let a = sample();
        let b = sample();
        assert_ne!(a.changeset_id, b.changeset_id);
        let id = Uuid::parse_str(&a.changeset_id).unwrap();
        assert_eq!(id.get_version_num(), 7);
        a.validate().unwrap();
    }

    #[test]
    fn missing_shared_folder_is_an_error_not_a_created_folder() {
        let tmp = tempfile::tempdir().unwrap();
        let gone = tmp.path().join("gone");
        assert!(write_to_inbox(&gone, "u", &sample()).is_err());
        assert!(!gone.exists());
    }
}
