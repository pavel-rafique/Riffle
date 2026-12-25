<p align="center">
  <img src="assets/Riffle_Icon.png" alt="Riffle Logo" width="130" />
</p>

<h1 align="center">Riffle</h1>

<p align="center">
  <b>Fast desktop music library browser, atomic tag &amp; cover-art editor, Audio Quality Check &amp; Spectrogram Analyzer, Tag → File organizer, Crate workbench, and cross-device playlist builder.</b>
</p>

<p align="center">
  <a href="https://github.com/pavel-rafique/Riffle/releases"><img src="https://img.shields.io/github/v/release/pavel-rafique/Riffle?label=Release&color=2b7de9" alt="Latest Release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPLv3-2ea44f.svg" alt="License: GPL v3" /></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB.svg" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/Platform-Linux%20%7C%20Windows%20%7C%20macOS-6e7681.svg" alt="Platforms" />
</p>

<p align="center">
  <a href="#why-riffle">Why Riffle?</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#features">Features</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#keyboard-shortcuts">Shortcuts</a> ·
  <a href="docs/Riffle_User_Manual.pdf">User Manual (PDF)</a>
</p>

<p align="center">
  <img src="assets/screenshot.png" alt="Riffle v1.9.1 Main Window" width="960" />
</p>

---

## Why Riffle?

**Riffle** is a free, open-source desktop app built with Python, PyQt6, and Mutagen for people who manage large local music libraries (`FLAC`, `DSD`, `ALAC`, `WAV`, `MP3`, `Opus`, and more) and sync playlists to phones, DAPs, or self-hosted servers.

* **Data-safety first:** Every tag and cover-art edit uses atomic writes (`temp copy → write → fsync → duration check → os.replace`). Cross-drive moves are SHA-256 verified, deletions go to **OS System Trash**, and up to **50 steps of Undo/Redo** cover tags, artwork, moves, trash, and playlist updates.
* **Built for crate-digging:** Accent-tolerant instant search, 15+ filters (hi-res, DSD, bit depth, sample rate, missing tags/album artist/art/ReplayGain, suspected multi-artist), 1-keystroke column **Isolate (`Ctrl+I`)**, sticky edited rows, pixel-smooth horizontal scrolling, and a built-in inline audio preview player with a live ReplayGain toggle.
* **Puddletag-compatible `Tag → File` organizer:** Rename and restructure folders from tags using familiar `%tag%` syntax, live Before → After previews with smart 2-level diff highlighting, automatic out-of-sync path reminders & exit guard, companion file moves (`cover.jpg`, `.lrc`, `.cue`), and empty-folder cleanup.
* **Cross-device DAP playlists & Spotify matching:** Stage tracks in **The Crate**, save up to 100 custom device path prefixes (Android SD cards, FiiO/HiBy/Walkman DAPs, Windows drives), **repair broken `.m3u/.m3u8` paths** after re-tagging/moving, rewrite prefixes, or match a public Spotify playlist directly to your local lossless files.
* **All-in-one audiophile quality & library hygiene:** Includes a 5-pillar **Audio Quality Check & Spectrogram Analyzer** (fake lossless/transcode & MP3/AAC/Opus MDCT frame-pattern forensics, fake Hi-Res & fake 24-bit detection, DR/LUFS/True Peak/per-channel clipping, FLAC MD5 integrity, interactive click-to-seek Spectrogram, and sample-aligned **Null Test**), a foobar2000-accurate **ReplayGain Scanner** (`rsgain` / `ffmpeg`), a 4-mode **Duplicate Finder** (metadata + exact SHA-256 with quality ranking), and a safety-first **Junk & Empty Folder Cleaner**.

---

## Quick Start

