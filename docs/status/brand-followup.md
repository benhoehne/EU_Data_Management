# brand-followup (design agent)

Branch `agent/brand-followup`. Implements the owner decisions of 2026-12-11 (squircle icon plate, derived negative logo).

## Done
- **Negative logo** `explorer/design/brand/logo-negative-{120w,240w}@{1x,2x}.png`, derived from the colour "small" source:
  RGB of everything right of the seal (separator + wordmark, x >= 1000 of 1890 px; opaque pixels were #1A171B) set to
  white, alpha untouched, so anti-aliasing is kept; seal pixels identical to the colour logo. Resampling reproduces the
  existing colour files bit-exactly (240w direct from source, 120w via the 480 px file), same sizes, transparent.
  Preview next to manual p. 6: `/private/tmp/claude-501/s/030026757631/scratchpad/out/negative_vs_manual.png`
  (left manual, right ours on the manual's ground #1A171B). Very close; the only visible difference is that the
  manual's separator line is a little thinner/greyer than our 4 px white one (we keep the original geometry).
- **App icon**: seal on a sand `#F4F1EA` squircle plate (superellipse n=5). macOS set: plate 824/1024, seal 76 %, soft
  shadow; Windows set (`icon.ico`, `Square*Logo`, `StoreLogo`): plate 960/1024, seal 80 %, no shadow (larger seal at
  16/24/32 px). Generated with `cargo tauri icon` v2 (no `android/`/`ios/` copied). Generator:
  `explorer/design/brand/make_icon_master.py`. Reasoning in brief 10.4 (HIG `app-icons.md › Icon shape`, `› Design`;
  proportions and shadow are own judgement).
  Preview (large = macOS at 512 px, then 256/32/16; second block = the Windows `.ico` at 256/48/32/24/16; light and
  dark rows): `/private/tmp/claude-501/s/030026757631/scratchpad/out/icon_preview.png`
  Variants comparison: `/private/tmp/claude-501/s/030026757631/scratchpad/out/icon_try.png`
- Brief: 9.5, 10.2 (dark mode = negative logo on the app dark background, no plate, `<picture>`/`prefers-color-scheme`),
  10.4 rewritten. NOTICE.md updated (derived negative version per manual p. 6, owner-approved 2026-12-11).
- `tokens.css` unchanged: the app's dark `--bg` #1c1c1e is practically the manual's ground (#1A171B); no token needed.

## Tests
`python3 -I explorer/design/contrast.py` all pairs pass; `check_bundle_config.py` OK; `cargo fmt --check`, `cargo clippy
--workspace --all-targets -- -D warnings`, `cargo test --workspace` green. `git status --ignored`: new PNGs/script are
tracked-able (not ignored).

## Open points
- Sand vs white is low contrast on a white Windows taskbar at 16-24 px (plate edge faint); the seal stays legible.
- `docs/entwicklungsplan_v2.md` row 787 still says the negative logo is open (plan not edited by me); `docs/handover.md`
  lines on "sand plate"/"round seal" are outdated (not edited per instructions).
- B5 must use `<picture>` with the negative logo in dark mode and drop the plate.
- Official negative file from Kommunikation und Marketing would replace ours.
