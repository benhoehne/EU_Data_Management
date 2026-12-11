//! Shared helpers of the editing tests: JSON-schema check of every written changeset and a
//! small environment (snapshot connection + queue in temp dirs).

#![allow(dead_code)]

use std::path::{Path, PathBuf};

use explorer_core::changeset::Changeset;
use serde_json::Value;

pub fn schema_validator() -> jsonschema::Validator {
    let schema: Value = serde_json::from_str(include_str!(
        "../../../../../contracts/changeset.schema.json"
    ))
    .expect("schema json");
    jsonschema::validator_for(&schema).expect("compile schema")
}

/// Validate a written changeset file against `contracts/changeset.schema.json` AND the
/// app's own parser; returns it.
pub fn assert_valid_file(path: &Path) -> Changeset {
    let bytes = std::fs::read(path).expect("read changeset");
    let instance: Value = serde_json::from_slice(&bytes).expect("json");
    let validator = schema_validator();
    let errors: Vec<String> = validator
        .iter_errors(&instance)
        .map(|e| format!("{e} at {}", e.instance_path()))
        .collect();
    assert!(errors.is_empty(), "schema violations: {errors:?}");
    Changeset::parse(&bytes).expect("app parser accepts it")
}

/// All files below `root` (relative paths, sorted).
pub fn files_below(root: &Path) -> Vec<PathBuf> {
    fn walk(dir: &Path, base: &Path, out: &mut Vec<PathBuf>) {
        let Ok(entries) = std::fs::read_dir(dir) else {
            return;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            if path.is_dir() {
                walk(&path, base, out);
            } else {
                out.push(path.strip_prefix(base).unwrap().to_path_buf());
            }
        }
    }
    let mut out = Vec::new();
    walk(root, root, &mut out);
    out.sort();
    out
}
