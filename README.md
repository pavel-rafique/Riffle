<p align="center">
  <img src="assets/Riffle_Icon.png" alt="Riffle Logo" width="140" />
</p>

<h1 align="center">Riffle</h1>

<p align="center">
  <b>Fast desktop music tag browser, atomic tag &amp; cover-art editor, standalone playlist &amp; Spotify-to-M3U8 crate workbench</b><br>
  Built with Python, PyQt6, and Mutagen · <b>v1.1.0</b>
</p>

<p align="center">
  <img src="assets/screenshot.png" alt="Riffle v1.1.0 Main Window" width="960" />
</p>

---

## Features

- **Crate-Digging Search & 15+ Filters**
  - Instant search across Title, Artist, Album Artist, Album, Composer, Genre, Language, Comment, Year/Release Date, Format, and Folder Path — with `"exact phrase"` and `-exclude` support (e.g. `jazz -live`).
  - Dedicated dropdowns for **Language**, **Genre**, and **Format** (including `<Untagged>` detection), toggleable **Decade** chips (`≤50s` through `2020s`), and a **Clear** button to reset the scanned list while keeping **The Crate** intact.
  - Collapsible **More Filters** panel for **Audio Spec** (`Lossless Only`, `Hi-Res / DSD Only`, `Lossy Only`, `DSD`, `24-bit+`, `16-bit`, `88.2+ kHz`, `48 kHz`, `44.1 kHz`), **Bitrate** (`Min–Max kbps`), **Track Length**, **Composer**, **Comment**, **Subfolder**, and **Tag Completeness Audit** (`Missing Year`, `Missing Language`, `Missing Genre`, `Missing Cover Art`, etc.).
- **Atomic Inline Tag Editing (`F2`) & Cover Artwork Editor**
  - Press `F2` on any editable cell (`Title`, `Artist`, `Album`, `Year`, `Genre`, `Language`, `Composer`, `Comment`, `Track #`) to edit metadata inline — with batch-apply prompting when multiple tracks are selected and live autocomplete across 120+ languages.
  - **Cover Artwork Panel** with drag-and-drop image replacement, set/remove/export actions, an always-visible 84px header thumbnail (click to toggle the panel), and visual warnings for missing, low-resolution, or non-square cover art.
  - **Atomic safety**: every tag and cover-art write uses a temp copy → Mutagen write → `fsync` → duration verification → `os.replace` so your audio files are never corrupted on error.
- **The Crate (Standalone Playlist Editor & Staging Panel)**
  - Collect songs across multiple searches (`Ctrl+D`, duplicates supported), drag-and-drop or arrow-button reorder with live track numbering, cumulative duration, and total byte size.
  - Unified **Crate Actions** menu (`Load .m3u / .m3u8 File...`, `Import Spotify Playlist Link...`, `Save Playlist...`, `Update Playlist...`, `Copy Crate...`, `Move Crate...`) frees up maximum vertical space for your track list.
  - **Independent Playlist Loading:** Load any `.m3u` / `.m3u8` file directly into The Crate even without scanning a music folder first — reads local audio files directly from disk or preserves `#EXTINF` metadata for external-device paths.
- **Spotify Playlist → Local `.m3u` / `.m3u8` Converter**
  - Paste a public Spotify playlist URL (no API key needed), optionally supply Spotify Web API credentials for >100-track playlists, or load an Exportify `.csv` export.
  - Smart local library matcher (exact + fuzzy matching with lossless/hi-res tie-breaking) shows an interactive **Exact / Fuzzy / Missing** review table with candidate swapping, **Load Matched into Crate**, **Create Playlist (`.m3u8`)...**, and **Export Missing...** (`.txt` / `.csv`).
