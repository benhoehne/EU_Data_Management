# G-D2-polish: remaining could/minor items of the G-D2 reviews

Branch `agent/G-D2-polish`. Scope: `explorer/src-tauri`, `explorer/ui`, `explorer/crates/explorer-core` (pending queue only).

## Items

| Item | Result | Notes |
|---|---|---|
| N1 `aside role=dialog` | done (already on main) | `Inspector.svelte` is already a `<div class="inspector" role={modal ? "dialog" : "complementary"}>`; no `aside` in CSS or e2e. Added a regression e2e. |
| N3 version wraps at 920 px | done (already on main) | `.statusline .version` is hidden under `@container content (max-width: 60rem)`. New e2e checks DE and EN at 920 px with a pending change: status line is one line, version hidden. |
| C6 undo of Discard | done | Unsent discard already had an in-sheet "Discarded: ... Undo" (deferred removal, so the entry is never touched; kept as is). New: discarding a **conflict** is now undoable. Core: `PendingQueue::remove_undoable` / `undo_remove` keep exact copies (id, state, base value, position) in memory only (never in a file, never the shared folder); `resolve_conflict(Discard)` uses it; Tauri command `undo_conflict_discard`. UI: StatusLine has an always-present `role="status"` live region showing "Change discarded. [Undo]" for 8 s; the button is keyboard reachable (aria-label key `resolve.undoAria`, 4 languages). Tests: 2 Rust unit tests (exact restore at position + persisted, refusal on duplicate / plain remove), an assertion in `tests/editing.rs`, e2e (discard, Undo with keyboard, same entry id and state, fade after 8 s, axe). |
| K4 uneven gaps | done | Hint element is rendered only when it has content (`hasHint`); `aria-describedby` only then; the `min-height: 1.2em` rules are gone. |
| C5 menus | partly | macOS: View gets the predefined Enter Full Screen; Window got Bring All to Front; Zoom already existed (the predefined `maximize` item, which macOS names Zoom). Windows/Linux: Alt mnemonics on File/Edit/View/Help via `&` (macOS stays plain). Letters are the first one except FR Help `Ai&de` and ES Help `A&yuda` (clash with Affichage/Archivo); a Rust test checks distinct letters in all four languages. Labels are not new strings, so no table change. Not verified on a real device. |
| P3 dark selected fill | done | Dark `--fill` 0.36 -> 0.44. That made the accent selection bar / focus ring on the fill fall below 3:1, so the derived dark accent `--brand-red-on-dark` was lightened `#ed6974` -> `#f07983` (same hue; owner may want to look at it). `contrast.py`: all pairs pass. |
| P5 dark popover shadow | done | New tokens `--shadow-pop` / `--shadow-pane` (lighter, tighter in dark), used by popover, context menu and inspector sheet. |

## Tests
- `cargo fmt --check`, `cargo clippy --workspace --all-targets -D warnings`, `cargo test --workspace` (with Python publisher): green.
- `check_bundle_config.py`, `design/contrast.py` (all pairs pass): green.
- `npm run check` 0 errors, `npm test` 187 passed, `npm run build`, `PORT=5197 npm run test:e2e`: green (new `e2e/gd2-polish.spec.ts`).
- Screenshots (2, small): `explorer/design/reviews/G-D2-polish/` (dark selected row + popover; DE 920 status line).

## Open points / check on a real device
- Native menus (full screen item, Alt mnemonics on Windows, `&` not shown literally on Linux/macOS) cannot be tested here.
- The unsent-change undo only lives while the Unsent sheet is open (closing flushes the discard); only the conflict undo outlives the view (8 s, status line).
- Owner decision: accept the slightly lighter dark accent (`#f07983`) that makes the stronger selection fill pass 3:1.
