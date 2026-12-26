<p align="center">
  <img src="assets/Riffle_Icon.png" alt="Riffle Logo" width="124" />
</p>

<h1 align="center">Riffle</h1>

<p align="center">
  <b>A desktop music library browser, tag &amp; cover-art editor, fake-lossless checker, folder organizer, and DAP playlist builder.</b>
</p>

<p align="center">
  <a href="https://github.com/pavel-rafique/Riffle/releases"><img src="https://img.shields.io/github/v/release/pavel-rafique/Riffle?label=Release&color=2b7de9" alt="Latest Release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPLv3-2ea44f.svg" alt="License: GPL v3" /></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB.svg" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-6e7681.svg" alt="Platforms" />
</p>

<p align="center">
  <a href="#why-riffle">Why Riffle?</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#features">Features</a> ·
  <a href="#keyboard-shortcuts">Shortcuts</a> ·
  <a href="docs/Riffle_User_Manual.pdf">User Manual (PDF)</a>
</p>

<p align="center">
  <img src="assets/screenshot.png" alt="Riffle Main Window" width="960" />
</p>

---

## Why Riffle?

If you keep a local collection of FLACs, DSDs, CD rips, and MP3s — especially if you carry a dedicated DAP (FiiO, HiBy, Walkman, Shanling) or sync music to a phone SD card — you usually end up juggling five different tools. One app for fixing tags, another for renaming folders, Spek or Lossless Audio Checker to spot fake FLACs, a CLI tool for ReplayGain, and a text editor to fix broken `.m3u8` file paths every time you reorganize an album.

I built **Riffle** so I could do all of that in one clean, fast desktop window without worrying about corrupting my files. 

**Transparency Note:** I want to be honest up front that I built Riffle with coding help from Gemini. I know many people don't like AI-built software, and I understand why. I originally made this just for myself to make organizing my music library easier, and I could not have done it without the help of AI. It isn't thrown-together code. Because I actually use it on my own files to solve real problems, I have thoroughly reviewed, refactored, tested, and secured the code for reliability and maintainability. My only intention in sharing it is so other people can benefit from it too if they need something like this.

**Transparency Note:** I want to be honest up front that I built Riffle with coding help from Gemini. I know many people don't like AI-built software, and I understand why. I originally made this just for myself to make organizing my music library easier, and I could not have done it without the help of AI. It isn't thrown-together code. I have thoroughly reviewed, refactored, tested, and secured the code for reliability and maintainability. My only intention in sharing it is so other people can benefit from it too if they need something like this.


| Everyday job | How Riffle handles it |
| :--- | :--- |
| **Browsing & digging** | Instant accent-tolerant search, 15+ audio/tag audit filters, one-key cell **Isolate (`Ctrl+I`)**, and a built-in preview player with a live ReplayGain toggle. |
| **Fixing tags & cover art** | Inline & batch editing, raw **All Tags** inspector, cover-art warnings, and an **Online Auto-Tagger** (MusicBrainz, iTunes, Deezer + optional Gemini) driven by your own formatting rules. |
| **Spotting fake lossless files** | Built-in **Audio Quality Check & Spectrogram Analyzer** — catches lossy-to-FLAC transcodes (spectral cutoff + MP3/AAC/Opus MDCT frame patterns), zero-padded fake 24-bit files, clipping, DR/LUFS, FLAC MD5 errors, plus a sample-aligned **Null Test**. |
| **Organizing folders** | Puddletag-style **`Tag → File`** formulas (`%albumartist%/%year% - %album%/...`) with word-level Before → After diffs and an automatic reminder when edited tags don't match paths on disk. |
| **DAP & SD-card playlists** | Stage tracks in **The Crate**, export `.m3u` / `.m3u8` with saved device path prefixes (`/storage/XXXX-XXXX/Music`, `F:\Music`, or relative), bulk-rewrite prefixes, auto-repair broken playlists after moving files, or match a Spotify playlist to your local files. |
| **Keeping files safe** | Every tag/artwork write goes to a temp copy first, flushes to disk (`fsync`), verifies the audio duration is intact, and swaps atomically. Cross-drive moves verify SHA-256 checksums, deletes use **OS System Trash**, and **50-step Undo/Redo** covers everything. |

---

## Quick Start

