# Handover – state on 2026-12-11, evening (Mac session)

Coordinator notes for the next Claude Code session. Read after `CLAUDE.md`,
`docs/entwicklungsplan_v2.md` and `progress.md` (plan v2 status table). Replace this file when the
next handover is written.

## 1. State

`main` = `origin/main`, all agent branches merged and removed (worktrees too). Full checks green on
the Mac: `pytest`, `ruff check .`, `npm ci && npm run check && npm test && npm run build`
(`explorer/ui`), `check_bundle_config.py`, `contrast.py`, `cargo fmt --check`,
`cargo clippy --workspace --all-targets -D warnings`, `cargo test --workspace` with
`PYTHON=<abs>/.venv/bin/python REQUIRE_PYTHON_PUBLISHER=1`.

Done on 2026-12-11 (Mac session; reports in `docs/status/`):

| Item | Result |
|---|---|
| Mac setup | `.venv` (Python 3.11), Rust stable 1.100.1 (+ x86_64 target), Node 24, `gh` logged in |
| Dependabot | PRs #1–#7 merged (checkout v7, setup-python v7, upload/download-artifact v7/v8, calamine 0.40, rust_xlsxwriter 0.105, zip 8) |
| Release environment | `release` with owner as required reviewer (`prevent_self_review: false`), deploy policies `main` + `v*`; secret `MINISIGN_KEY` set by the owner. Dry run `0.0.2` started (run 48779221917) – see §2 |
| G3 | **Contract v1 frozen** (`docs/status/G3.md`). Snapshot keeps `source_key`, PIC, `source_hash`; `decide_match.base_status` const `open`; manifest schema strict, Rust reader lenient (`format_version` checked first). v1.1 (additive): `acronym_history` published |
| G-D1 | **Design approved and finalized against the Heidelberg CD manual** (`docs/status/G-D1.md`, brief §9–§10). Colours confirmed (manual p. 10). Owner: logo bundled in the app, **seal as app icon**; derived assets in `explorer/design/brand/` (NOTICE: © Universität Heidelberg). Originals + manual stay git-ignored in `docs/` |
| B1 | Svelte 5 + TS + Vite shell, Vitest, Node in CI (`docs/status/B1.md`). P0 functions live in a "Setup" view |
| Identity backlog | deterministic survivor, PI dedupe on merge (undo-safe), absorbed records keep their own portal updates (owner decision) |
| Query backlog | umlaut search, acronym history, typed number/date user fields, CSV decimal `,` default, merged records hidden in web UI (Python + Rust, 132 parity cases) |

Later still: **ops backlog** (`portal-sync release mirror`, status shows hand-over state, readable run
report), **B6-core** merged (`docs/status/B6-core.md`; open points 1–8 there are inputs for the B6 UI),
**v0.0.3 tagged** (folder-dialog fix; waits for owner approval), owner's existing EU list analysed
(decisions pending in git-ignored `tmp/field-decisions.md`; real CSV in `tmp/`, never commit).

Later the same day: operator handover (`0008`, movable single writer, owner decision D9), brand
follow-up (squircle icon, negative logo), flaky Windows ingest test fixed (negative file age).

Fixes made by the coordinator: `.gitignore` `lib/` (Python) hid `explorer/ui/src/lib/` → negated;
`acronym_history` was missing from the publisher whitelist → added (otherwise the new search is
empty in the app).

## 2. Next steps

0. **Operator on the Mac (owner, 2026-12-11):** done so far: fresh master on the Mac, first live
   `fetch --auto` (2040 proposals, 446 projects; `draftId` present in proposals), `cycle` published
   seq 1 with 10 PI-missing candidates. Then: the owner
   tests the Explorer with it, then moves the operator role to Windows with
   `portal-sync handover export/import` (`docs/operator-runbook.md`). Open question to the owner:
   does the old Windows master hold anything not from the portal (v1 annotations)? If yes, move it
   to the Mac first instead of starting a fresh master. First live run of `fetch --auto` pending.

