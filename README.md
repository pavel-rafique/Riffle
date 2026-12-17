<p align="center">
  <img src="assets/Riffle_Icon.png" alt="Riffle Logo" width="140" />
</p>

<h1 align="center">Riffle</h1>

<p align="center">
  <b>Fast desktop music library browser, atomic tag &amp; cover-art editor, Tag → File organizer, drag-and-drop Crate workbench, and cross-device playlist tool</b><br>
  Built with Python, PyQt6, and Mutagen · <b>v1.6.7</b>
</p>

<p align="center">
  <img src="assets/screenshot.png" alt="Riffle v1.6.7 Main Window" width="960" />
</p>

---

## What is Riffle?

**Riffle** is a lightweight, keyboard-friendly desktop app for digging through large local music collections (FLAC, DSD, ALAC, WAV, MP3, Opus, and more), fixing metadata and cover art safely, staging tracks into **The Crate**, and building or syncing `.m3u` / `.m3u8` playlists for phones, DAPs, and computers — without ever modifying your audio files unless you explicitly edit them.

---

## Features

- **Fast Library Scanning & Drag-and-Drop Loading**
  - Scan an entire music folder recursively, or **drag and drop** individual audio files, folders, or `.m3u` / `.m3u8` playlists straight into the main table to build an instant working list.
  - Use **Clear** to reset the main table while keeping **The Crate** intact; during a scan, **Scan** swaps cleanly into **Cancel** and **Clear** swaps into the progress bar so the toolbar never shifts.

- **Crate-Digging Search & 15+ Filters**
  - Instant accent- and punctuation-tolerant search (`Ctrl+F`) across Title, Artist, Album Artist, Album, Composer, Genre, Language, Comment, Year/Release Date, Format, Folder Path, and audio quality specs (`24bit`, `96khz`, `hires`, `lossless`, `dsd`) — with `"exact phrase"`, `-exclude`, `OR` / `|`, field prefixes (`artist:`, `album:`, `genre:`, `lang:`, `fmt:`, `path:`), and year ranges (`year:1970-1979`, `year:>=2020`).
  - Dedicated dropdowns for **Language**, **Genre**, and **Format** (including `<Untagged>` detection) and toggleable **Decade** chips (`≤50s` through `2020s`).
  - Collapsible **More Filters** panel for **Title**, **Folder**, **Composer**, **Length**, **Quality** (`Lossless Only`, `Hi-Res / DSD Only`, `Lossy Only`, `DSD`, `32-bit`, `24-bit+`, `24-bit`, `16-bit`, `352.8+ kHz (DXD)` down to `44.1 kHz`), **Bitrate** (`Min–Max kbps`), **Comment**, and **Audit** (`Edited This Session` with amber cell highlights & `Was / Now` hover tooltips, `Multiple Artists`, `Multiple Artists (Suspected)`, `Missing Year`, `Missing Language`, `Missing Genre`, `Missing Cover Art`, `Missing ReplayGain`, `Has ReplayGain`, etc.).
  - **Sticky Edited Rows & Refresh Filters (`↻` / `Ctrl+R`):** editing a song under an active filter keeps it visible in place so you can finish fixing other columns without it vanishing; click **↻** (or press `Ctrl+R`) to unpin and re-apply filters cleanly.

- **Always-Visible Built-in Audio Preview (with Live ReplayGain Toggle & Transport Shortcuts)**
  - Compact inline audio player right in the top bar (`PyQt6.QtMultimedia`) with **Play/Pause** (`Space`), **Previous/Next** (`Alt+Left` / `Alt+Right`), **Stop**, clickable & draggable seek slider (`Ctrl+Left/Right` ±2s, `Ctrl+Shift+Left/Right` ±5s) with timecode, live **`RG`** toggle (applies Track/Album ReplayGain with peak clipping prevention in real time), **Auto-Next**, and remembered volume.
  - Works seamlessly with whichever list you last interacted with (**Main Table** or **The Crate**), and displays the active track title and audio spec in the bottom-right status bar.

- **foobar2000-Accurate ReplayGain Scanner & Columns (`Ctrl+Shift+R`)**
  - Unified **ReplayGain Scanner** window (`Ctrl+Shift+R`, Right-Click menu, or `Actions ▾`) using `rsgain` (`libebur128`, strictly read-only) with automatic `ffmpeg ebur128` fallback — supporting **Albums (by tags)**, **Albums (by folders)**, **Single album**, and **Track gain only** at `-18 LUFS` (configurable), Sample Peak or 4× oversampled **True Peak**, **Skip already tagged**, live scan results, in-place **Remove Existing Tags**, and atomic Mutagen writes with full **`Ctrl+Z` / `Ctrl+Y` Undo/Redo**.
  - Four optional right-aligned main-table columns (**Track Gain**, **Track Peak**, **Album Gain**, **Album Peak**) with numeric sorting and hover summaries (right-click any header to enable).

