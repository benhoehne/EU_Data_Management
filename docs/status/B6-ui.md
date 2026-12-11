# B6 / B6a UI - editing, pending queue, conflicts, new fields, PI entry, match review (status report)

Branch `agent/B6-ui`, not pushed. `progress.md` and `docs/handover.md` not edited. Synthetic data only (mini snapshot in the Rust
tests, `explorer/ui/src/mock/` in the UI tests); `sync/runtime/` and `tmp/` never opened. No contract, Python or migration change.

> Review round after the first commits: fixed a render crash in the conflicts view for a match-decision conflict
> (`ConflictView.candidate` is the plain `CandidateView`, now typed and tested against a real `decide_match`
> conflict in Rust), moved the list assembly (`answer_query`, `QueryAnswer`, `PendingCellMark`) into
> `explorer-core::editing_view` and tested it on the contract fixture (pending PI in the cell + mark, PI-missing total,
> paging, the "select all" request `columns: []`, `page_size: 500`), asserted the bool text form (`"true"`/`"false"`),
> disabled Accept for `already_merged` candidates, kept a failing `reconcile` visible in the status line
> (`AppState.reconcile_error`), and widened the axe matrix (below). `explorer/design/brief.md` was edited (the new shortcuts
> are marked "proposed, pending owner approval").

## What was done
**Core (additive, `explorer-core`):** one new module `editing_view.rs` (+ `lib.rs` line). It needed crate-private helpers of `edit`
(pending choices, pending field definitions, cell entries), so the UI-facing assembly lives in the core with tests and the Tauri layer stays thin:
- `pending_summary` (the queue as readable lines: "PI of ALPHA: (blank) -> Aaron Example"), `edit_record` (user fields with stored / pending /
  effective value, choices incl. pending `add_choices`, **inherited value for projects**, suggestions for `user` fields), `field_catalogue`;
- `set_input_bulk` (one parse, one queue save, all or nothing), `create_fields` (one field for proposals, projects or both, **rolled back if the second
  definition is refused**, `is_match_key` always false);
- `pi_missing_effective` / `pi_missing_page`: like `pi::run_query_pi_missing`, but a **project that inherits its PI from its proposal is not listed**
  (the table shows that PI; `pi::pi_missing_ids` counts own values only);
- `candidate_list` / `overlaps_for_pair`: open candidates with `merges`, `effect` ("Merge into one record" / "Link as resubmission" / ...) and `overlaps` =
  the other open candidates that touch either record (only for merging kinds; flags `accept_queued`).

