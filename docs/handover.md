# Handover – state on 2026-12-11 (Windows → Mac)

Coordinator notes for the next Claude Code session. Read after `CLAUDE.md`,
`docs/entwicklungsplan_v2.md` and `progress.md` (plan v2 status table). Replace this file when the
next handover is written.

## 1. State

`main` = `origin/main`, all agent branches merged, CI-relevant checks green locally:
`pytest` (exit 0), `ruff check .`, `cargo fmt --check`, `cargo clippy --workspace --all-targets
-D warnings`, `cargo test --workspace`. CI results on GitHub for the latest commits were **not**
checked yet.

Done on 2026-12-11 (reports in `docs/status/`):

| Step | Result |
|---|---|
| Release automation | `.github/workflows/release.yml`: tag `vX.Y.Z` on `main` → build → approval in environment `release` → minisign signing with secret `MINISIGN_KEY` → GitHub release. `make_release.py --expect-public` refuses a key that does not match the embedded public key. Never run yet. |
| Production key | New key id `8F30257548BD49F1`, public half in `explorer/src-tauri/pubkey/minisign.pub`. Private key only in git-ignored `sync/runtime/keys/minisign.key` on the Windows machine; owner copies it to the Mac by hand. The installed 0.0.1 test build trusts the old key → reinstall once. |
| Agents | `CLAUDE.md` + `.claude/agents/*.md` (contract, sync-identity, sync-ops, design, rust-core, rust-ui, qa), all `model: sonnet`. Agents work on `agent/<step>` branches in worktrees, write `docs/status/<step>.md`, never edit `progress.md`, never push. The coordinator merges. |
| A1 | `portal-sync identity-report` (needs `retain_raw_exports = true`). |
| A2 | Migration `0004` aliases; `[identity] link_by_draft_id` off until D1. |
| A3/A4 | Migration `0007`; PI matching, merges with undo, `portal-sync matches …`, proposal→project links. Provisional thresholds. |
| A5 | Migration `0005`; `contracts/` (schema, changeset/manifest JSON schemas, fixture builder). Draft, not frozen. |
| A6/A8 | Migration `0006`; `portal-sync cycle|publish|recover|status`, six publish guards, `docs/operator-runbook.md`. |
| B0 | Design brief, tokens, contrast check (`explorer/design/`), submodule `.design-rules`. |
| B2–B4 | Rust changeset/manifest aligned to contract, query layer, XLSX/CSV export, parity tests vs Python. |
| G0 (QA) | CI review, `design` CI job, `docs/status/G0.md`. |
| e2e | `sync/tests/test_e2e_loop.py`; fix: alias resolution follows `merged_into`. |

Migration chain: 0001 → 0002 → 0003 → 0004 aliases → 0005 contract → 0006 publish_log → 0007 match_links.

## 2. Owner tasks

On the Mac (details: `docs/mac-todo.md`):
1. Copy `minisign.key` from Windows to `sync/runtime/keys/` on the Mac (password manager / USB).
2. `brew install gh`, `gh auth login`.
3. Create environment `release` (you as required reviewer, deployments only from `main` / tags `v*`).
4. `gh secret set MINISIGN_KEY --env release < sync/runtime/keys/minisign.key`; back up key, 2FA on.
5. Run workflow *release* manually with `0.0.2` (dry run), then tag `v0.0.2` and approve.
6. P0.3 macOS checks; Mac dev setup (Rust, Node, Python venv) for B1.

On Windows (operator machine): set `retain_raw_exports = true` and keep weekly fetches running
across a submission deadline (input for D1/G1). Reinstall the 0.0.1 test build.

## 3. Open owner decisions / questions

Gateways:
- **G3 – contract freeze** (`contracts/`, `docs/status/A5.md`, `A6.md`). Coordinator drafts to confirm:
  - `decide_match` requires the candidate to be `open` (schema could become `const: open`).
  - `create_match` counts as the author's own decision.
  - The published snapshot strips raw payload and sync tables, but **keeps** partner PIC and
    `source_key` (the Rust layer needs them; contract text must say so).