- **Atomic Tag Editing (`F2` / Double-Click / `Ctrl+E`) & Cover Artwork Editor**
  - Press `F2`, **double-click**, or paste directly with **`Ctrl+V`** on any editable cell (`Title`, `Artist`, `Album`, `Year`, `Genre`, `Language`, `Composer`, `Comment`, `Track #`, `Disc #`) to edit metadata inline — including full `num/total` track & disc numbers (`4/10`, `1/2`), multi-select batch apply, and live autocomplete across 120+ languages.
  - **Unified Properties & All Tags (`Alt+Enter` / `Ctrl+E`):** 2-tab inspector with **Properties** (`Alt+Enter` — cover art preview/dimensions, File Info, Audio & Technical specs including channels/FLAC MD5, ReplayGain, Core Metadata, `Copy All Info`, `Open Folder`) and **All Tags** (`Ctrl+E` — format-aware tag editor with live tag filter, validated **Add Tag...**, delete/restore, **Prev / Next** song navigation via `Alt+Left` / `Alt+Right`, and strict read-only protection for binary/artwork frames).
  - **Cover Artwork Panel** with drag-and-drop image replacement, clipboard paste (**Paste** / `Ctrl+V` / context menu), set/remove/export actions, a framed album-art thumbnail in the filter bar (click to toggle the panel), and visual warnings for missing, low-resolution, or non-square artwork.
  - **Atomic safety:** every tag and cover-art write uses a temp copy → Mutagen write → `fsync` → duration verification → `os.replace`, so your audio files are never corrupted if something goes wrong.

- **Puddletag-Compatible Tag → File Organizer (`Ctrl+P` / `Ctrl+Shift+T`)**
  - Organize and rename files & folder structures from tags using Puddletag/Mp3tag formulas (e.g. `%albumartist%/%album%/$num(%track%,2) - %title% - $join(%artist%)`, `$if2()`, `$lower()`, `$replace()`, `'...'` literal quoting, optional `[...]` blocks) with separate **Library Folder** + **Naming Pattern** presets, clickable tag chips, and live Before → After preview.
  - **1-click Quick Tag → File** (`Tag → File` button / `Ctrl+Shift+T`, with optional **Always show preview first** toggle) automatically pauses for review if any track has missing tags or filename conflicts.
  - Moves companion album files (`cover.jpg`, `.lrc`, `.cue`, `.log`, etc.) when a folder empties, sends 100% empty folders to **OS System Trash** (respecting protected roots, symlinks & mount points), uses instant same-drive rename or SHA-256 verified cross-drive move, and supports full **`Ctrl+Z` / `Ctrl+Y` Undo/Redo**.

- **Duplicate Finder (`Ctrl+Shift+F`)**
  - Find duplicate tracks across your scanned library using 4 detection modes: **Same Artist + Title (±3s)**, **Same Artist + Album + Title**, **Same Title (±3s)**, and 3-stage **Exact Identical Files (SHA-256)**.
  - Automatic quality ranking (**`★ Best`** badge), **Auto-Select Lower Quality**, slim inline draggable seekbar with icon-only Play/Pause & Stop (`Space`, `Ctrl+Left/Right` ±2s, `Ctrl+Shift+Left/Right` ±5s, auto-pauses on close), Right-Click actions (**Keep Only This Copy**, **Open Containing Folder**), red **`[Moved to Trash]`** marking, optional empty-folder cleanup to System Trash, and live **`Ctrl+Z` / `Ctrl+Y` Undo/Redo** right inside the window.

- **Safety-First Junk & Empty Folder Cleaner (`Ctrl+Shift+K`)**
  - Scan your library for **Empty Folders** (default checked), **OS / Temp Junk Files** (`.DS_Store`, `Thumbs.db`, `ehthumbs.db`, `._*`, `.tmp`, `.part`, `.crdownload` — never touching `.directory`, `desktop.ini`, `.desktop`, `cover.jpg`, or `.lrc`), and **Orphan / Audio-less Folders** (default unchecked for safety).
  - Every cleaned file and folder is moved to **OS System Trash** (never permanently deleted) with protected-root & symlink guards and full **`Ctrl+Z` / `Ctrl+Y` Undo/Redo**.

- **The Crate (Standalone Playlist Editor & Staging Panel)**
  - Collect songs across searches with `Ctrl+D` or by **dragging selected rows directly from the main table into The Crate** (duplicates supported), reorder by drag-and-drop or arrow buttons, and toggle optional columns including `Path` (right-click the Crate header).
  - Live track numbering, total duration, and total file size at the bottom of the Crate, plus a unified **Crate Actions** menu (`Load .m3u / .m3u8 File...`, `Import Spotify Playlist Link...`, `Save Playlist...`, `Update Playlist...`, `Copy Crate...`, `Move Crate...`).
  - **Independent Playlist Loading:** open and edit any `.m3u` / `.m3u8` file directly in The Crate even without scanning a music folder first.

