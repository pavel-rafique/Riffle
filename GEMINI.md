# Riffle — project rules (read first)

Python 3.14 + PyQt6 + Mutagen desktop app: music tag browser/editor, staging "Crate", previewer, copy/move/trash, cover-art editor, .m3u/.m3u8 playlist builder.

## Layout
- `main.py` entry; `riffle/app.py` (UI, ~4.6k lines: read targeted ranges only), `scanner.py`, `tag_editor.py` (atomic tag/art writes), `file_ops.py`, `playlist.py`, `player.py`
- `tests/test_riffle.py`, `scripts/render_screenshots.py`, `docs/walkthrough.md`

## Hard rules
- Always run python with `-B` (never create `__pycache__`).
- Do NOT `git commit/tag/push` until the user explicitly asks. Remote: `git@github.com:pavel-rafique/Riffle.git` (key `~/.ssh/id_ed25519_github`).
- Never touch/delete `Riffle.desktop` or `agy ses.txt` (local, gitignored).
- Tag/art writes stay atomic: temp copy -> mutagen -> fsync -> verify duration -> `os.replace`. Move = copy + SHA-256 verify + delete.
- In /plan mode, no code edits before user approval.

## Commands
- Run: `python3 -B main.py`
- Test: `QT_QPA_PLATFORM=offscreen python3 -B tests/test_riffle.py -v` (expect 15 OK)
- Screenshots: `QT_QPA_PLATFORM=offscreen python3 -B scripts/render_screenshots.py` (writes to `docs/`)

## Gotchas
- Cover/label widgets use `QSizePolicy.Ignored` + custom paint; `QLabel.setPixmap` inflated minimumSizeHint and made the window taller than the screen.
- Splitters are non-collapsible; sidebar width/heights, column widths, window size/maximized are saved to QSettings (debounced).
- Tests: ffmpeg needs `-nostdin` and `stdin=DEVNULL`.
- Year column shows full `raw_date`.

## Style
Concise replies; clickable file links; update `HANDOFF.md` at session end (rewrite, don't append).
