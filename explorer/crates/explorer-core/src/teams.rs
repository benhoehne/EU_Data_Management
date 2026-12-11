//! Teams (contract v1.3, plan D18/B9): who may change a team's fields.
//!
//! A snapshot lists `teams` (`key`, `label`), `team_members` (`team_key`, `user`) and gives
//! `field_definitions.team_key` (NULL = global field). Older snapshots have none of that: every
//! field is global then. The check is a guard against mistakes, **not security**: the user name is
//! self-declared. The operator's ingest repeats the same rule (`user_fields.team_edit_conflict`
//! in `sync/`); a change that passes here but not there comes back as a conflict.

use rusqlite::Connection;
use serde::Serialize;

use crate::error::Result;
use crate::fields::{table_exists, FieldDef};

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Team {
    pub key: String,
    pub label: String,
}

/// Comparison key of a user name; twin of `user_key` in `sync/.../services/user_fields.py`.
///
/// The app writes the *sanitised* settings name as author (`fsutil::sanitize_user`), so
/// membership compares names the way they are written: every character outside `[A-Za-z0-9_-]`
/// becomes `_`, at most 40 characters, surrounding `_` removed (empty gives `user`), then ASCII
/// lower case. The member `Person 1` of the operator's file matches the author `Person_1`.
pub fn user_key(name: &str) -> String {
    crate::fsutil::sanitize_user(name).to_ascii_lowercase()
}

/// All teams of the snapshot, ordered by key (none for a snapshot without teams).
pub fn load_teams(conn: &Connection) -> Result<Vec<Team>> {
    if !table_exists(conn, "teams")? {
        return Ok(Vec::new());
    }
    let mut statement = conn.prepare("SELECT key, label FROM teams ORDER BY key")?;
    let rows = statement.query_map([], |row| {
        Ok(Team {
            key: row.get(0)?,
            label: row.get(1)?,
        })
    })?;
    Ok(rows.collect::<std::result::Result<_, _>>()?)
}

pub fn team_label(conn: &Connection, team_key: &str) -> Result<Option<String>> {
    Ok(load_teams(conn)?
        .into_iter()
        .find(|t| t.key == team_key)
        .map(|t| t.label))
}

/// Member names of one team as the operator wrote them, ordered.
pub fn members_of(conn: &Connection, team_key: &str) -> Result<Vec<String>> {
    if !table_exists(conn, "team_members")? {
        return Ok(Vec::new());
    }
    let mut statement =
        conn.prepare("SELECT \"user\" FROM team_members WHERE team_key = ?1 ORDER BY \"user\"")?;
    let rows = statement.query_map([team_key], |row| row.get::<_, String>(0))?;
    Ok(rows.collect::<std::result::Result<_, _>>()?)
}

pub fn is_member(conn: &Connection, team_key: &str, user: &str) -> Result<bool> {
    let wanted = user_key(user);
    Ok(members_of(conn, team_key)?
        .iter()
        .any(|member| user_key(member) == wanted))
}

/// The teams `user` belongs to (a user may be in several).
pub fn teams_of(conn: &Connection, user: &str) -> Result<Vec<Team>> {
    let mut out = Vec::new();
    for team in load_teams(conn)? {
        if is_member(conn, &team.key, user)? {
            out.push(team);
        }
    }
    Ok(out)
}

/// The label shown for a team key; the key itself if the snapshot has no such team.
fn label_or_key(conn: &Connection, team_key: &str) -> Result<String> {
    Ok(team_label(conn, team_key)?.unwrap_or_else(|| team_key.to_string()))
}

/// Why `user` may not change this field, or `None` (global field, a member of its team, or the
/// owner of a personal field). Same wording as the ingest conflict reason.
///
/// Contract v1.4: a personal field (`owner_user` set) can only be changed by its creator; a
/// member of the creator's team is refused like everybody else.
pub fn edit_refusal(conn: &Connection, def: &FieldDef, user: &str) -> Result<Option<String>> {
    if let Some(owner) = def.owner_user.as_deref() {
        if user_key(owner) == user_key(user) {
            return Ok(None);
        }
        return Ok(Some(format!("only {owner} can change this personal field")));
    }
    let Some(team_key) = def.team_key.as_deref() else {
        return Ok(None);
    };
    if is_member(conn, team_key, user)? {
        return Ok(None);
    }
    Ok(Some(format!(
        "only members of {} can change this field",
        label_or_key(conn, team_key)?
    )))
}

/// Who a field belongs to, from the point of view of the current user (contract v1.3 / v1.4).
/// Drives the UI: other teams' and other users' personal fields are hidden by default and shown
/// read-only on request. A visibility convenience, **not access control**.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, serde::Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FieldScope {
    /// No team, not personal: everybody may change it.
    Shared,
    /// A field of a team the user is a member of.
    MyTeam,
    /// A field of a team the user is not a member of (read-only).
    OtherTeam,
    /// A personal field the user created.
    MyPersonal,
    /// A personal field of another user (read-only).
    OthersPersonal,
}

impl FieldScope {
    /// Whether the user may change the field (the same rule as [`edit_refusal`]).
    pub fn editable(self) -> bool {
        !matches!(self, FieldScope::OtherTeam | FieldScope::OthersPersonal)
    }
}

/// The scope of a field for `user`; a personal field wins over a team (they exclude each other).
pub fn field_scope(
    conn: &Connection,
    team_key: Option<&str>,
    owner_user: Option<&str>,
    user: &str,
) -> Result<FieldScope> {
    if let Some(owner) = owner_user {
        return Ok(if user_key(owner) == user_key(user) {
            FieldScope::MyPersonal
        } else {
            FieldScope::OthersPersonal
        });
    }
    Ok(match team_key {
        None => FieldScope::Shared,
        Some(team) if is_member(conn, team, user)? => FieldScope::MyTeam,
        Some(_) => FieldScope::OtherTeam,
    })
}