- **Spotify Playlist → Local `.m3u` / `.m3u8` Converter**
  - Paste a public Spotify playlist URL (no API key needed), optionally supply Spotify Web API credentials for >100-track playlists, or load an Exportify `.csv` file.
  - Smart local library matcher (exact + fuzzy matching with lossless/hi-res tie-breaking) gives you an interactive **Exact / Fuzzy / Missing** review table with candidate swapping, **Load Matched into Crate**, **Create Playlist (`.m3u8`)...**, and **Export Missing...** (`.txt` / `.csv`).

- **Cross-Device `.m3u` / `.m3u8` Playlist Builder, Sync Updater & Path Editor**
  - Accessible from the bottom-bar **Actions** dropdown (`View / Edit All Tags...`, `ReplayGain Scanner...`, `Copy Selected...`, `Move Selected...`, `New Playlist...`, `Update Playlist...`, `Edit Playlist Path...`, and `Clear Edit Markings`) or **Crate Actions**.
  - Export playlists with saved custom device path prefixes (up to 100 presets with **Save** / **Remove** plus `"Leave EMPTY for relative path"`, e.g. Android `/storage/9C33-6BBD/Music` or Windows/DAP `F:\Music`), `/` or `\` separators, `#EXTINF` headers, CRLF/LF line endings, overwrite confirmation, remembered options, and live preview.
  - **Dual-Mode Update Playlist:** **Sync Full List** (default from The Crate — saves additions, removals, and reordering while preserving original paths 1-to-1 for existing songs) and **Append New Songs Only** (default from the main table).
  - Standalone **Edit Playlist Path...** tool with saved **Old Prefix** & **New Prefix** dropdowns (sharing the same saved prefix presets), `/` vs `\` separator conversion, and CRLF/LF toggle with live Before → After preview and atomic save.

- **Smart Drag Selection, Customizable Google Search & Shortcuts Cheatsheet (`F1`)**
  - **Smart Drag:** click-and-drag on unselected rows to sweep-select multiple songs; drag any already-selected row to drop all selected songs into **The Crate**. Use **`Alt+Click` on Select All** or **`Ctrl+Shift+A`** to deselect all.
  - **Customizable Google Search (`Ctrl+G` / `Ctrl+Shift+G`):** build custom `%tag%` + free-text search formulas with live preview and 1-click saved presets.
  - **Searchable Shortcuts Cheatsheet (`F1` or `?` button):** instant searchable reference for every keyboard shortcut and mouse gesture.

- **Multi-Step Undo / Redo & History Dropdown (`Ctrl+Z` / `Ctrl+Y` / `Ctrl+Shift+Z`)**
  - Up to 50 undoable steps across main-list drops and clears, Crate edits, inline & All-Tags edits, ReplayGain updates/removals, cover artwork edits, **Tag → File** moves, **System Trash** deletions & empty-folder cleanups (Main Table, Duplicate Finder, Folder Cleaner), and playlist overwrites — with top-left **`Undo ▾` / `Redo ▾`** split buttons showing numbered history menus and safe sequential multi-step Undo/Redo.

- **Safe File Operations & Customizable Layout**
  - **Copy**, **SHA-256 Verified Move**, **Remove from list only (`Del`)**, **OS Restorable Trash (`Ctrl+Del`)** with optional empty-parent-folder cleanup to System Trash & full Undo/Redo, and **Open Containing Folder** (opens your file manager with the song file highlighted).
  - Drag column headers to reorder columns, right-click any header to show/hide optional columns (newly enabled columns appear immediately to the right of the clicked header), and resize panes & columns freely — window size, splitters, and column layouts are saved automatically.
  - Full plain-language PDF guide included at [docs/Riffle_User_Manual.pdf](docs/Riffle_User_Manual.pdf) and universal tagging reference at [docs/TAGGING_GUIDE.md](docs/TAGGING_GUIDE.md).

---

## More Screenshots

<p align="center">
  <img src="docs/riffle_playlist_dialog.png" alt="Create & Update Playlist Dialog" width="470" />
  <img src="docs/riffle_playlist_path_editor.png" alt="Edit Playlist Paths Dialog" width="470" />
</p>

---

## Supported Audio Formats

`FLAC` · `DSF / DFF (DSD)` · `ALAC (.m4a)` · `WAV` · `AIFF` · `WavPack (.wv)` · `Monkey's Audio (.ape)` · `MP3` · `Opus` · `OGG / OGA` · `AAC (.m4a / .m4b / .aac)` · `Musepack (.mpc)` · `WMA`

