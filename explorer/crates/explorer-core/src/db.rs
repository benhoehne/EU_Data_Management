//! Read-only access to a snapshot database.
//!
//! Snapshots are opened read-only and only from the LOCAL cache, never from the synced folder
//! (OneDrive could deliver half-uploaded files or create journal side files).

use std::ops::RangeInclusive;
use std::path::Path;

use rusqlite::functions::FunctionFlags;
use rusqlite::types::Value;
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
    let connection = Connection::open_with_flags(
        path,
        OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX,
    )?;
    register_functions(&connection)?;
    Ok(connection)
}

// ----------------------------------------------------------------------------- SQL functions
// Twins of the functions registered by `sync/src/portal_sync/services/explore.py`. SQLite's own
// `lower()`/`LIKE` fold ASCII only, so search uses `ufold`; user fields of type number/date use
// `unum`/`uday`. The grammar must stay identical on both sides (probe lists in the tests).

/// Search fold: Unicode lower case (`str::to_lowercase`, Python `str.lower()`). Not a full
/// casefold: `ß` stays `ß` and does not match `ss`.
pub fn fold_text(text: &str) -> String {
    text.to_lowercase()
}

/// Strict decimal number or `None`: `[+-]digits[.digits][e[+-]digits]`, finite; no thousands
/// separators, no `nan`/`inf`, no decimal comma, no surrounding blanks.
pub fn parse_number(text: &str) -> Option<f64> {
    if text.is_empty() || !text.chars().all(|c| "0123456789+-.eE".contains(c)) {
        return None;
    }
    text.parse::<f64>().ok().filter(|n| n.is_finite())
}

/// `YYYY-MM-DD` that is a real calendar date (year 1..9999), else `None`.
pub fn parse_day_text(text: &str) -> Option<chrono::NaiveDate> {
    let bytes = text.as_bytes();
    let shaped = bytes.len() == 10
        && bytes.iter().enumerate().all(|(i, b)| {
            if i == 4 || i == 7 {
                *b == b'-'
            } else {
                b.is_ascii_digit()
            }
        });
    if !shaped {
        return None;
    }
    chrono::NaiveDate::parse_from_str(text, "%Y-%m-%d")
        .ok()
        .filter(|d| chrono::Datelike::year(d) >= 1)
}

/// Call year: the first `-20YY` group (ASCII digits) of a call abbreviation, e.g. `ERC-2026-STG`
/// -> 2026, `HORIZON-CL4-2024-X` -> 2024; `None` without a match. Python twin: `call_year`.
pub fn call_year(text: &str) -> Option<i64> {
    let bytes = text.as_bytes();
    bytes.windows(5).find_map(|w| {
        (w[0] == b'-'
            && w[1] == b'2'
            && w[2] == b'0'
            && w[3].is_ascii_digit()
            && w[4].is_ascii_digit())
        .then(|| 2000 + i64::from(w[3] - b'0') * 10 + i64::from(w[4] - b'0'))
    })
}