/// A team with its members, for the Settings identity picker and the UI's team grouping.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct TeamView {
    pub key: String,
    pub label: String,
    /// Member names as the operator wrote them, ordered.
    pub members: Vec<String>,
    /// Whether `user` (the name in Settings) is a member.
    pub mine: bool,
}

/// All teams with their members; `mine` is set for the teams `user` belongs to.
pub fn team_views(conn: &Connection, user: &str) -> Result<Vec<TeamView>> {
    let wanted = user_key(user);
    load_teams(conn)?
        .into_iter()
        .map(|team| {
            let members = members_of(conn, &team.key)?;
            let mine = members.iter().any(|m| user_key(m) == wanted);
            Ok(TeamView {
                key: team.key,
                label: team.label,
                members,
                mine,
            })
        })
        .collect()
}

/// What the views say about the ownership of a field. Everything is `None` for a shared field,
/// so the JSON of a shared field is the one of older versions.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct FieldAccess {
    /// Team fields: the team's label.
    pub team_label: Option<String>,
    /// Whether the current user may change the field; `None` when the user is unknown.
    pub editable_by_me: Option<bool>,
    /// `None` for a shared field.
    pub scope: Option<FieldScope>,
}

/// Ownership info of a field for the UI (`user` is `None` where the caller does not know it).
pub fn field_access(
    conn: &Connection,
    team_key: Option<&str>,
    owner_user: Option<&str>,
    user: Option<&str>,
) -> Result<FieldAccess> {
    if team_key.is_none() && owner_user.is_none() {
        return Ok(FieldAccess::default());
    }
    let team_label = match team_key {
        Some(team) => Some(label_or_key(conn, team)?),
        None => None,
    };
    let (editable_by_me, scope) = match user {
        Some(user) => {
            let scope = field_scope(conn, team_key, owner_user, user)?;
            (Some(scope.editable()), Some(scope))
        }
        None => (None, None),
    };
    Ok(FieldAccess {
        team_label,
        editable_by_me,
        scope,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names_compare_the_way_the_app_writes_them() {
        assert_eq!(user_key("Person 1"), "person_1");
        assert_eq!(user_key("Person_1"), "person_1");
        assert_eq!(user_key("Jürgen Müller"), "j_rgen_m_ller");
        assert_eq!(user_key("  "), "user");
        assert_eq!(user_key(&"x".repeat(100)).len(), 40);
    }

    #[test]
    fn scopes_of_shared_team_and_personal_fields() {
        let conn = Connection::open_in_memory().unwrap();
        conn.execute_batch(
            "CREATE TABLE teams (key TEXT PRIMARY KEY, label TEXT NOT NULL);
             CREATE TABLE team_members (team_key TEXT NOT NULL, \"user\" TEXT NOT NULL);
             INSERT INTO teams VALUES ('team_a', 'Team A');
             INSERT INTO team_members VALUES ('team_a', 'Alice Example'), ('team_a', 'Bob');",
        )
        .unwrap();
        let scope = |team: Option<&str>, owner: Option<&str>, user: &str| {
            field_scope(&conn, team, owner, user).unwrap()
        };
        assert_eq!(scope(None, None, "x"), FieldScope::Shared);
        assert_eq!(scope(Some("team_a"), None, "Bob"), FieldScope::MyTeam);
        assert_eq!(scope(Some("team_a"), None, "carol"), FieldScope::OtherTeam);
        // the owner is compared the way a member is: sanitised, case-insensitive
        let mine = scope(None, Some("Alice_Example"), "alice example");
        assert_eq!(mine, FieldScope::MyPersonal);
        // a team member who is not the owner has no more rights than anybody else
        assert_eq!(
            scope(None, Some("Alice_Example"), "Bob"),
            FieldScope::OthersPersonal
        );
        assert!(mine.editable() && FieldScope::MyTeam.editable() && FieldScope::Shared.editable());
        assert!(!FieldScope::OtherTeam.editable() && !FieldScope::OthersPersonal.editable());
        // no info for a shared field; unknown user: no decision
        assert_eq!(
            field_access(&conn, None, None, Some("x")).unwrap(),
            FieldAccess::default()
        );
        let anonymous = field_access(&conn, None, Some("alice"), None).unwrap();
        assert_eq!((anonymous.scope, anonymous.editable_by_me), (None, None));
    }

    #[test]
    fn team_views_mark_my_teams_and_an_old_snapshot_has_none() {
        let conn = Connection::open_in_memory().unwrap();
        assert!(team_views(&conn, "alice").unwrap().is_empty());
        conn.execute_batch(
            "CREATE TABLE teams (key TEXT PRIMARY KEY, label TEXT NOT NULL);
             CREATE TABLE team_members (team_key TEXT NOT NULL, \"user\" TEXT NOT NULL);
             INSERT INTO teams VALUES ('team_a', 'Team A'), ('team_b', 'Team B');
             INSERT INTO team_members VALUES ('team_a', 'Alice Example'), ('team_a', 'Bob'),
                                             ('team_b', 'Carol');",
        )
        .unwrap();
        let views = team_views(&conn, "Alice_Example").unwrap();
        assert_eq!(views.len(), 2);
        assert!(views[0].mine && !views[1].mine);
        assert_eq!(views[0].members, vec!["Alice Example", "Bob"]);
        assert!(team_views(&conn, "dave").unwrap().iter().all(|t| !t.mine));
    }
}