- **G-D1 – design** (`explorer/design/brief.md`): approve; confirm Heidelberg colours against the
  CD manual (sand `#F4F1EA` is a placeholder) and permission for seal/logo.
- **D1 / G1** – identity of drafts, after the identity report on real data.
- **G2** (later) – matching thresholds; is a `pi_email` match key needed?
- **P0.3 / G-P0** – pilot device matrix.

Open questions (unanswered):
1. Should a record that was merged away keep receiving portal updates? Since the e2e fix, an
   import that contains a merged-away record is no longer blocked as `conflicting_aliases`
   (see `docs/status/e2e.md`).
2. Search is not Unicode-case-insensitive (`ökologie` misses `Ökologie`). Fix on both Python and Rust?
3. CSV export: decimal separator `.` or `,` by default?
4. Should merged records also be hidden in the old FastAPI web UI?

## 4. Technical backlog (can be done without the owner)

- `choose_survivor` tie-break uses a random UUID → make deterministic.
- A merge leaves an identical PI row on the absorbed record.
- No `portal-sync release` command (release tooling is `sync/scripts/make_release.py`).
- Acronym-history search missing in Rust.
- User fields of type `number`/`date` sort and filter as text.
- After `recover`, the first fetch bumps every record's version once (`source_hash` not published).
- Plan says the contrast check is `.mjs`; it is Python (`explorer/design/contrast.py`) → update plan.
- Check GitHub Actions results for the latest `main` commits (needs `gh` or the web UI).
- Clean up local agent worktrees/branches on Windows (`.claude/worktrees/`, `agent/*`, `worktree-agent-*`).

Needs the Mac (Node): **B1** Svelte UI shell, then **B5–B8** (screens, settings, packaging).
Agent: `rust-ui`, after G-D1 (design approval) ideally, but the shell can start on the draft tokens.

## 5. Machine notes

- Windows: no admin → no `gh`, no Node. Python `.venv\Scripts\python.exe`; Rust in `~/.cargo/bin`.
- Mac: admin. Python `.venv/bin/python`. After cloning: `git submodule update --init` (`.design-rules`).
- Tests that use the Python publisher from Rust need an **absolute** `PYTHON` path and
  `REQUIRE_PYTHON_PUBLISHER=1`.
- `pytest -q` sometimes prints no summary line in Claude Code; judge by exit code and `-rfE`.
- The master database has exactly one writer (operator machine, Windows for now); the Mac does not
  run `portal-sync cycle` unless that is decided.

## 6. Starting prompt for the next session

```text
We continue the EU_Data_Management project on my Mac (admin machine; the Windows machine has no
admin rights). Read CLAUDE.md, then docs/handover.md, docs/mac-todo.md, progress.md (plan v2 status
table) and docs/entwicklungsplan_v2.md.

Working rules:
- You are the coordinator. Subagents use model sonnet (role definitions in .claude/agents/), each in
  its own worktree on a branch agent/<step>; they write docs/status/<step>.md and never push or edit
  progress.md. You merge, run the full checks and update progress.md and docs/handover.md.
- When stuck or unsure, consult the advisor.
- Push to main is fine after green checks. Never tag or publish a release without asking me.
  Never print, read or commit key material (sync/runtime/keys/).
- Stop at 🛑/◆ points in the plan and ask me.

First:
1. Check the Mac setup (git pull, git submodule update --init, Python venv, Rust, Node, gh) and
   tell me what is missing, with the commands to install it.
2. Walk me through docs/mac-todo.md §1 (release environment, secret, dry run of the release
   workflow); check the CI results of the latest main commits with gh.
3. Then ask me the open G3 / design / backlog questions from docs/handover.md §3 and start the
   agents on what is unblocked (B1 Svelte shell needs Node, which is available here; backlog
   items from §4).
```
