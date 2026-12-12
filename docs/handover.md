# Handover – state on 2026-12-12 (Mac session)

Coordinator notes for the next Claude Code session. Read after `CLAUDE.md`,
`docs/entwicklungsplan_v2.md` and `progress.md` (plan v2 status table, the authoritative per-step
record). Replace this file when the next handover is written.

## 1. State

`main` = `origin/main`. Merged agent branches and their worktrees are removed. Full local checks
green after every merge (commands in §5 and `CLAUDE.md`). Per-step reports: `docs/status/<step>.md`.

**Releases:** v0.0.2 and v0.0.3 published and verified (minisign key id `8F30257548BD49F1`).
**v0.0.4** released and verified (tag on `468c5ba`: localisation, B7 packaging, B9 teams backend,
macOS in-place update). **v0.0.5** released and verified (tag on `b7373c8`: personal fields, G-D2
polish, resizable columns, copy / Filter by this value). The automatic in-place update 0.0.4 → 0.0.5
worked on the Mac (replaced + restarted, no *Open Anyway*); Windows in-place update still to test.
**v0.0.6** released and verified 2026-12-12 (tag on `2033835`): the version for the tester pilot
(B8) the following week; one-page `docs/tester-sheet.md`. **v0.0.7** (tag `v0.0.7` on `00f27e9`,
owner approved 2026-12-12): D19/B10 peer overlay + held conflicts, B11 self-service teams. After it is
verified, `min_app_version` goes to 0.0.7 in the owner's `sync/config.toml` (owner decision) and the
next `cycle` republishes. Next release: propose, do not tag without the owner.

**Done on 2026-12-11** (all in `progress.md`): Mac setup, Dependabot, release environment, G3 contract
freeze (v1 → v1.3 additive since), G-D1 design approval, B1 Svelte shell, identity/query/ops/sync
backlogs, operator handover (`0008`), B5 screens, B6-core + B6 UI (editing, conflicts, matches),
owner's list fields (`add_choices`, `fields apply`, derived portal columns, carry-over),
localisation EN/DE/FR/ES, B7 packaging, macOS in-place update, G7 automated rehearsal, B8 user guide
(+ refresh with screenshots), D18 teams (B9 backend + UI), G-D2 review + fixes, G2-prep analysis.

