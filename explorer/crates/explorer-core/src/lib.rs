//! `explorer-core`: everything of the EU Data Explorer that is not UI.
//!
//! Prototype P0 scope: shared-folder access with signed manifests, checksum-verified snapshot
//! cache opened read-only, atomic changeset writing, and the signed release/update flow.
//! Query layer (B3), export (B4) and editing (B6) build on it.

pub mod changeset;
pub mod db;
pub mod edit;
pub mod editing_view;
pub mod error;
pub mod export;
pub mod fields;
pub mod fsutil;
pub mod github;
pub mod http;
pub mod manifest;
pub mod matches;
pub mod overlay;
pub mod peer;
pub mod pending;
pub mod pi;
pub mod query;
pub mod reconcile;
pub mod record_team;
pub mod release;
pub mod settings;
pub mod signing;
pub mod snapshot;
pub mod teams;
pub mod updater;

#[cfg(any(test, feature = "testkit"))]
pub mod testkit;

pub use error::{Error, Result};
