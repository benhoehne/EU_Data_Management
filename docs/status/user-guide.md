# user-guide (part of B8)

Branch `agent/user-guide`. Docs only; no code changed, `progress.md` untouched.

## What was done
- `docs/user-guide.md`: end-user guide in English covering install (Windows SmartScreen, macOS Open Anyway,
  in-app update), first start incl. OneDrive "Always keep on this device", search/filters/columns/inspector,
  export and CSV settings, editing (fields, unsent changes, offline, "(from proposal)", add field/choice),
  conflicts, PI entry (single/bulk), match review (accept/reject/skip/Match with/undo/overlap warning),
  language and settings, troubleshooting, shortcut table. Labels and shortcuts taken from `explorer/ui/src`
  and `menu.rs`.
- `README.md`: docs row links the guide and runbook. `docs/operator-runbook.md`: pointer to the guide.
- Screenshot placeholders as `<!-- screenshot: ... -->`.

## Open points
- `<!-- verify -->` markers: language setting (not in the code on this branch, written from the brief),
  OneDrive menu wording, number input rules, whether "Re-apply on current" queues a new unsent change.
- Labels will change with the i18n work: re-check after it merges.
- Text for Windows/macOS install click-paths is from `docs/windows-deployment.md` (macOS standard-user
  and Windows from-OneDrive runs are still open there).
- No tests run (docs only).

## Decisions for the owner
- None. Confirm the guide is delivered to users from the GitHub Releases page or the shared folder.
