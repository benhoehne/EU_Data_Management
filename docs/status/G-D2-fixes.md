# G-D2-fixes - status report

Branch `agent/G-D2-fixes` (committed, not pushed). Agent: rust-ui.

## Result
All findings that blocked G-D2 are closed and the re-review (section "Re-review" in
`explorer/design/reviews/G-D2/report.md`) says **G-D2 passes**. Fresh screenshots: `explorer/design/reviews/G-D2/after/`.

## What was done
- A1: inspector docks only above 68.75 rem (1100 px): CSS container query and `ui.sheetMode` (replaces the `matchMedia` in `Inspector.svelte`) change together; the default 920 px window opens a sheet and keeps Send/Export visible.
- A2: all breakpoints in rem via container queries on `#app`/`.content` (follow the text size); toolbar wraps.
- A3: sheet-mode inspector is modal (dialog role, inert sidebar/content, scrim, Tab wrap, Esc, focus back to the table).
- A4: focus ring on the active row; selected, focused and ticked rows are distinct (light, dark, forced colours).
- C1: custom Edit > Select All (`select-all`) routed by the UI (field: select text; table: tick all rows); Settings/About get a plain select-all via Rust eval.
- C2: list-only toolbar controls only on list views. C3: one primary button at most in Settings (Install when offered), `h1` visually hidden.
- K1: empty message under the table header, centred, with "Clear filters" (new string in en/de/fr/es). K2: duplicate headings removed, hierarchy h1 > h2 > h3.
- Brief section 7 updated (no glass; owner decision 2026-12-11), section 4 updated for the 1100 px / rem breakpoints.
- Could/polish done: C4, C7, K3, K6, K8, P1, P2, part of A6. Left: A5, C5, C6, K4, K5, K7, P3, P4, P5, native 17 px checkboxes.

## Tests
- `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings`, `cargo test --workspace` (with `PYTHON`, `REQUIRE_PYTHON_PUBLISHER=1`, `PYTHONPATH`): green.
- `python3 explorer/scripts/check_bundle_config.py`, `python3 -I explorer/design/contrast.py`: ok.
- `npm run check` 0 errors; `npm test` 144 passed (one new: select-all); `npm run build` ok; `npm run test:e2e` 68 passed, 17 skipped (opt-in review spec); the new `e2e/gd2-fixes.spec.ts` (16 tests incl. the axe matrix en/de x light/dark x 1280/920/700/200 %) is part of it.
- `pytest` and `ruff check .` in `sync/`: green (no Python file changed).
- Regenerated screenshots in `B5`, `B6`, `B9`, `i18n` were reverted.

## Existing tests changed
`i18n.spec.ts` expects `h1` "Vorschläge"/"Konflikte" (the old duplicate `h2` "Zuordnungsvorschläge" is gone; key `matches.title` is now unused, kept). Specs that looked for the `complementary` inspector use `aside.inspector` (it is a `dialog` in sheet mode).

## Open points / verify on device
VoiceOver/NVDA, the native Select All item on macOS, WebView2 text size at 150-200 %, forced colours on Windows (see the report). The `window-vibrancy` crate is only a transitive dependency of Tauri; nothing in the app uses it.

## Decisions for the owner
None blocking. Optional: Discard undo (C6), F6 pane cycle (A5), Help/View menu additions (C5).
