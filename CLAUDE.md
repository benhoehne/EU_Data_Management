# EU_Data_Management – instructions for Claude Code

Monorepo: `sync/` (Python `portal-sync`), `explorer/` (Rust/Tauri 2 app), `contracts/`, `docs/`.
The repository is **public**: no real records, tokens, organisation IDs, personal paths or keys.

Read first: `docs/entwicklungsplan_v2.md` (plan, decisions, gateways) and `progress.md` (status).

## Rules for every agent (plan §0)
1. Synthetic fixtures only. Machine-local data lives in git-ignored `sync/runtime/` (`docs/local-files.md`).
2. Every schema change is a new Alembic revision, tested on a copy of a database.
3. Done = tests green + `ruff check .` (from `sync/`) / `cargo clippy --workspace --all-targets -D warnings`
   + `cargo fmt --check` (from `explorer/`) + docs updated.
4. Never delete business records, never merge on a fuzzy match without a human decision, never write
   to the shared folder or Microsoft Lists without an explicit publish/apply step.
5. The Explorer app writes only to `inbox/<user>/` of the shared folder.
6. Stop at every 🛑 breakpoint and ◆ decision point of the plan and report; do not decide for the owner.
7. **Do not edit `progress.md`** (parallel agents would conflict). End your work with a short report
   (what, tests, open points) and write it to `docs/status/<step>.md`; the coordinator merges it.
8. Work on a branch `agent/<step>`; never push to `main`, never tag, never publish a release.

## Commands
- Python: `.venv\Scripts\python.exe` at the repo root; run `pytest`, `ruff check .` from `sync/`.
- Rust: from `explorer/`: `cargo test --workspace`.
- Release (automated, `.github/workflows/release.yml`): push tag `v<x.y.z>` on `main`; the job waits
  for approval in the `release` environment, then signs and publishes. Never sign locally with the
  production key and never print or commit key material.

## Agents (`.claude/agents/`)
contract, sync-identity, sync-ops, design, rust-core, rust-ui, qa – roles as in plan §0.
