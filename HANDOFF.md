# HANDOFF (rewrite each session)

## Status
All features implemented and verified (15/15 tests). Work is **uncommitted** locally: modified `riffle/app.py`, `riffle/scanner.py`; new `riffle/tag_editor.py`, `tests/`, `docs/`, `GEMINI.md`, `HANDOFF.md`, `scripts/render_screenshots.py` (see git status).

## Done
F2 inline tag editing (batch prompt) · cover artwork panel (set/remove/export, drag-drop) · always-visible 84px thumbnail (click toggles Artwork panel) · artwork quality/missing warnings · live F2 language autocomplete (120+ languages, Enter selects) · saved column widths, window size/maximized, sidebar width · non-collapsible splitters · full release date in Year column · playlist dialog radio separator + remembered options/paths · copy dialog title fix + auto-close · window-height overflow bug fixed.

## Next
1. User hands-on testing of the above.
2. Update README / project description.
3. Commit, tag and publish `v1.0.0` GitHub Release (only after user approves).

## Notes
No known blocking bugs. Ideas: split `app.py` into modules to cut token cost.