### Option 1: Pre-Built Downloads (Windows & Linux — Recommended)
Download directly from the **[GitHub Releases](https://github.com/pavel-rafique/Riffle/releases)** page — everything is bundled (no Python, `ffmpeg`, `flac`, or `rsgain` install needed):

* **Windows:** **`Riffle-1.9.1-Setup.exe`** (Windows Installer) or **`Riffle-Windows-Portable.zip`** (portable, extract and run `Riffle.exe`).
* **Linux (`x86_64`):** **`Riffle-1.9.1-x86_64.AppImage`** — mark executable and run:
  ```bash
  chmod +x Riffle-1.9.1-x86_64.AppImage
  ./Riffle-1.9.1-x86_64.AppImage
  ```
  *(Or right-click the file → **Properties** → **Allow executing**, then double-click.)*

### Option 2: Run from Source (Linux, Windows, macOS)

**Requirements:** Python `3.10+`, `PyQt6 >= 6.4.0`, and `mutagen >= 1.46.0`.  
*(Optional: install `ffmpeg` (and `flac` for native MD5 verification) for **Audio Quality Check & Spectrogram Analyzer**, and [`rsgain`](https://github.com/complexlogic/rsgain) or `ffmpeg` for **ReplayGain** scanning.)*

```bash
# 1. Clone the repository
git clone https://github.com/pavel-rafique/Riffle.git
cd Riffle

# 2. Create a virtual environment and install dependencies
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 3. Launch Riffle
python3 -B main.py
```

*(On Fedora Linux, you can also use system packages directly: `sudo dnf install python3-pyqt6 python3-mutagen`)*

**Optional — Add Riffle to your Linux application menu:**
```bash
./scripts/install_desktop.sh
```

---

## Features

### 1. Fast Library Browsing, Search & Built-in Preview
* **Recursive Scan & Drag-and-Drop:** Scan whole music libraries recursively, or drag and drop individual audio files, folders, or `.m3u` / `.m3u8` playlists directly into the main table. **Clear** resets the main table while keeping **The Crate** intact.
* **Power Search & 15+ Filters (`Ctrl+F`):** Accent- and punctuation-tolerant search across all core fields, folder paths, and audio specs (`24bit`, `96khz`, `hires`, `lossless`, `dsd`). Supports `"exact phrases"`, `-exclude`, `OR` / `|`, field prefixes (`artist:`, `album:`, `genre:`, `lang:`, `fmt:`, `path:`), year ranges (`year:1970-1979`, `year:>=2020`), and OS file-date filters (`added:7d`, `added:24h`, `added:today`, `modified:>=2026-12-01`).
* **Smart Audit & Quality Filters:** Dedicated dropdowns for **Language**, **Genre**, and **Format** (including `<Untagged>`), toggleable **Decade** chips (`≤50s`–`2020s`), and a collapsible **More Filters** panel for **Quality** (`Lossless`, `Hi-Res / DSD`, `Lossy`, `32-bit`, `24-bit`, `16-bit`, `DXD` down to `44.1 kHz`), **Bitrate**, **Length**, and **Audit** checks (`Edited This Session` with amber highlights & `Was / Now` tooltips, `Path Out of Sync (Tag → File)`, `Multiple Artists (Suspected)`, `Missing Year/Language/Genre/Album Artist/Cover Art/ReplayGain`, `Missing Any Core Tag`).
* **Column-Aware Isolate (`Ctrl+I` / `Ctrl+Shift+I`):** Press `Ctrl+I` (or right-click any cell) to instantly isolate songs matching that exact column & value (including `Album Artist`, `Artist`, `Album`, `Folder`, or `<Empty>` cells) without touching your active search/filters; press `Ctrl+Shift+I` to return right back, or `Ctrl+Q` to clear all filters.
* **Sticky Edited Rows (`Ctrl+R`):** Editing a track under an active filter keeps it visible in place until you finish editing other columns; press `Ctrl+R` (or click **↻**) to unpin and re-apply filters.
* **Always-Visible Audio Preview Bar:** Compact `QtMultimedia` player right in the top bar with Play/Pause (`Space`), Prev/Next (`Alt+Left` / `Alt+Right`), seek slider (`Ctrl+Left/Right` ±2s, `Ctrl+Shift+Left/Right` ±5s), live **`RG`** toggle (real-time Track/Album ReplayGain with clipping prevention), **Auto-Next**, and remembered volume. Works with whichever list you last touched (Main Table or Crate).

### 2. Atomic Tagging, Online Auto-Tagger, Cover Art & ReplayGain
* **Rules-Driven Online Auto-Tagger (`Ctrl+Shift+L`):** Fetch clean tags and optional cover art for 1 song, multiple songs, an entire album (**Match as Album**), or any single right-clicked field (`Auto-Tag Online ▸`) using free databases (**MusicBrainz** with work-level composer/language enrichment, **iTunes**, **Deezer**, **Cover Art Archive**) plus optional **Gemini (Google Search Grounding)** with automatic quota/grounding fallback, live model fetching, and album batching. Configure **Tagging Rules** once (built-in & custom saved rule presets, Album-first Original vs Remaster Date, `YYYY-MM-DD` vs `YYYY`, Featured Artist Style 1/2, Composer-in-Artist, Single/Multi-Composer OST & Joint Album Artist rules, Track/Disc `N/Total` preservation, and custom Gemini instructions) with instant in-memory Before → After re-preview, single-pass atomic tag+cover writes, and compound `Ctrl+Z` Undo/Redo.
* **Inline & Batch Tag Editing (`F2` / Double-Click / `Ctrl+V`):** Edit `Title`, `Artist`, `Album`, `Year`, `Genre`, `Language` (120+ language autocomplete), `Composer`, `Comment`, `Track #`, and `Disc #` (supports `num/total` like `4/10`) inline—with multi-select batch apply and direct paste.
* **Unified Properties & All Tags (`Alt+Enter` / `Ctrl+E`):** Two-tab inspector showing cover preview/dimensions, file info, technical audio specs (channels, FLAC MD5, ReplayGain), plus a format-aware **All Tags** editor with tag filtering, validated **Add Tag...**, `Alt+Left/Right` track stepping, and read-only protection for binary/artwork frames.
* **Cover Artwork Panel:** Drag-and-drop image replacement, clipboard paste (`Ctrl+V`), set/remove/export actions, a clickable filter-bar thumbnail, and visual warnings for missing, low-res, or non-square art.
* **foobar2000-Accurate ReplayGain Scanner (`Ctrl+Shift+R`):** Uses `rsgain` (`libebur128`, strictly read-only) with automatic `ffmpeg ebur128` fallback. Supports **Albums (by tags)**, **Albums (by folders)**, **Single album**, and **Track gain only** at `-18 LUFS` (configurable), Sample Peak or 4× oversampled **True Peak**, **Skip already tagged**, in-place tag removal, optional sortable table columns, and full Undo/Redo.
* **Audiophile Audio Quality Check & Spectrogram Analyzer (`Ctrl+Shift+H`):** Works on every audio format Riffle supports (lossless PCM, DSD, and lossy) with zero extra Python dependencies (`ffmpeg` + optional `flac -t`). Combines 5 forensic pillars: **Fake Lossless & Upsampling Detection** (spectral brickwall cutoff vs natural vintage analog roll-off, plus **Fake Hi-Res** ultrasonic checks), **Forensic MDCT Frame-Pattern Detection** (detects stealth MP3 576-sample, AAC 1024-sample, and Opus 960-sample transcodes even without a spectral cutoff), **True Bit-Depth Inspection** (catches 16-bit zero-padded fake 24-bit files), **Mastering & Signal Diagnostics** (TT-DR score, Crest Factor, RMS, LUFS/LRA, 4× True Peak, per-channel Peak/RMS/DR/Clipping, Phase/Dual-Mono, abrupt truncation & excessive silence), and **Bit-Perfect Integrity** (FLAC MD5 hex + full-stream decode). Features a live-updating pre-populated results table, an interactive **Spectrogram** (`Both (L+R) | Ch 1 | Ch 2`, 6 palettes, `-120 dBFS → 0 dBFS` colorbar, live kHz crosshair, `Ctrl+Click` click-to-seek, Zoom & Save PNG), instant **Frequency Curve (PSD)**, sample-aligned **Null Test (`A − B`)**, batch `Avg DR · Avg LUFS`, `Isolate Checked`, `Add to Crate`, undoable `Move to Trash`, and HTML/CSV report export.

### 3. Organizing, Duplicate Finding & Safe Cleanup
* **Puddletag-Compatible `Tag → File` Organizer (`Ctrl+T` / `Ctrl+Shift+T`):** Rename files and folder trees from tags using formulas like `%albumartist%/%album%/$num(%track%,2) - %title% - $join(%artist%)` (supports `$if2()`, `$lower()`, `$replace()`, `'...'` literals, and optional `[...]` blocks). Includes separate **Library Folder** and **Naming Pattern** presets, clickable tag chips, live previews with relative/full path toggle, smart 2-level word-aware inline diff highlighting, a wrapped selected-row diff strip, smooth horizontal scrolling, live **`Tag → File (N)`** out-of-sync path badge & exit reminder guard, **Quick Tag → File** with inline diff confirmation (auto-pauses on missing tags or conflicts), companion file moves (`cover.jpg`, `.lrc`, `.cue`, `.log`), and empty-folder trash cleanup.
* **4-Mode Duplicate Finder (`Ctrl+Shift+F`):** Detect duplicates by **Same Artist + Title (±3s)**, **Same Artist + Album + Title**, **Same Title (±3s)**, or 3-stage **Exact Identical Files (SHA-256)**. Features automatic **`★ Best`** quality badges, **Auto-Select Lower Quality**, built-in mini preview player, **Keep Only This Copy**, red `[Moved to Trash]` indicators, and live Undo/Redo inside the dialog.
* **Safety-First Junk & Empty Folder Cleaner (`Ctrl+Shift+K`):** Finds **Empty Folders**, OS junk files (`.DS_Store`, `Thumbs.db`, `ehthumbs.db`, `._*`, `.tmp`, `.part`, `.crdownload` — never touching `.directory`, `desktop.ini`, `.desktop`, cover art, or lyrics), and optional **Orphan / Audio-less Folders**. Everything goes to **OS System Trash** with protected-root/symlink guards and full Undo/Redo.

### 4. The Crate, Cross-Device Playlists & Spotify Matching
* **The Crate Workbench:** Stage tracks across searches via `Ctrl+D` or drag-and-drop (preserving your exact `Ctrl+Click` selection sequence), toggle **Allow Duplicates in Crate**, reorder freely, jump from one or multiple selected Crate songs straight to the main list (`Ctrl+M`), toggle The Crate (`Alt+C`), jump focus to Main List (`Alt+1`) or Crate (`Alt+2`), view live total duration and file size, and open or drop any `.m3u` / `.m3u8` file standalone (including automatic zero-scan local resolution for foreign phone/DAP playlists).
* **Cross-Device `.m3u` / `.m3u8` Builder & Sync Updater:** Export or update playlists with up to 100 saved device path prefixes (e.g. `/storage/9C33-6BBD/Music`, `F:\Music`, or relative paths), `/` vs `\` separators, `#EXTINF` headers, CRLF/LF line endings, and live preview. **Update Playlist** supports both **Sync Full List** (preserves existing paths 1-to-1) and **Append New Songs Only**.
* **Refresh / Repair Playlist Paths:** 4-tier non-blocking repair tool (`Actions ▾ → Refresh / Repair Playlist Paths...`) that relinks broken `.m3u` / `.m3u8` entries after re-tagging, format upgrades, or folder restructures—preserving original path styles, comments, and line endings, with `#EXTINF` refresh, **Refresh #EXTINF Only**, candidate swapper, and full `Ctrl+Z` Undo.
* **Standalone Playlist Path Editor:** Bulk-rewrite old prefixes to new prefixes across existing `.m3u` / `.m3u8` files (including Android SD-card volume-ID prefixes like `EAFB-167A/...`) with separator and line-ending conversion, remembered browse folders, live preview, and atomic save.
* **Spotify Playlist → Local `.m3u8` Converter:** Paste any public Spotify playlist URL (no API key required), optionally add API credentials for 100+ track playlists, or load an Exportify `.csv`. Smart exact + fuzzy local matching (with lossless/hi-res tie-breaking) lets you swap candidates, load matches into **The Crate**, export `.m3u8`, or export missing tracks (`.txt` / `.csv`).

### 5. Extra Quality-of-Life Details
* **50-Step Undo / Redo with History Menu (`Ctrl+Z` / `Ctrl+Y`):** Split `Undo ▾` / `Redo ▾` toolbar buttons let you inspect and step safely through up to 50 actions.
* **Smart Drag & Custom Google Search:** Drag across unselected rows to sweep-select; drag selected rows to drop them into **The Crate**. Press `Ctrl+G` to run customizable `%tag%` Google search templates, and press `F1` anytime for the searchable shortcuts cheatsheet.
* **Remembered Layout:** Drag columns to reorder, right-click any header to show/hide optional columns, and resize panes freely—everything saves automatically.

---

## Screenshots

<p align="center">
  <img src="docs/riffle_playlist_dialog.png" alt="Create & Update Playlist Dialog" width="470" />
  <img src="docs/riffle_playlist_path_editor.png" alt="Edit Playlist Paths Dialog" width="470" />
</p>

---

## Supported Audio Formats

`FLAC` · `DSF / DFF (DSD)` · `ALAC (.m4a)` · `WAV` · `AIFF` · `WavPack (.wv)` · `Monkey's Audio (.ape)` · `MP3` · `Opus` · `OGG / OGA` · `AAC (.m4a / .m4b / .aac)` · `Musepack (.mpc)` · `WMA`

*(Note: raw `.aac` and `.dff` files are scanned and playable, and are treated as read-only for tag/artwork editing.)*

---

## Keyboard Shortcuts

<details>
<summary><b>Click to expand all keyboard shortcuts &amp; mouse gestures</b></summary>

<br>

| Shortcut | Action |
| :--- | :--- |
| `F2` / `Double-Click` | Edit tag cell inline (supports multi-select batch edit & live language autocomplete) |
| `Alt+Enter` | Open **Properties & All Tags** on the **Properties** tab |
| `Ctrl+E` | Open **Properties & All Tags** on the **All Tags** tab (`Alt+Left` / `Alt+Right` for Prev / Next song) |
| `Ctrl+Shift+L` | Open **Online Auto-Tagger** (or **Auto-Tagger Rules & Gemini** when no song is selected) |
| `Ctrl+L` | Open **Online Auto-Tagger** focused on the active column's tag field only |
| `Ctrl+Shift+F` | Open **Find Duplicates** (metadata & SHA-256 duplicate finder) |
| `Ctrl+Shift+H` | Open **Audio Quality Check & Spectrogram Analyzer** (fake lossless, MDCT forensics, bit-depth, DR/LUFS, integrity & Null Test) |
| `Ctrl+Shift+K` | Open **Clean Folders** (safety-first junk & empty folder cleaner) |
| `Ctrl+Shift+R` | Open **ReplayGain Scanner** |
| `Ctrl+T` | Run **Quick Tag → File** using saved pattern |
| `Ctrl+Shift+T` | Open **Tag → File** preview & naming pattern editor |
| `Ctrl+O` | **Open Containing Folder** for the selected song (Main list or Crate) |
| `Ctrl+I` / `Ctrl+Shift+I` | **Isolate** songs matching the active cell's column & value / **Clear Isolation** |
| `Ctrl+Q` | **Clear All Filters** (resets search, filters, decades & isolation) |
| `Ctrl+Shift+Q` | **Clear All Filters** and collapse **More Filters** |
| `Ctrl+R` | **Refresh Filters** (unpin edited rows & re-apply active filters) |
| `Ctrl+Z` / `Ctrl+Y` / `Ctrl+Shift+Z` | Multi-step Undo / Redo (up to 50 steps) |
| `Space` | Play / Pause selected track in the built-in preview bar (Main list, Crate, Auto-Tagger, or Duplicate Finder) |
| `Shift+Space` | Stop preview playback |
| `Alt+Left` / `Alt+Right` | Play Previous / Next track |
| `Ctrl+Left` / `Ctrl+Right` | Seek backward / forward 2 seconds |
| `Ctrl+Shift+Left` / `Ctrl+Shift+Right` | Seek backward / forward 5 seconds |
| `Ctrl+Up` / `Ctrl+Down` | Increase / decrease preview volume (±5%) |
| `Drag unselected row` | Sweep-select multiple tracks in the main table |
| `Ctrl+D` / `Drag selected row → Crate` | Add selected tracks to **The Crate** (in `Ctrl+Click` selection order) |
| `Ctrl+M` | Show selected **Crate** song(s) in the main list (when Crate is focused) |
| `Alt+S` / `Alt+Shift+S` | Scroll to / cycle through selected song(s) in the focused list (Main list or Crate, keeps selection) |
| `Alt+1` / `Alt+2` | Focus Main list (`Alt+1`) or **The Crate** (`Alt+2`, if open) |
| `Alt+C` | Show or hide **The Crate** staging panel |
| `Ctrl+Shift+A` / `Alt+Click Select All` | Deselect all tracks |
| `Ctrl+F` | Focus main Search box (`Esc` clears filter or returns to list) |
| `Ctrl+G` / `Ctrl+Shift+G` | Search Google with active template / customize search templates |
| `Ctrl+Shift+C` | Copy `"Artist - Album"` to clipboard |
| `Ctrl+C` / `Ctrl+V` | Copy cell text / paste text into tag cell or paste cover artwork from clipboard |
| `Ctrl+Del` | Move selected tracks to OS System Trash |
| `Del` | Remove selected tracks from the main list (files untouched) or from **The Crate** |
| `F1` | Open searchable **Keyboard Shortcuts** cheatsheet |
| `Right-Click Header` | Show or hide optional columns (`Composer`, `Sample Rate`, `Bit Depth`, ReplayGain, `Date Added`, `Date Modified`, `Path`, etc.) |

</details>

---

## Documentation & Development

* **User Manual:** [docs/Riffle_User_Manual.pdf](docs/Riffle_User_Manual.pdf)
* **Universal Tagging Guide:** [docs/TAGGING_GUIDE.md](docs/TAGGING_GUIDE.md)
* **Run Automated Tests:**
  ```bash
  QT_QPA_PLATFORM=offscreen python3 -B tests/test_riffle.py -v
  ```

<details>
<summary><b>View Project Structure</b></summary>

```text
Riffle/
├── assets/
│   ├── Riffle_Icon.png      # Application icon
│   └── screenshot.png       # Main UI preview screenshot
├── docs/                    # Additional UI screenshots, PDF User Manual & Tagging Guide
├── riffle/
│   ├── __init__.py          # Package metadata & version
│   ├── app.py               # Main PyQt6 window & entrypoint
│   ├── ui/                  # Modular UI subpackage (common, search, models, widgets/, dialogs/)
│   ├── cleaner.py           # Safety-first junk file, empty & orphan folder scanner
│   ├── duplicates.py        # Metadata & 3-stage SHA-256 duplicate finder with quality ranking
│   ├── file_ops.py          # Chunked copy, SHA-256 verified move, FreeDesktop Trash & restore
│   ├── organizer.py         # Puddletag-compatible Tag -> File pattern engine & move/copy worker
│   ├── player.py            # Built-in QtMultimedia audio preview bar (with live ReplayGain toggle)
│   ├── playlist.py          # Cross-device .m3u/.m3u8 builder, sync updater, loader & path rewriter
│   ├── quality.py           # Audiophile Quality Check, Spectrogram, Forensic MDCT & Null Test engine
│   ├── replaygain.py        # Read-only rsgain (libebur128) & ffmpeg EBU R128 ReplayGain scanner
│   ├── scanner.py           # Multi-format Mutagen metadata & audio spec reader
│   ├── spotify.py           # Zero-dependency Spotify playlist & Exportify CSV matcher
│   ├── tag_editor.py        # Atomic inline, All-Tags & cover-art writer with rollback verification
│   ├── tag_lookup.py        # Rules-driven Online Auto-Tagger (MusicBrainz, iTunes, Deezer & Gemini)
│   └── undo.py              # Multi-step Undo/Redo command stack
├── scripts/
│   ├── build_user_manual.py # Clickable PDF User Manual generator
│   ├── install_desktop.sh   # Portable Linux .desktop launcher installer
│   └── render_screenshots.py
├── tests/
│   └── test_riffle.py       # Automated unit & headless PyQt6 UI test suite
├── main.py                  # Application entrypoint
├── requirements.txt         # Python dependencies
├── LICENSE                  # GNU GPL v3.0
└── README.md
```

</details>

---

## Feedback & Contributing

Found a bug, have a feature idea, or want to share how Riffle works with your DAP? Feel free to open an **[Issue](https://github.com/pavel-rafique/Riffle/issues)** or pull request.

## License

Licensed under the [GNU General Public License v3.0](LICENSE).
