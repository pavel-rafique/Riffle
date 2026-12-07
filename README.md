<p align="center">
  <img src="assets/Riffle_Icon.png" alt="Riffle Logo" width="140" />
</p>

<h1 align="center">Riffle</h1>

<p align="center">
  <b>Fast desktop music tag browser, crate-digging staging tool, and cross-device <code>.m3u8</code> playlist builder</b><br>
  Built with Python, PyQt6, and Mutagen
</p>

<p align="center">
  <img src="assets/screenshot.png" alt="Riffle Screenshot" width="960" />
</p>

---

## Features

- **Crate-Digging Search & 15+ Filters**
  - Instant search across Title, Artist, Album Artist, Album, Composer, Genre, Language, Comment, Year, Format, and Folder Path — with `"exact phrase"` and `-exclude` support (e.g. `jazz -live`).
  - Dedicated dropdowns for **Language**, **Genre**, and **Format** (including `<Untagged>` detection) plus toggleable **Decade** chips (`≤50s` through `2020s`).
  - Collapsible **More Filters** panel for **Audio Spec** (`Lossless Only`, `Hi-Res / DSD Only`, `Lossy Only`, `DSD`, `24-bit+`, `16-bit`, `88.2+ kHz`, `48 kHz`, `44.1 kHz`), **Bitrate** (`Min–Max kbps`), **Track Length**, **Composer**, **Comment**, **Subfolder**, and **Tag Completeness Audit** (`Missing Year`, `Missing Language`, `Missing Genre`, `Missing Cover Art`, etc.).
- **The Crate (Multi-Column Staging Panel)**
  - Collect songs across multiple searches without losing previous selections (`Ctrl+D`).
  - Drag-and-drop or arrow-button reordering with live track numbering, cumulative duration, and total byte size.
  - **Load existing `.m3u` / `.m3u8` playlists** (even ones written for external devices) back into The Crate to inspect, reorder, update, or copy their audio files.
- **Cross-Device `.m3u` / `.m3u8` Playlist Builder & Updater**
  - Export playlists with custom device path prefixes (e.g. Android `/storage/9C33-6BBD/Music` or Windows/DAP `A:\Music`), `/` or `\` separators, `#EXTINF` headers, CRLF/LF line endings, and live preview.
  - Smart **Update / Append** mode auto-detects an existing playlist's prefix, slash style, and duplicates.
- **Built-in Audio Preview Bar**
  - Double-click or press `Space` to audition tracks directly inside Riffle (`PyQt6.QtMultimedia`) with click-to-seek scrubbing, `Auto-Next`, and volume memory — without hijacking your external music player.
- **Safe File Copy, Verified Move & Restorable Trash**
  - **Copy**: Chunked copy with pre-flight free disk-space checks, subfolder preservation, and optional destination `.m3u8` generation.
  - **Verified Move**: Copies each file, flushes to disk (`os.fsync`), re-reads the destination file to verify **SHA-256** bit-for-bit integrity, and only then deletes the source file.
  - **Move to Trash**: Uses your OS/FreeDesktop Trash (`QFile.moveToTrash`) so deleted files stay restorable, highlighting trashed rows in red until your next scan.
- **One-Click Release Date Web Lookup**
  - Press `Ctrl+G` (or right-click) on any track to search Google for `"<Artist> - <Album> full release date"`, or jump straight to **MusicBrainz** and **Discogs** master release lookups.

## Supported Audio Formats

`FLAC` · `DSF / DFF (DSD)` · `ALAC (.m4a)` · `WAV` · `AIFF` · `WavPack (.wv)` · `Monkey's Audio (.ape)` · `MP3` · `Opus` · `OGG / OGA` · `AAC (.m4a / .m4b)` · `Musepack (.mpc)` · `WMA`

*(Stateless by design: Riffle never modifies audio tags or writes cache/`__pycache__` files into your music folders.)*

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

---

## Project Structure

```text
Riffle/
├── assets/
│   ├── Riffle_Icon.png      # Application icon
│   └── screenshot.png       # UI preview screenshot
├── riffle/
│   ├── __init__.py
│   ├── app.py               # Main PyQt6 window, 4-column filters, Crate & dialogs
│   ├── file_ops.py          # Chunked copy, SHA-256 verified move & system Trash workers
│   ├── player.py            # Built-in QtMultimedia audio preview bar
│   ├── playlist.py          # Cross-device .m3u / .m3u8 generator, analyzer & loader
│   └── scanner.py           # Multi-format Mutagen metadata & audio spec reader
├── scripts/
│   └── install_desktop.sh   # Portable Linux .desktop launcher installer
├── main.py                  # Application entrypoint
├── requirements.txt         # Python dependencies
├── LICENSE                  # GNU GPL v3.0
└── README.md
```

---

## Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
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
