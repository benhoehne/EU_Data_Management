//! `explorer-core`: everything of the EU Data Explorer that is not UI.
//!
//! Prototype P0 scope: shared-folder access with signed manifests, checksum-verified snapshot
//! cache opened read-only, atomic changeset writing, and the signed release/update flow.
//! The query layer, export and editing follow in steps B2-B6.

pub mod changeset;
pub mod db;
pub mod error;
pub mod fsutil;
pub mod github;
pub mod http;
pub mod manifest;
pub mod release;
pub mod settings;
pub mod signing;
pub mod snapshot;
pub mod updater;

#[cfg(any(test, feature = "testkit"))]
pub mod testkit;

pub use error::{Error, Result};