*(Note: raw `.aac` and `.dff` files are scanned and playable, but are read-only for tag/artwork editing.)*

---

## Installation & Usage

### Requirements
- **Python 3.10+**
- **PyQt6** (`>= 6.4.0`, including `QtMultimedia`)
- **Mutagen** (`>= 1.46.0`)
- **Optional (for ReplayGain scanning):** `rsgain` (recommended, `libebur128`) or `ffmpeg`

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
├── docs/                    # Additional UI screenshots, PDF User Manual & Tagging Guide
├── riffle/
│   ├── __init__.py          # Package metadata & version
│   ├── app.py               # Main PyQt6 window & entrypoint (with compatibility re-exports)
│   ├── ui/                  # Modular UI subpackage (common, search, models, widgets/, dialogs/)
│   ├── cleaner.py           # Safety-first junk file, empty & orphan folder scanner
│   ├── duplicates.py        # Metadata & 3-stage SHA-256 duplicate finder with quality ranking
│   ├── file_ops.py          # Chunked copy, SHA-256 verified move, FreeDesktop Trash & restore
│   ├── organizer.py         # Puddletag-compatible Tag -> File pattern engine & safe move/copy worker
│   ├── player.py            # Built-in QtMultimedia audio preview bar (with live ReplayGain toggle)
│   ├── playlist.py          # Cross-device .m3u/.m3u8 builder, sync updater, loader & path rewriter
│   ├── replaygain.py        # Read-only rsgain (libebur128) & ffmpeg EBU R128 ReplayGain scanner worker
│   ├── scanner.py           # Multi-format Mutagen metadata & audio spec reader
│   ├── spotify.py           # Zero-dependency Spotify playlist & Exportify CSV matcher
│   ├── tag_editor.py        # Atomic inline, All-Tags & cover-art writer with rollback verification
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
| `F2` / `Double-Click` | Edit tag cell inline (supports multi-select batch edit & live language autocomplete) |
| `Alt+Enter` | Open **Properties & All Tags** on the **Properties** tab (full file, audio spec, ReplayGain & cover info) |
| `Ctrl+E` | Open **Properties & All Tags** on the **All Tags** editor tab (`Alt+Left` / `Alt+Right` for Prev / Next song) |
| `Ctrl+Shift+F` | Open **Find Duplicates** (metadata & SHA-256 duplicate finder with quality ranking) |
| `Ctrl+Shift+K` | Open **Clean Folders** (safety-first junk file, empty & orphan folder cleaner) |
| `Ctrl+Shift+R` | Open **ReplayGain Scanner** (scan, review, update, or remove Gain/Peak tags) |
| `Ctrl+P` | Open **Tag → File** preview & naming pattern editor |
| `Ctrl+R` | **Refresh Filters** (unpin edited rows & re-apply active filters) |
| `Ctrl+Shift+T` | Run **Quick Tag → File** using saved pattern (pauses on warnings or if *Always show preview first* is enabled) |
| `Ctrl+Z` / `Ctrl+Y` / `Ctrl+Shift+Z` | Multi-step Undo / Redo (main list, Crate, tags, ReplayGain, artwork, Tag → File, System Trash & Folder Cleaner, playlist overwrites) |
| `Space` | Play / Pause selected track in the built-in preview bar |
| `Alt+Left` / `Alt+Right` | Play Previous / Next track in the built-in preview bar |
| `Ctrl+Left` / `Ctrl+Right` | Seek backward / forward 2 seconds |
| `Ctrl+Shift+Left` / `Ctrl+Shift+Right` | Seek backward / forward 5 seconds |
| `Drag unselected row` | Sweep-select multiple tracks in the main table |
| `Ctrl+D` / `Drag selected row → Crate` | Add selected tracks to **The Crate** |
| `Ctrl+Shift+A` / `Alt+Click Select All` | Deselect all tracks (button label swaps to *Deselect All* while `Alt` is held) |
| `Ctrl+F` | Focus the main Search box (`Esc` clears filter or returns to song list) |
| `Ctrl+G` | Search Google using your active custom search template |
| `Ctrl+Shift+G` | Customize Google Search template & saved presets |
| `Ctrl+Shift+C` | Copy `"Artist - Album"` to clipboard |
| `Ctrl+C` | Copy current table cell text |
| `Ctrl+V` | Paste text directly into focused tag cell, or paste cover artwork from clipboard |
| `Ctrl+Del` | Move selected tracks in the main table to system Trash |
| `Del` | Remove selected tracks from the main list (files untouched) or from **The Crate** |
| `F1` | Open the searchable **Keyboard Shortcuts** cheatsheet |
| `Right-Click Header` | Show or hide optional columns (`Composer`, `Sample Rate`, `Comment`, `Absolute Path`, Crate `Path`, etc.) |

---

## License

Licensed under the [GNU General Public License v3.0](LICENSE).