**Done on 2026-12-12:** B9a personal fields (contract v1.4, `0010`), runbook audit, write guards on
every master-writing command (`ops/write_guards.py`), UI polish 2 (column reorder, resizable
inspector, call year), v0.0.6 + tester sheet, **D19 / B10** (contract v1.5, migration `0011`
`held_operations`, peer overlay `explorer-core/src/peer.rs`, `portal-sync conflicts list/resolve`),
**B11** (contract v1.6 `set_team`, no migration; Team choice + known names in Settings). Teams on
the master: HRS (owner's 9 list fields), MedHD, MedMA in `sync/runtime/teams.toml` – owner applies.

**Running at handover time:** nothing besides the v0.0.7 release run.

## 2. Next steps

1. Verify v0.0.7 after the owner approves (`verify_release.py`, as for 0.0.4–0.0.6); record it in
   `progress.md`; then set `min_app_version = "0.0.7"` in `sync/config.toml` (owner runs `cycle`).
2. Owner: `portal-sync teams apply runtime/teams.toml` (dry run first) + `cycle`; then everyone joins
   a team in the app (B11). `teams apply` stays as built: the file does not re-add people who left in
   the app; `--remove-missing` makes the file win (owner decision 2026-12-12).
3. Tester pilot (B8) with 0.0.7. Open on Windows: in-place update, copy (Ctrl+C / inspector buttons),
   Alt+←/→ column move, peer overlay through OneDrive between two machines.
4. G-D2 on-device checks (VoiceOver, NVDA, native menu Select All, WebView2 text scaling, forced
   colours); leftover polish C5 (View/Window/Help menu items), C6 (Discard undo), K4/K7, P3/P5.

## 3. Open owner decisions / questions

- **G2 matching sign-off:** gap analysis in `docs/status/G2-prep.md` (same PI, same call, one with a
  portal number, title and acronym changed → no suggestion). Options A keep / B suggest with capped
  score and topic guard / C identity-report hint only. Strict `xfail` test documents the gap.
- **D1 / G1:** weekly `cycle --fetch` on the Mac across a submission deadline, then
  `portal-sync identity-report` (counts only). `retain_raw_exports = true` is set.
- German texts: `matches.title` key now unused (heading removed in G-D2); "(eigener)" vs "(eigene)".
- B9: "Show other teams' fields" toggle governs columns/filters only; inspector always lists other
  teams collapsed. Owner OK?
- FR/ES native review of `explorer/ui/src/lib/i18n/{fr,es}.ts`.
- Apple Developer ID / notarisation (paid) would remove *Open Anyway* on fresh installs – owner's call.
- **P0.3 / G-P0** – macOS checks deferred by owner; Win 11 column partly done.
- Owner decisions recorded today: personal fields (D18 / B9a), non-team users create only shared
  fields, glass look dropped, standard Tauri install folder, uninstall Keep/Delete/Cancel, "System"
  language default, core errors and XLSX sheet names stay English, `ß` ≠ `ss`.

## 4. Technical backlog (no owner needed)

- Merges recorded before 2026-12-11 moved aliases to the survivor; alias-only portal matches for
  those absorbed records still go to the survivor. Only relevant if real merges exist (data
  migration `0008` would fix it).
- `recover` refuses snapshots published before G3 (no `proposal_links`) – only relevant if a pilot
  snapshot exists.
- `typescript` pinned to 6.x (svelte-check 4.7.9 crashes on TS 7).
- `sync/runtime/cycle.lock` (empty, 11:37 UTC) and `sync/config.toml` were created by the owner's
  own setup before the agents started; the test suite does not touch `sync/runtime/` (mtime
  unchanged after four full runs). Open: does the owner run `portal-sync` on the Mac (one-writer
  rule, D9)? If not, the lock is stale.
- Windows: clean up old `.claude/worktrees/`, `agent/*`, `worktree-agent-*` there.

## 5. Machine notes

- Windows: no admin → no `gh`, no Node. Python `.venv\Scripts\python.exe`; Rust in `~/.cargo/bin`.
- Mac: admin. Python `.venv/bin/python`. After cloning: `git submodule update --init`.
  Owner keeps a personal `sync/config.toml` (git-ignored) next to `config.example.toml` – keep both.
- **Agent worktree traps** (put into every brief): the root `.venv` editable install points at the
  main checkout → run Python with `PYTHONPATH=<worktree>/sync/src` and check `portal_sync.__file__`;
  run `git submodule update --init` in each worktree; only one agent may add an Alembic revision
  (next free: `0012`); after merging, check `git status --ignored` in the worktree for files `.gitignore`
  swallowed.
- `pytest -q` sometimes prints no summary line; judge by exit code and `-rfE`.
- The master database has exactly one writer: currently the **Mac** (operator role movable via
  `portal-sync handover export/import`, D9).

## 6. Starting prompt for the next session

```text
We continue the EU_Data_Management project on my Mac. Read CLAUDE.md, then docs/handover.md,
progress.md (plan v2 status table) and docs/entwicklungsplan_v2.md.

Working rules:
- You are the coordinator. Subagents use model sonnet (role definitions in .claude/agents/), each in
  its own worktree on a branch agent/<step>; they write docs/status/<step>.md and never push or edit
  progress.md. You merge, run the full checks and update progress.md and docs/handover.md.
- When stuck or unsure, consult the advisor.
- Push to main is fine after green checks. Never tag or publish a release without asking me.
  Never print, read or commit key material (sync/runtime/keys/).
- Stop at 🛑/◆ points in the plan and ask me.

First: work through handover §2, then ask me the open questions in §3.
```