- **Cross-Device `.m3u` / `.m3u8` Playlist Builder, Sync Updater & Path Editor**
  - Export playlists with custom device path prefixes (e.g. Android `/storage/9C33-6BBD/Music` or Windows/DAP `F:\Music`), `/` or `\` separators, `#EXTINF` headers, CRLF/LF line endings, overwrite confirmation, remembered options, and live preview.
  - **Dual-Mode Update Playlist:** **Sync Full List** (default from The Crate — saves additions, removals, and reordering while preserving original paths 1-to-1 for existing songs across different drives/folders) and **Append New Songs Only** (default from Main Table).
  - Standalone **Edit Paths...** tool to rewrite, strip, or prepend base path prefixes, convert `/` vs `\` separators, and toggle CRLF/LF on any `.m3u`/`.m3u8` file without scanning a library — with live Before → After preview and atomic **Save (Overwrite)** / **Save As...**.
- **Multi-Step Undo / Redo (`Ctrl+Z` / `Ctrl+Shift+Z`)**
  - Up to 50 undoable steps across Crate edits (add, remove, clear, reorder, load), atomic `F2` tag edits, atomic cover artwork edits, and playlist file overwrites/updates — with top-bar Undo/Redo buttons and live tooltips.
- **Built-in Audio Preview Bar & Safe File Operations**
  - Double-click or press `Space` to audition tracks inside Riffle (`PyQt6.QtMultimedia`) with click-to-seek scrubbing, `Auto-Next`, and volume memory.
  - **Copy**, **SHA-256 Verified Move**, and **OS Restorable Trash (`Delete...`)**, plus persistent window/column/sidebar layout and one-click Release Date web lookup (`Ctrl+G`).

---

## More Screenshots

<p align="center">
  <img src="docs/riffle_playlist_dialog.png" alt="Create & Update Playlist Dialog" width="470" />
  <img src="docs/riffle_playlist_path_editor.png" alt="Edit Playlist Paths Dialog" width="470" />
</p>

---

## Supported Audio Formats

`FLAC` · `DSF / DFF (DSD)` · `ALAC (.m4a)` · `WAV` · `AIFF` · `WavPack (.wv)` · `Monkey's Audio (.ape)` · `MP3` · `Opus` · `OGG / OGA` · `AAC (.m4a / .m4b)` · `Musepack (.mpc)` · `WMA`

---

## Installation & Usage

### Requirements
- **Python 3.10+**
- **PyQt6** (`>= 6.4.0`, including `QtMultimedia`)
- **Mutagen** (`>= 1.46.0`)

### 1. Clone the Repository
```bash
git clone https://github.com/pavel-rafique/Riffle.git
cd Riffle
```

### 2. Install Dependencies
Using `pip` (recommended inside a virtual environment on Linux, Windows, or macOS):
```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

*(Alternatively on Linux, you can use system packages — e.g. on Fedora: `sudo dnf install python3-pyqt6 python3-mutagen`)*

### 3. Run Riffle
```bash
python3 -B main.py
```

#### Optional: Add to Linux Desktop Application Menu
```bash
./scripts/install_desktop.sh
```

### Run Automated Tests
```bash
QT_QPA_PLATFORM=offscreen python3 -B tests/test_riffle.py -v
```

---

## Project Structure

```text
Riffle/
├── assets/
│   ├── Riffle_Icon.png      # Application icon
│   └── screenshot.png       # Main UI preview screenshot
├── docs/                    # Additional UI screenshots for README
├── riffle/
│   ├── __init__.py          # Package metadata & version
│   ├── app.py               # Main PyQt6 window, filters, Crate, Artwork & dialogs
│   ├── file_ops.py          # Chunked copy, SHA-256 verified move & system Trash workers
│   ├── player.py            # Built-in QtMultimedia audio preview bar
│   ├── playlist.py          # Cross-device .m3u/.m3u8 builder, sync updater, loader & path rewriter
│   ├── scanner.py           # Multi-format Mutagen metadata & audio spec reader
│   ├── spotify.py           # Zero-dependency Spotify playlist & Exportify CSV matcher
│   ├── tag_editor.py        # Atomic tag & cover-art writer with rollback verification
│   └── undo.py              # Multi-step Undo/Redo command stack
├── scripts/
│   ├── install_desktop.sh   # Portable Linux .desktop launcher installer
│   └── render_screenshots.py
├── tests/
│   └── test_riffle.py       # Automated unit & headless PyQt6 UI test suite
├── main.py                  # Application entrypoint
├── requirements.txt         # Python dependencies
├── LICENSE                  # GNU GPL v3.0
└── README.md
```

---

## Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `F2` | Edit tag cell inline (supports multi-select batch edit & live language autocomplete) |
| `Ctrl+Z` / `Ctrl+Shift+Z` | Multi-step Undo / Redo (Crate, tag edits, artwork edits, playlist overwrites) |
| `Double-Click` / `Space` | Play / Pause track in built-in preview bar |
| `Ctrl+D` | Add selected tracks to **The Crate** |
| `Ctrl+G` | Search Google for `"<Artist> - <Album> full release date"` |
| `Ctrl+Shift+C` | Copy `"Artist - Album"` to clipboard |
| `Ctrl+C` | Copy current table cell text |
| `Del` | Move selected tracks to system Trash (in table) or remove from Crate |
| `Right-Click Header` | Show or hide optional columns (`Composer`, `Sample Rate`, `Comment`, etc.) |

---

## License

Licensed under the [GNU General Public License v3.0](LICENSE).
