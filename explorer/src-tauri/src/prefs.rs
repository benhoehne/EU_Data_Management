//! UI preferences that are not part of `explorer-core`'s `Settings` (CSV options, organisation).
//! Stored in their own file so the settings panes can never overwrite each other's values.

use std::path::Path;

use explorer_core::error::{Error, Result};
use explorer_core::export::CsvOptions;
use explorer_core::fsutil::atomic_write;
use serde::{Deserialize, Serialize};

const FILE_NAME: &str = "preferences.json";

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct Prefs {
    /// CSV field separator: `;` (default, German Excel), `,`, `\t` or `|`.
    pub csv_separator: String,
    /// CSV decimal separator: `,` (default, owner decision D12) or `.`.
    pub csv_decimal: String,
    /// Interim: the organisation whose records the app shows. `None` = the most frequent
    /// `organisation_key` of the snapshot (the contract does not define it yet).
    pub organisation_key: Option<String>,
    /// Interface language: `system` (default: the OS language when it is de/fr/es, else English),
    /// `en`, `de`, `fr` or `es`. The UI resolves `system`; the native menu gets the result.
    pub language: String,
    /// B7: look for a new app version at start and once a day (default on).
    pub auto_update_check: bool,
}

/// The values `Prefs::language` may have.
pub const LANGUAGE_CHOICES: [&str; 5] = ["system", "en", "de", "fr", "es"];

impl Default for Prefs {
    fn default() -> Self {
        Prefs {
            csv_separator: ";".into(),
            csv_decimal: ",".into(),
            organisation_key: None,
            language: "system".into(),
            auto_update_check: true,
        }
    }
}

fn single(text: &str, what: &str) -> Result<char> {
    let mut chars = text.chars();
    match (chars.next(), chars.next()) {
        (Some(c), None) => Ok(c),
        _ => Err(Error::Other(format!("{what} must be a single character"))),
    }
}

impl Prefs {
    pub fn load(config_dir: &Path) -> Prefs {
        std::fs::read_to_string(config_dir.join(FILE_NAME))
            .ok()
            .and_then(|text| serde_json::from_str(&text).ok())
            .unwrap_or_default()
    }

    pub fn save(&self, config_dir: &Path) -> Result<()> {
        let json = serde_json::to_vec_pretty(self).map_err(|source| Error::Json {
            what: FILE_NAME.into(),
            source,
        })?;
        atomic_write(&config_dir.join(FILE_NAME), &json)
    }

    /// Validates through `CsvOptions`: a comma separator with a decimal comma is refused.
    pub fn csv_options(&self) -> Result<CsvOptions> {
        CsvOptions::with_separator(single(&self.csv_separator, "CSV separator")?)?
            .with_decimal_separator(single(&self.csv_decimal, "CSV decimal separator")?)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn defaults_are_semicolon_and_decimal_comma() {
        let options = Prefs::default().csv_options().unwrap();
        assert_eq!(options, CsvOptions::default());
        assert!(options.decimal_comma && options.separator == b';');
    }

    #[test]
    fn language_defaults_to_system_and_old_files_keep_working() {
        assert_eq!(Prefs::default().language, "system");
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join(FILE_NAME), br#"{"csv_decimal": "."}"#).unwrap();
        assert_eq!(Prefs::load(dir.path()).language, "system");
        let de = Prefs {
            language: "de".into(),
            ..Prefs::default()
        };
        de.save(dir.path()).unwrap();
        assert_eq!(Prefs::load(dir.path()).language, "de");
    }

    #[test]
    fn comma_separator_with_decimal_comma_is_refused_and_tab_is_accepted() {
        let comma = Prefs {
            csv_separator: ",".into(),
            ..Prefs::default()
        };
        assert!(comma.csv_options().is_err());
        let ok = Prefs {
            csv_separator: ",".into(),
            csv_decimal: ".".into(),
            ..Prefs::default()
        };
        assert!(!ok.csv_options().unwrap().decimal_comma);
        let tab = Prefs {
            csv_separator: "\t".into(),
            ..Prefs::default()
        };
        assert_eq!(tab.csv_options().unwrap().separator, b'\t');
        for bad in ["", ";;", "x"] {
            let p = Prefs {
                csv_separator: bad.into(),
                ..Prefs::default()
            };
            assert!(p.csv_options().is_err(), "{bad:?}");
        }
    }

    #[test]
    fn automatic_update_check_is_on_by_default_and_old_files_keep_it_on() {
        assert!(Prefs::default().auto_update_check);
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join(FILE_NAME), br#"{"csv_decimal": "."}"#).unwrap();
        assert!(Prefs::load(dir.path()).auto_update_check);
        std::fs::write(
            dir.path().join(FILE_NAME),
            br#"{"auto_update_check": false}"#,
        )
        .unwrap();
        assert!(!Prefs::load(dir.path()).auto_update_check);
    }

    #[test]
    fn round_trip_old_files_and_garbage() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(Prefs::load(dir.path()), Prefs::default());
        std::fs::write(dir.path().join(FILE_NAME), br#"{"csv_decimal": "."}"#).unwrap();
        let loaded = Prefs::load(dir.path());
        assert_eq!(loaded.csv_decimal, ".");
        assert_eq!(loaded.csv_separator, ";");
        let changed = Prefs {
            organisation_key: Some("ORG".into()),
            ..loaded
        };
        changed.save(dir.path()).unwrap();
        assert_eq!(Prefs::load(dir.path()), changed);
        std::fs::write(dir.path().join(FILE_NAME), b"{ broken").unwrap();
        assert_eq!(Prefs::load(dir.path()), Prefs::default());
    }
}
