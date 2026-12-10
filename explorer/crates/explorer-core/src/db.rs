//! Read-only access to a snapshot database.
//!
//! Snapshots are opened read-only and only from the LOCAL cache, never from the synced folder
//! (OneDrive could deliver half-uploaded files or create journal side files).

use std::ops::RangeInclusive;
use std::path::Path;

use rusqlite::{Connection, OpenFlags};
use serde::Serialize;

use crate::error::{Error, Result};

/// Contract schema versions (`PRAGMA user_version`) this app build can read.
pub const SUPPORTED_SCHEMA: RangeInclusive<u32> = 1..=1;

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct SnapshotCounts {
    pub proposals: u64,
    pub projects: u64,
}

pub fn open_readonly(path: &Path) -> Result<Connection> {
    Ok(Connection::open_with_flags(
        path,
        OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX,
    )?)
}

/// Check `PRAGMA user_version` against `expected_schema` and count the records.
pub fn read_counts(path: &Path, expected_schema: u32) -> Result<SnapshotCounts> {
    let connection = open_readonly(path)?;
    let user_version: u32 = connection.query_row("PRAGMA user_version", [], |row| row.get(0))?;
    if user_version != expected_schema || !SUPPORTED_SCHEMA.contains(&user_version) {
        return Err(Error::UnsupportedSchema {
            found: user_version,
            min: *SUPPORTED_SCHEMA.start(),
            max: *SUPPORTED_SCHEMA.end(),
        });
    }
    let count = |sql: &str| -> Result<u64> {
        Ok(connection.query_row(sql, [], |row| row.get::<_, i64>(0))? as u64)
    };
    Ok(SnapshotCounts {
        proposals: count("SELECT COUNT(*) FROM proposals")?,
        projects: count("SELECT COUNT(*) FROM projects")?,
    })
}