### Option 1: Pre-Built Downloads (Windows & Linux — Recommended)
Grab the latest build from **[GitHub Releases](https://github.com/pavel-rafique/Riffle/releases)**. Everything (`ffmpeg`, `flac`, `rsgain`, Python, and Qt) is already bundled inside — you don't need to install anything else.

* **Windows:** **`Riffle-1.9.1-Setup.exe`** (Installer) or **`Riffle-Windows-Portable.zip`** (unzip anywhere and run `Riffle.exe`).
* **Linux (`x86_64`):** **`Riffle-1.9.1-x86_64.AppImage`** — mark it executable and run:
  ```bash
  chmod +x Riffle-1.9.1-x86_64.AppImage
  ./Riffle-1.9.1-x86_64.AppImage
  ```
  *(Or right-click the file → **Properties** → **Allow executing**, then double-click.)*

### Option 2: Run from Source (Linux, Windows, macOS)

**Requirements:** Python `3.10+`, `PyQt6 >= 6.4.0`, and `mutagen >= 1.46.0`.  
*(Optional CLI tools if running from source: `ffmpeg` and `flac` for Audio Quality Check & Spectrograms, and [`rsgain`](https://github.com/complexlogic/rsgain) or `ffmpeg` for ReplayGain scanning.)*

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

*(On Fedora Linux, system packages work great too: `sudo dnf install python3-pyqt6 python3-mutagen`)*

**Optional — Add Riffle to your Linux app launcher:**
```bash
./scripts/install_desktop.sh
```

---

## Screenshots

### Audio Quality Check & Spectrogram Analyzer (`Ctrl+Shift+H`)
Spot fake lossless transcodes, upsampled Hi-Res tracks, and 16-bit files padded to 24-bit — while separating real lossy brickwall shelves from natural vintage roll-off — alongside DR, LUFS, True Peak, FLAC MD5 checks, an interactive Spectrogram, and a Frequency Curve (PSD) view.

<p align="center">
  <img src="docs/riffle_quality_spectrogram.png" alt="Audio Quality Check — Spectrogram View" width="940" />
</p>
<p align="center">
  <img src="docs/riffle_quality_psd.png" alt="Audio Quality Check — Frequency Curve (PSD) View" width="940" />
</p>

### Tagging, Organizing & Cleaning Up

<table>
  <tr>
    <td width="50%" valign="top">
      <p align="center"><b>Online Auto-Tagger (<code>Ctrl+Shift+L</code>)</b><br><sub>Preview Before → After tag diffs &amp; cover art using your own date, artist, and OST rules before touching a file.</sub></p>
      <img src="docs/riffle_auto_tagger.png" alt="Online Auto-Tagger" />
    </td>
    <td width="50%" valign="top">
      <p align="center"><b>Tag → File Organizer (<code>Ctrl+Shift+T</code>)</b><br><sub>Turn messy download folders into clean album trees with inline red/green path diffs and companion file moves.</sub></p>
      <img src="docs/riffle_tag_to_file.png" alt="Tag to File Organizer" />
    </td>
  </tr>
  <tr>
    <td colspan="2" valign="top">
      <p align="center"><b>Duplicate Finder (<code>Ctrl+Shift+F</code>)</b><br><sub>Group duplicate songs by tags or exact SHA-256 hash, automatically rank the highest-quality copy (<code>★ Best</code>), and send lower-bitrate extras to OS Trash.</sub></p>
      <p align="center"><img src="docs/riffle_duplicates.png" alt="Find Duplicate Songs" width="820" /></p>
    </td>
  </tr>
</table>

### Cross-Device DAP & SD-Card Playlists

<table>
  <tr>
    <td width="50%" valign="top">
      <p align="center"><b>DAP <code>.m3u8</code> Playlist Builder</b><br><sub>Save device path prefixes (like Android/DAP SD cards) with live preview, slash style, and line-ending control.</sub></p>
      <img src="docs/riffle_playlist_dialog.png" alt="Create & Update Playlist Dialog" />
    </td>
    <td width="50%" valign="top">
      <p align="center"><b>Standalone Playlist Path Editor</b><br><sub>Rewrite computer paths to SD-card prefixes (or swap old SD card IDs) across existing playlists in seconds.</sub></p>
      <img src="docs/riffle_playlist_path_editor.png" alt="Edit Playlist Paths Dialog" />
    </td>
  </tr>
</table>

---

## Features

### 1. Browsing, Search & Audit Filters
* **Fast scanning & drag-and-drop:** Point Riffle at your music folder and scan recursively, or drop individual files, folders, or `.m3u` / `.m3u8` playlists straight into the table. Clicking **Clear** empties the view without touching your files or **The Crate**.
* **Smart Search (`Ctrl+F`):** Accent- and punctuation-tolerant search across tags, paths, and audio specs.
  * Combine words, `"exact phrases"`, `-exclusions`, and `OR` / `|`
  * Field prefixes: `artist:`, `album:`, `title:`, `genre:`, `lang:`, `composer:`, `fmt:`, `path:`
  * Release years: `year:1970-1979`, `year:>=2020`
  * OS file dates: `added:7d`, `added:24h`, `added:today`, `modified:>=2026-12-01` (plus optional sortable `Date Added` and `Date Modified` columns)
  * Audio specs: `lossless`, `hires`, `dsd`, `24bit`, `96khz`, `lossy`
* **Library audit filters:** Filter by **Language**, **Genre**, **Format**, or **Decade** chips (`≤50s`–`2020s`), or open **More Filters** to track down songs with missing Year/Language/Genre/Album Artist/Cover Art/ReplayGain, suspected unsplit multi-artist strings, tracks edited this session (with `Was / Now` hover tooltips), or files whose disk path is out of sync with their tags.
* **Cell Isolate (`Ctrl+I`) & Sticky Rows (`Ctrl+R`):** Press `Ctrl+I` on any cell to filter down to songs matching that exact value without disturbing your other filters (`Ctrl+Shift+I` steps back out). When you edit a track under an active filter, it stays pinned on screen so you can finish editing neighboring columns until you press `Ctrl+R`.
* **Inline preview player:** Always available in the top bar with Play/Pause (`Space`), seek shortcuts, **Auto-Next**, and a live **`RG`** button that auditions Track/Album ReplayGain normalization in real time.

### 2. Tagging, Online Auto-Tagger, Cover Art & ReplayGain
* **Inline & batch tag editing (`F2` / Double-Click / `Ctrl+V`):** Edit core tags right in the table — or select 50 tracks first and apply an edit across all of them in one atomic pass. Includes 120+ language autocomplete, full `YYYY-MM-DD` date support, and `num/total` track/disc numbers (`4/10`).
* **Properties & All Tags inspector (`Alt+Enter` / `Ctrl+E`):** View technical specs (codec, bit depth, sample rate, FLAC MD5, ReplayGain) and edit or add any extended raw tag (`LABEL`, `ISRC`, `LYRICIST`, custom Vorbis/MP4/ID3 frames) while binary/artwork frames stay protected.
* **Rules-driven Online Auto-Tagger (`Ctrl+Shift+L`):** Look up single tracks, checked selections, full albums (**Match as Album**), or a single tag column (`Ctrl+L`) from **MusicBrainz**, **iTunes**, **Deezer**, and **Cover Art Archive** — plus optional **Gemini (Google Search grounding)** for obscure or regional releases. Set your **Tagging Rules** once (original release date vs. remaster year, `YYYY-MM-DD` vs. `YYYY`, featured artist placement, single/multi-composer soundtrack rules) and review every change in a Before → After table before writing.
* **Cover artwork panel:** Drag-and-drop images, paste from clipboard (`Ctrl+V`), export embedded art, and catch missing, low-res, or non-square covers at a glance.
* **ReplayGain scanner (`Ctrl+Shift+R`):** Uses `rsgain` (`libebur128`, strictly read-only) with `ffmpeg` fallback to calculate foobar2000-matching Track and Album gain (`-18 LUFS` default, configurable) and Sample or 4× True Peak, then writes tags atomically with full Undo/Redo.

### 3. Audio Quality Check & Spectrogram Analyzer (`Ctrl+Shift+H`)
Built to verify whether lossless downloads and older rips are genuinely what they claim to be — across FLAC, WAV, ALAC, AIFF, WavPack, APE, DSD, and lossy files:
* **Spectral cutoff & fake Hi-Res detection:** Distinguishes hard lossy brickwall cutoffs (16 kHz / 19 kHz / 20.5 kHz) and empty ultrasonic bands from natural analog roll-off on older recordings.
* **Forensic MDCT frame-pattern detector:** Catches stealth MP3 (576-sample), AAC (1024-sample), and Opus (960-sample) transcodes even when high-frequency noise was added or no obvious shelf is visible.
* **True bit-depth inspection:** Flags 16-bit audio zero-padded into 24-bit containers (and truncated 20-bit masters).
* **Mastering & integrity checks:** Measures Dynamic Range (TT-DR), Integrated LUFS, LRA, 4× True Peak, per-channel clipping, phase/dual-mono issues, abrupt truncation, and full-stream decode + native `flac -t` MD5 verification.
* **Interactive Spectrogram, PSD curve & Null Test:** Inspect `Both (L+R)`, `Ch 1`, or `Ch 2` across 6 color palettes, hover for live kHz/time readouts, `Ctrl+Click` to seek playback to that exact moment, save PNGs, export HTML/CSV reports, or run a sample-aligned **Null Test (`A − B`)** between two pressings/encodes.

### 4. Folder Organizing, Duplicate Finding & Cleanup
* **`Tag → File` organizer (`Ctrl+T` / `Ctrl+Shift+T`):** Puddletag-compatible `%tag%` and `$if2()` / `$num()` / `$join()` patterns with saved presets, clickable tag chips, word-level inline diff previews, companion file moves (`cover.jpg`, `.lrc`, `.cue`, `.log`), and empty-folder cleanup. When you edit tags on already-organized files, Riffle shows a subtle `Tag → File (N)` badge so you can rename their paths whenever you're ready.
* **4-mode Duplicate Finder (`Ctrl+Shift+F`):** Match by **Artist + Title (±3s)**, **Artist + Album + Title**, **Title (±3s)**, or **Exact SHA-256**. Automatically highlights the best copy (`★ Best`), lets you audition copies inside the dialog, and moves extras to OS Trash with `Ctrl+Z` undo.
* **Junk & Empty Folder Cleaner (`Ctrl+Shift+K`):** Cleans empty directories, OS junk files (`.DS_Store`, `Thumbs.db`, `._*`, leftover `.tmp`/`.part` files — never touching cover art, `.lrc`, `.cue`, or `.desktop` files), and optional audio-less orphan folders via OS Trash.

### 5. The Crate, DAP Playlists & Spotify Matching
* **The Crate (`Alt+C`):** A persistent staging list on the right where you can collect songs across different searches (`Ctrl+D` or drag-and-drop, preserving your exact `Ctrl+Click` selection order), reorder freely, jump between Main List (`Alt+1`) and Crate (`Alt+2`), locate Crate tracks back in your library (`Ctrl+M`), or open any standalone `.m3u` / `.m3u8` playlist without scanning a library first.
* **Cross-device `.m3u` / `.m3u8` builder & updater:** Save up to 100 device path prefixes (Android SD cards, DAPs, Windows drives, or relative paths), choose `/` or `\`, `#EXTINF` headers, and CRLF/LF endings, and update existing playlists via **Sync Full List** or **Append New Songs Only**.
* **Refresh / Repair broken playlists:** Relinks broken `.m3u` / `.m3u8` entries after you re-tag, rename folders, or replace MP3s with FLACs — keeping your original device prefixes, comments, and line endings intact.
* **Spotify → local `.m3u8` matcher:** Paste a public Spotify playlist link (no API key needed for up to 100 tracks; optional credentials for larger lists) or load an Exportify `.csv` to match tracks against your local library, swap candidates, and export `.m3u8` or a missing-songs list.

---

## Supported Audio Formats

`FLAC` · `DSF / DFF (DSD)` · `ALAC (.m4a)` · `WAV` · `AIFF` · `WavPack (.wv)` · `Monkey's Audio (.ape)` · `MP3` · `Opus` · `OGG / OGA` · `AAC (.m4a / .m4b / .aac)` · `Musepack (.mpc)` · `WMA`

*(Raw `.aac` and `.dff` containers don't support standard writable tag headers, so Riffle scans and plays them normally while protecting them as read-only.)*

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
| `Ctrl+Shift+H` | Open **Audio Quality Check & Spectrogram Analyzer** |
| `Ctrl+Shift+K` | Open **Clean Folders** (junk & empty folder cleaner) |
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

* **User Manual (PDF):** [docs/Riffle_User_Manual.pdf](docs/Riffle_User_Manual.pdf)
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
├── docs/                    # Feature screenshots, PDF User Manual & Tagging Guide
├── riffle/
│   ├── __init__.py          # Package metadata & version
│   ├── app.py               # Main PyQt6 window & entrypoint
│   ├── ui/                  # Modular UI subpackage (common, search, models, widgets/, dialogs/)
│   ├── cleaner.py           # Junk file, empty & orphan folder scanner
│   ├── duplicates.py        # Metadata & 3-stage SHA-256 duplicate finder with quality ranking
│   ├── file_ops.py          # Chunked copy, SHA-256 verified move, OS Trash & restore
│   ├── organizer.py         # Puddletag-compatible Tag -> File pattern engine & move/copy worker
│   ├── player.py            # Built-in QtMultimedia audio preview bar (with live ReplayGain toggle)
│   ├── playlist.py          # Cross-device .m3u/.m3u8 builder, sync updater, loader & path rewriter
│   ├── quality.py           # Audio Quality Check, Spectrogram, Forensic MDCT & Null Test engine
│   ├── replaygain.py        # Read-only rsgain (libebur128) & ffmpeg EBU R128 ReplayGain scanner
│   ├── scanner.py           # Multi-format Mutagen metadata & audio spec reader
│   ├── spotify.py           # Spotify playlist & Exportify CSV matcher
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

Found a bug, hit a weird edge case with a format, or have a workflow idea for your DAP? Open an **[Issue](https://github.com/pavel-rafique/Riffle/issues)** or send a pull request — feedback is very welcome.

## License

Licensed under the [GNU General Public License v3.0](LICENSE).