/// Register `ufold`, `unum`, `uday` and `callyear` on `connection` (idempotent).
pub fn register_functions(connection: &Connection) -> Result<()> {
    let flags = FunctionFlags::SQLITE_UTF8 | FunctionFlags::SQLITE_DETERMINISTIC;
    connection.create_scalar_function("ufold", 1, flags, |ctx| {
        Ok(match ctx.get_raw(0) {
            rusqlite::types::ValueRef::Text(bytes) => {
                Value::Text(fold_text(&String::from_utf8_lossy(bytes)))
            }
            rusqlite::types::ValueRef::Integer(i) => Value::Integer(i),
            rusqlite::types::ValueRef::Real(r) => Value::Real(r),
            rusqlite::types::ValueRef::Blob(b) => Value::Blob(b.to_vec()),
            rusqlite::types::ValueRef::Null => Value::Null,
        })
    })?;
    connection.create_scalar_function("unum", 1, flags, |ctx| {
        Ok(match ctx.get_raw(0) {
            rusqlite::types::ValueRef::Text(bytes) => {
                parse_number(&String::from_utf8_lossy(bytes)).map_or(Value::Null, Value::Real)
            }
            rusqlite::types::ValueRef::Integer(i) => Value::Real(i as f64),
            rusqlite::types::ValueRef::Real(r) if r.is_finite() => Value::Real(r),
            _ => Value::Null,
        })
    })?;
    connection.create_scalar_function("uday", 1, flags, |ctx| {
        Ok(match ctx.get_raw(0) {
            rusqlite::types::ValueRef::Text(bytes) => {
                parse_day_text(&String::from_utf8_lossy(bytes)).map_or(Value::Null, |d| {
                    Value::Text(d.format("%Y-%m-%d").to_string())
                })
            }
            _ => Value::Null,
        })
    })?;
    connection.create_scalar_function("callyear", 1, flags, |ctx| {
        Ok(match ctx.get_raw(0) {
            rusqlite::types::ValueRef::Text(bytes) => {
                call_year(&String::from_utf8_lossy(bytes)).map_or(Value::Null, Value::Integer)
            }
            _ => Value::Null,
        })
    })?;
    Ok(())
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fold_is_unicode_lower_case_not_casefold() {
        let probes = ["Ökologie", "ÄÖÜ", "STRASSE", "Straße", "ẞ", "İ", "ΟΔΥΣΣΕΥΣ"];
        let want = [
            "ökologie",
            "äöü",
            "strasse",
            "straße",
            "ß",
            "i\u{307}",
            "οδυσσευς",
        ];
        for (probe, want) in probes.iter().zip(want) {
            assert_eq!(fold_text(probe), want, "{probe}");
        }
    }

    #[test]
    fn numbers_follow_the_strict_grammar() {
        let good = [
            ("9", 9.0),
            ("10", 10.0),
            ("-1.5", -1.5),
            ("+2", 2.0),
            (".5", 0.5),
            ("5.", 5.0),
            ("1e1", 10.0),
            ("1E-1", 0.1),
        ];
        for (text, number) in good {
            assert_eq!(parse_number(text), Some(number), "{text}");
        }
        for bad in [
            "", " ", "abc", "12,5", "1 000", "1_0", "nan", "inf", "-", ".", "e5", "1e", "1e999",
            "--1", "1.2.3", " 1", "1\t", "١٢",
        ] {
            assert_eq!(parse_number(bad), None, "{bad:?}");
        }
    }

    #[test]
    fn days_must_be_real_iso_dates() {
        assert!(parse_day_text("2026-03-09").is_some());
        for bad in [
            "",
            "2026-3-9",
            "20260309",
            "2026-02-30",
            "0000-01-01",
            "31.12.2025",
            " 2026-03-09",
            "٢٠٢٦-٠٣-٠٩",
        ] {
            assert!(parse_day_text(bad).is_none(), "{bad:?}");
        }
    }

    #[test]
    fn call_year_is_the_first_dash_20yy_group() {
        let cases = [
            ("ERC-2026-STG", Some(2026)),
            ("HORIZON-CL4-2024-DATA-01", Some(2024)),
            ("X-2021-Y-2024", Some(2021)),
            ("SYN-CALL-1", None),
            ("H2020-RIA", None),
            ("ERC2026", None),
            ("A-1999-B", None),
            ("A-20x6", None),
            ("A-20٢٦", None),
            ("", None),
        ];
        for (text, want) in cases {
            assert_eq!(call_year(text), want, "{text:?}");
        }
    }

    #[test]
    fn registered_functions_work_in_sql_and_pass_null_through() {
        let con = Connection::open_in_memory().unwrap();
        register_functions(&con).unwrap();
        let text = |sql: &str| -> Option<String> { con.query_row(sql, [], |r| r.get(0)).unwrap() };
        assert_eq!(text("SELECT ufold('ÖKO')").as_deref(), Some("öko"));
        assert_eq!(text("SELECT ufold(NULL)"), None);
        assert_eq!(text("SELECT uday('2026-02-30')"), None);
        assert_eq!(
            text("SELECT uday('2026-03-09')").as_deref(),
            Some("2026-03-09")
        );
        let n: Option<f64> = con
            .query_row("SELECT unum('12,5')", [], |r| r.get(0))
            .unwrap();
        assert_eq!(n, None);
        let n: Option<f64> = con
            .query_row("SELECT unum('1e1')", [], |r| r.get(0))
            .unwrap();
        assert_eq!(n, Some(10.0));
    }
}
