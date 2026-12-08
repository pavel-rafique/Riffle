# HANDOFF (rewrite each session)

## Status
**v1.0.0** released (17/17 tests passing). All features, README, screenshots, and standalone Playlist Path Editor are complete, committed, and tagged `v1.0.0`.

## Done
- Standalone **Edit Playlist Paths...** dialog (`PlaylistPathEditorDialog`) & atomic path rewriter in `riffle/playlist.py` (prefix replace, strip-to-relative, prepend, root `/` & `//` normalization, `/` vs `\` conversion, case-insensitive toggle, CRLF/LF, live Before → After preview, Save / Save As).
- F2 inline tag editing (batch prompt, live 120+ language autocomplete) · Cover Artwork panel (set/remove/export, drag-drop, quality/missing warnings) · always-visible 84px thumbnail · saved layout/columns · full release date in Year column · playlist dialog & copy dialog improvements.
- Updated `README.md`, `riffle/__init__.py` (`__version__ = "1.0.0"`), and regenerated `assets/screenshot.png` + `docs/` screenshots.
- Automated tests: `tests/test_riffle.py` (17/17 OK).

## Next
- Future maintenance / v1.1 ideas: split `riffle/app.py` into smaller UI modules (`dialogs.py`, `artwork.py`, `crate.py`) to keep files modular and low-cost to work on.

## Notes
- No known blocking bugs.
