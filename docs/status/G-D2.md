# G-D2 - design review (status)

Branch `agent/G-D2`. Full report: `explorer/design/reviews/G-D2/report.md`.

**G-D2 is not passed.** Open: A1 (blocker: docked inspector at the default 920 px window hides Export/Send), A2 text-size
layout, A3 inspector sheet not modal, A4 grid focus ring, C1 Cmd/Ctrl+A vs predefined Select All, C2 disabled list-only toolbar
controls on Matches/Conflicts, C3 Settings with six default buttons (K1, K2 craft "should" as well). All sit in files B9-ui is
changing or in the Rust menu, so they are specified, not patched.

Fixed (CSS/tokens/contrast only): dark selection bar, forced-colours selection, text-field borders (`--control-border`),
dark placeholder, blank dash, pressed toggle, 24 px targets, brand-coloured checkboxes, `contrast.py` state pairs.

Tests: contrast.py, `npm run check`, `npm test` (125), `npm run build`, `npm run test:e2e` (44 + 16 opt-in skipped) green; older review screenshots reverted.
Decisions for the owner: A1 breakpoint 1100 px (brief value) instead of 900 px; C7 glass/blur promise in the brief (drop or implement).