**Tauri (`src-tauri/src/edits.rs`, all `async`, SQLite and file work in `spawn_blocking`):** `pending_summary`, `discard_pending` (unsent only),
`send_changes` (structured `SendOutcome`: `offline` + message + `remaining`, never an error for an unreachable folder), `edit_state`,
`set_field_value`, `set_field_values`, `set_pi`, `pi_suggestion_list`, `list_conflicts`, `resolve_pending_conflict`, `list_fields`, `define_field`,
`add_choices`, `list_candidates`, `decide_candidate`, `pair_overlaps`, `create_manual_match`, `merge_history`, `undo_merge`. `run_query` got the optional
`pi_missing` argument and now returns `QueryAnswer` = `ViewResult` + `pending` marks; rows already carry the pending values (`overlay_page`).
`load_snapshot` runs `reconcile` itself (so the Settings window's load and the first load after a start are covered). The queue lives in
`<app local data>/pending/pending-<user>.json` (not in the snapshot cache), is re-opened when the user name changes, and a damaged file is an error
that is shown ("cannot be read ... nothing was changed"), never an empty queue. Menu: File > Send Changes Cmd+S, Unsent Changes..., Add Field... Cmd+Shift+N;
Edit > Edit Value, Set PI... Cmd+Shift+P, Match with... Cmd+Shift+M; View > PI Missing.

**UI (Svelte 5, B5 style, no new tokens):**
- Inspector user fields are **typed controls**: choice = pop-up (blank + choices, pending `add_choices` values included) with an "Add choice..." button;
  text = text field; number = text field with locale-aware parsing; date = date input; bool = checkbox + "Clear" (blank state is indeterminate "Not set");
  user = combo box (datalist: you, earlier entries); PI = combo box with `pi_suggestions`. Commit on Enter / leaving the field / choosing; Escape restores
  (a second Escape closes the pane); a reload never overwrites a field being typed in. Pending: dashed field + icon + words "Unsent" / "Sent, waiting for the
  operator" / "Not applied: see Conflicts" and the saved value next to it. Inherited project values are greyed italic with "(from proposal)"; typing writes the
  project's own value, an unchanged text writes nothing. Enter / F2 in the table opens the inspector and focuses the first field (PI).
- Table: pending cells italic with a clock icon + hidden text; Cmd/Ctrl+click, Shift+click, Space, Shift+arrows tick rows (check icon + "Selected" text, not colour);
  Cmd/Ctrl+A ticks every row of the filter; "N rows selected - Set PI... - Clear selection" in the filter summary.
- Toolbar: "PI missing" toggle (aria-pressed), "Send changes" with unsent badge (primary when something is waiting), Export is **off while PI missing is on**
  (explained in the tooltip). Below 820 px of content width the labels become icons (container query; names stay for assistive technology, tooltips added).
- Status line: "N unsent, M sent, waiting for the operator, K not applied" button (opens the list), last send result / offline text in the live region with Dismiss.
  Offline: "The shared folder is not reachable. 1 change is kept on this computer and will be sent when you choose Send changes again."
- Unsent-changes sheet: list, each unsent change has Discard; sent ones and conflicts are listed without discard.
- Conflicts view (sidebar count is real now): table Base / Yours / Current (with who/when), the operator's reason verbatim, "Re-apply on current" (value edits)
  and "Discard my change"; other kinds (incl. `add_choices`, decisions) show the reason and Discard only, with a hint.
- Add field sheet: name -> key (umlauts spelled out, contract pattern `^[a-z][a-z0-9_]{0,63}$`, editable, inline message), type, values for choice, proposals/projects/both.
  No archive action anywhere. "Add choice..." sheet.
- PI: "PI missing" filter (chip + toolbar), bulk sheet "Set PI for N rows" (one backend call, one changeset, empty = clear, skips rows that already have it), autocomplete.
- Match view: four groups with counts, two records side by side, signals as chips, effect in words, Accept / Reject / Skip (Skip is session-local, nothing is sent),
  pending decision shown ("Queued: Merge into one record. You can still change it."). **Before a merging accept with overlaps, a confirmation sheet lists the other open
  suggestions that get superseded** (and flags your own queued accepts, which would end in a conflict). "Match with..." (context menu / Edit menu / Cmd+Shift+M): kind,
  search for the other record, the same overlap warning, optional note. Merge history with "Undo merge..." and a sheet that says the pair will not be suggested again.
  Context menu: Edit..., Set PI (for N rows), Match with... (hidden for a multi-row selection), Copy ID, Copy row, Show inspector.

## Number rule (decision for the owner to veto)
The backend only accepts plain decimal text (`1234.56`); the UI converts first (`ui/src/lib/number.ts`, 40 table tests). Spaces, no-break/thin spaces and apostrophes are ignored.
Both `,` and `.`: the last one is the decimal mark, the other must group by three (`1.234,56` and `1,234.56` = 1234.56). Only `,`: decimal comma. Only `.`: decimal point
(`1234.56`, `0.5`, `1234.567`), two or more groups of three = thousands (`1.234.567`). **`1.234` (one group of exactly three digits after 1-3 digits) is refused as
ambiguous** with the message "could mean 1234 or 1.234. Write 1234 for the first, 1,234 for the second." (German reads it as 1234, English as 1.234.) No exponent.

## HIG reasoning (`.design-rules/references/hig/<page>.md`, headings checked to exist)
Typed fields `entering-data.md › Best practices` (offer choices instead of typing, validate as soon as the value is entered, number formatting), `text-fields.md › Best practices`,
pop-up `pop-up-buttons.md › Best practices` ("Custom option" = "Add choice..."), combo box `combo-boxes.md › Best practices` (custom value plus likely choices: PI, person),
checkbox `toggles.md › Desktop (macOS) › Checkboxes`, date `pickers.md › Desktop (macOS)`; sheets for the one-task flows `sheets.md › Best practices`, `› Desktop (macOS)`
(Add field, Add choice, Set PI, Match with, Unsent changes, the two confirmations); confirmation before a consequence that cannot be taken back by the user `alerts.md › Best practices`
(applied to the merge accept and undo-merge sheets: the text names the effect); discard of an unsent change is immediate because it is cheap and visible `undo-and-redo.md › Best practices`;
context menu `context-menus.md › Best practices` (hidden, not dimmed, also in the menu bar - the new items are in Edit, only Copy ID/Row are not); toolbar `toolbars.md › Actions`
(labels give way to icons with tooltips when space runs out); status never by colour alone (icon + words) `accessibility.md › Vision`. *Own judgement:* inline editing in the inspector (no separate
edit mode: the brief says "edit Enter" and the form is short), commit on leaving a field, "Skip" as a session-local hide, the three extra shortcuts, rows dropping out of the PI-missing list as soon as a PI is queued.

## Tests (macOS, Node 24, all green on the final commit)
- `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings`: clean.
- `PYTHON=<repo>/.venv/bin/python REQUIRE_PYTHON_PUBLISHER=1 PYTHONPATH=<worktree>/sync/src cargo test --workspace`: all pass. New: `tests/editing_view.rs` (7: edit state with pending + choices,
  summary text for all kinds, bulk all-or-nothing, field for both entity types rolled back, overlaps for accept incl. queued accept, overlaps of a manual match, inherited PI not "missing"),
  `tests/ipc_editing.rs` (the keys of every editing JSON against `ipc-shapes.json`, incl. a real conflict), `src-tauri`: offline send keeps the queue and later writes only `inbox/alice/`,
  queue follows the user / damaged file refused and untouched, `SendOutcome`/`QueryAnswer`/`PendingCellMark` shapes.
- `python3 scripts/check_bundle_config.py` OK (no blocking call in a sync command); `python3 -I design/contrast.py` all pairs pass (tokens untouched).
- `npm run check` 0 errors; `npm test` 89 passed (new: number/key tables, typed fields, pending, inherited, send, offline, discard, conflict re-apply and discard-only, add field, add choice,
  PI missing, bulk PI, suggestions, overlap warning, undo merge, match with, mock-vs-IPC shapes for the editing commands, and a **registry test**: `generate_handler!`, `api.ts` and the
  mock list the same commands and every backend command is `async`); `npm run build` ok (no mock strings in `dist/`); `npm run test:e2e` 36 passed (20 B5 + 16 new).
- Playwright e2e (mock backend): edit -> pending -> send (Cmd+S); offline; conflict re-apply; add field (keyboard shortcut); bulk PI (PI missing, Cmd+A, Cmd+Shift+P, one `set_pi` with all ids);
  match accept with the overlap warning; undo merge; match with... from the context menu; keyboard only Enter -> type -> Escape -> type -> Tab. Axe (WCAG 2.0/2.1 A+AA): **no serious or critical findings**
  on the editing inspector (with an inline error), pending sheet, offline status, conflicts, add-field, PI, match-with, matches, accept sheet, empty conflicts - light and dark at 1280 and 700 px (all of them, via `expectNoSeriousViolationsEverywhere`).
- `pytest` (`sync/`, `PYTHONPATH=<worktree>/sync/src`) and `ruff check .` clean.
- Screenshots: `explorer/design/reviews/B6/*.png` (23 files). The B5 PNGs were rewritten by the e2e run and reverted with `git checkout` (not committed).

## Not verified
- The real window: native menu items and accelerators (Cmd+S etc. are delivered twice on some platforms; the 150 ms guard covers it, tested at unit level only), the Tauri commands end to end
  (only the pieces below them are tested: core, `send`, queue handling, JSON shapes; there is no `AppHandle` in tests), WKWebView / WebView2 rendering of `<datalist>`, `<input type="date">` and the
  indeterminate checkbox. A macOS and a Windows manual checklist are needed (offline send with a really disconnected OneDrive folder, a real conflict from two users, VoiceOver/NVDA on the editing form).
- The Python ingest was not run against changesets from the UI path (the core's `editing_python.rs` covers that for the same `Editor` calls).
- Sort, filter and facets still use snapshot values (core limitation 3): after a bulk PI the table cell shows the new value, but a PI sort/filter does not see it until the next snapshot,
  except "PI missing", which does count pending PIs.

## Not done / reduced
"Show merged" toggle for merged records (plan B6a) and a "PI missing" group *inside* the match view (it is a link to the filtered list); "Match with..." needs a selected row (no
picker for the first record); a sent change cannot be withdrawn (core: sent entries are with the operator); column resize, alternating rows (B5 cuts) unchanged.

## Open points / decisions for the owner
1. **Export while "PI missing" is on is disabled.** `export_rows` takes the plain request, so it would silently export all rows. A proper fix is an `export` that takes the same filter (small, additive); say if wanted.
2. **Overlap warning is conservative:** which side is merged is decided at ingest (`merge.py`), so any other open candidate touching *either* record is listed (the real supersession may hit fewer). Candidates are not organisation-scoped
   in the contract; the sidebar count (`matches_open`, all open) equals what the view lists.
3. **Shortcuts beyond the B0 map** (owner may veto): Cmd/Ctrl+S, +Shift+N, +Shift+P, +Shift+M, F2, Space, Cmd/Ctrl+A in the grid.
4. **Number rule** above (`1.234` is refused rather than guessed).
5. After a bulk PI the rows leave the "PI missing" list at once (pending counted), which is intended but can surprise; an undo is "Discard" in the unsent list.
6. The queue file sits in the app's local data folder; a user who is renamed in Settings gets a new (empty) queue, the old file stays (the old user's unsent changes are not lost).