1. **v0.0.2 is released** (2026-12-11, verified). Owner installs it on the Mac and Windows (the 0.0.1
   test build trusts the old key → reinstall once). Verification script used: download the
   release assets and check the minisign signature of `latest.json` against
   `explorer/src-tauri/pubkey/minisign.pub`, version, sha256 and size of each installer.
2. **B5** (rust-ui): screens per brief; integrate the logo (brief §10.2: sidebar header + About,
   srcset, **negative logo in dark mode**, no plate); move "Setup" into a settings window (⌘,); range filter inputs for
   `number`/`date` user fields (`Kind` gained `number`, `day`); CSV decimal separator setting passed
   to `CsvOptions`; Playwright + axe + screenshots; generated TS types instead of hand-copied.
3. **B6 / B6a UI** after B5: core is merged; build the screens on its API. Warn about overlapping
   candidates before a merge decision (B6-core open point 1).
4. **Fields from the owner's list** (owner decided 2026-12-11; decisions in git-ignored
   `tmp/field-decisions.md`, real definitions in git-ignored `sync/runtime/fields.toml`: Status (14),
   Fachgebiet (5), Berater (5), Institut (71) as dropdowns; Kontaktdaten Projektleiter, Bemerkung Status,
   Interne Bemerkung, Anschubfinanzierung as text; Overhead as number; on proposals **and** projects;
   all visible to all app users; **no import of the old list rows – fields start empty**).
   - Package a merged: `add_choices` (contract v1.2) + `portal-sync fields apply` (`docs/status/fields-v1.2.md`).
     The owner applies `sync/runtime/fields.toml` after `git pull`. Open: UI "Add choice" action and
     `ConflictKind::AddChoices` display (B6 UI); `fields apply` relabels system fields like `pi` if listed.
   - Package b merged (`docs/status/derived-columns.md`; open label/visibility points there): portal-derived columns in Python explore + Rust query with parity:
     own organisation's role, own requested EU contribution ("Antragssumme"), call year
     ("Ausschreibungsjahr"), own EU contribution of the linked project ("Bewilligungssumme"); acronym
     and title as separate columns. Own row = partner `source_key` == `organisation_key` (no PIC in the
     repo). Plus carry-over: a project shows its linked proposal's user values when it has none of its
     own (rules for edits/multiple links to be fixed in the brief). Checked against the owner's list
     (counts only): role 318/323, call year 304/312, requested sum = own share 98/165 (+56 within 5 %).
   - Fixed on the way: `cycle` phase 3 now creates the A4 number links (fresh master had 0; 341 on a copy).

## 3. Open owner decisions / questions

- **D1 / G1** – identity of drafts: needs `retain_raw_exports = true` on Windows + weekly
  `cycle --fetch` across a submission deadline, then `portal-sync identity-report` output.
- **P0.3 / G-P0** – macOS checks **deferred by owner** (Mac app used only by the owner for now);
  Win 11 column partly done (`docs/windows-deployment.md` §4).
- **G2** (later) – matching thresholds; `pi_email` key?
- Design: done 2026-12-11 (`docs/status/brand-followup.md`): app icon = seal on a sand squircle
  (owner OK); negative logo derived per manual p. 6 (owner: none exists, create one) – replace it if
  Kommunikation und Marketing ever supplies an official one. At 16/32 px the seal reads as a red disc.
- Search: owner 2026-12-11: `ß` and `ss` stay distinct and both searchable – that is the current
  behaviour (lower case, no casefold). Text sort is not German-aware.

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
  (next: `0009`); after merging, check `git status --ignored` in the worktree for files `.gitignore`
  swallowed.
- `pytest -q` sometimes prints no summary line; judge by exit code and `-rfE`.
- The master database has exactly one writer (Windows operator machine).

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

First: finish the release dry run check (handover §2.1), then start B5 (rust-ui).
```
