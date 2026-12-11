# G-D1 – Design foundation finalized against the CD manual (status report)

Branch `agent/G-D1`, not pushed. `progress.md` / `handover.md` not edited. Owner approval of G-D1 (2026-12-11, conditional on
CD finalization) is recorded in the brief and plan.

## Decisions
- Screen logo = `small` source files (geöffnetes Siegel, CD p. 8). Sources have transparency, so derived PNGs are transparent.
- Dark mode: no negative logo among the local files and recolouring is forbidden -> colour logo unchanged on a light
  (sand) plate. Open: request the negative version from Kommunikation und Marketing.
- Logo only in About/welcome (126 px seal) and sidebar header (63 px seal); not elsewhere (HIG `branding.md`).
- Protection unit c = a/14 (verified against the CD p. 9 table), margin d = 2c; applied in CSS by the shell, images untouched.
- Typography: Trade Gothic not embedded; CD Light not used (HIG `typography.md`: avoid light weights); Bold headlines kept;
  capitals only on brand surfaces. CD pp. 14-18 (print grid, header, shoulder height) not adopted except headline offset in About.
- App icon: seal alone, 824 px centred on transparent 1024 canvas (own judgement, macOS template proportion), no effects.

## Files
- `explorer/design/brand/`: `logo-{color,bw}-{120w,240w}@{1x,2x}.png`, `seal-{color,bw}@{1x,2x}.png` (64/128), `seal-color-1024.png`, `NOTICE.md`.
- `explorer/src-tauri/app-icon.png` and `explorer/src-tauri/icons/*` regenerated (`cargo tauri icon`; android/ios dirs removed, not targets).
- `explorer/design/brief.md` (status, sections 9 and 10), `explorer/ui/src/styles/tokens.css` (4 additive tokens only),
  `docs/entwicklungsplan_v2.md` (§7 B0 item 6, G-D1, open point 3), `docs/local-files.md`.

## Commands
- `python3 -I explorer/design/contrast.py`: all pairs pass (light and dark).
- `python3 explorer/scripts/check_bundle_config.py`: OK.
- `explorer/`: `cargo fmt --check` ok; `cargo clippy --workspace --all-targets -- -D warnings` ok; `cargo test --workspace` all pass.

## Open points / owner
1. Negative logo for dark mode (see above).
2. macOS may show the unmasked round icon smaller than rounded-square neighbours; squircle plate would be an owner decision.
3. At 16/32 px the icon is a red disc with rim (expected for the seal).
4. Integration of the logo into the shell is for B1/B5 after merge; instructions in brief §10.2.
5. Brand PNGs are ~1.4 MB; `seal-color-1024.png` is the largest.
