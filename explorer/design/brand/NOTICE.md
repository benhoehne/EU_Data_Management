# Brand assets – notice

The files in this folder (`logo-*.png`, `seal-*.png`) show the logo and seal of the **Universität Heidelberg**.

- © Universität Heidelberg. Use only for university purposes.
- **Not covered by the repository licence.** No right to use, copy or modify them is granted by the licence of this
  repository.
- They may not be altered: no recolouring, distortion, cropping of the seal artwork or change to the wordmark. Only
  proportional scaling was applied to the originals, with two exceptions that are owner-approved (2026-12-11):
  the **negative logo** (below) and the app icon, which places the unaltered seal on a sand plate.
- Source: Corporate Design manual and the logo download of Kommunikation und Marketing, Universität Heidelberg
  (geöffnetes Siegel, screen version, colour and black/white). The original print-size files and the manual are
  not in Git (`docs/local-files.md`).
- Derived files: `logo-{color,bw}-{120w,240w}@{1x,2x}.png` (logo with seal, separator, wordmark),
  `seal-{color,bw}@{1x,2x}.png` (64/128 px), `seal-color-1024.png` (icon master). The app icon in
  `explorer/src-tauri/icons/` is generated from it.
- **Negative logo** `logo-negative-{120w,240w}@{1x,2x}.png`: the university did not supply the negative version
  for dark grounds shown in the manual (p. 6), so it was derived from the colour "small" source exactly as shown
  there: the seal stays unchanged, separator line and wordmark "UNIVERSITÄT HEIDELBERG / ZUKUNFT SEIT 1386"
  are white (RGB set to white, alpha channel kept for clean edges). Geometry and proportions are unchanged.
  Derived negative version made per manual p. 6, owner-approved 2026-12-11; replace it with the official file if one
  is obtained.
- App icon: `make_icon_master.py` builds the 1024 px masters (seal on a sand `#F4F1EA` squircle plate).
- Usage rules for the app: `explorer/design/brief.md`, section 10.
