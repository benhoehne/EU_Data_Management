# G-D2-independent - status

Independent design review of `main` (a7e4905). Report only: `explorer/design/reviews/G-D2-independent/report.md`
(screenshots and the capture scripts in the same folder). No app code, CSS or test changed.

**Verdict: G-D2 passes with listed minor items.** No blocker or "should" open. A1-A4, C1-C3, C4, C7, K1, K2, K3, K8, P1 closed.
Still open, all "could" in the original: A5 (roving tabindex/F6), C6 (undo for Discard), K4, K5, K7, P2 (icon gap), P3.
axe (A/AA/best-practice, light/dark, en/de, docked + modal inspector, popover, Matches, Settings, About): no serious or critical;
one minor (N1: `<aside role="dialog">`, one-line fix). Logo first paint: no shift (CLS 0), no colour flash in dark, the flaky test was an
assertion race. Select All routing verified in search, inspector fields, add-field sheet and table. Modal sheet: inert, focus trap,
Escape, focus return, AX tree all fine.

Decisions for the owner: accept A5 and C6 as backlog (or schedule them) so G-D2 can be signed; whether to do N1 and N3 now.
Device-only checks (VoiceOver, NVDA, native menu, WebView2 text size, packaged logo paint) are listed in the report, section 4.
