#!/usr/bin/env python3
"""Generate docs/Riffle_User_Manual.pdf from up-to-date Riffle metadata and screenshots.

Uses PyQt6's built-in QPdfWriter + QTextDocument (no external PDF dependencies).
Run with:
    QT_QPA_PLATFORM=offscreen python3 -B scripts/build_user_manual.py
"""

from __future__ import annotations

import html
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QMarginsF, QSizeF, Qt
from PyQt6.QtGui import QColor, QFont, QPageLayout, QPageSize, QPainter, QPdfWriter, QTextDocument
from PyQt6.QtWidgets import QApplication

from riffle import __version__
from riffle.ui.dialogs.misc import ShortcutCheatsheetDialog


def _img_tag(path: Path, width_px: int, caption: str = "") -> str:
    if not path.is_file():
        return ""
    uri = path.resolve().as_uri()
    cap_html = f'<div class="caption">{html.escape(caption)}</div>' if caption else ""
    return (
        f'<div class="img-wrap">'
        f'<img src="{uri}" width="{width_px}" />'
        f"{cap_html}"
        f"</div>"
    )


def _shortcuts_html() -> str:
    grouped: dict[str, list[tuple[str, str]]] = {}
    for cat, key, desc in ShortcutCheatsheetDialog.SHORTCUTS:
        grouped.setdefault(cat, []).append((key, desc))

    blocks: list[str] = []
    for cat, rows in grouped.items():
        tr_list = []
        for idx, (key, desc) in enumerate(rows):
            cls = ' class="alt"' if idx % 2 == 1 else ""
            tr_list.append(
                f"<tr{cls}>"
                f'<td class="key-col"><span class="kbd">{html.escape(key)}</span></td>'
                f"<td>{html.escape(desc)}</td>"
                f"</tr>"
            )
        blocks.append(
            f'<div style="page-break-inside: avoid;">'
            f"<h3>{html.escape(cat)}</h3>"
            f'<table class="data-table" width="100%" cellspacing="0" cellpadding="4">'
            f'<tr><th width="30%" align="left">Shortcut / Gesture</th><th align="left">Action</th></tr>'
            f'{"".join(tr_list)}'
            f"</table>"
            f"</div>"
        )
    return "\n".join(blocks)


def build_manual_html() -> str:
    icon_uri = (ROOT / "assets" / "Riffle_Icon.png").resolve().as_uri()
    main_shot = _img_tag(
        ROOT / "assets" / "screenshot.png",
        470,
        f"Riffle v{__version__} Main Window — Filters, Track List, Inline Preview Player with ReplayGain, Cover Art & The Crate",
    )
    pl_shot = _img_tag(
        ROOT / "docs" / "riffle_playlist_dialog.png",
        420,
        "Create & Update Playlist Dialog — Saved Device Prefixes, Separators & Live Path Preview",
    )
    pe_shot = _img_tag(
        ROOT / "docs" / "riffle_playlist_path_editor.png",
        420,
        "Standalone Playlist Path Editor — Bulk Prefix Rewriting & Line-Ending Conversion",
    )

    toc_items = [
        ("sec1", "1. Welcome to Riffle, Data Safety & Supported Formats"),
        ("sec2", "2. Tour of the Main Window"),
        ("sec3", "3. Loading Your Music (Scan & Drag-and-Drop)"),
        ("sec4", "4. Power Search, Filters, Quality, Audit & Isolate"),
        ("sec5", "5. Inline Audio Preview Player & Media Transport"),
        ("sec6", "6. Smart Selection, Navigation & Drag Gestures"),
        ("sec7", "7. Editing Tags (Inline, Batch, Properties & All Tags)"),
        ("sec8", "8. Online Auto-Tagger, Tagging Rules & Gemini"),
        ("sec9", "9. Cover Artwork Editor"),
        ("sec10", "10. ReplayGain Scanner (foobar2000-Accurate)"),
        ("sec11", "11. Audio Quality Check, Spectrogram & Null Test"),
        ("sec12", "12. Tag → File Organizer, Formulas & Path-Sync Guard"),
        ("sec13", "13. Duplicate Finder & Junk / Empty Folder Cleaner"),
        ("sec14", "14. The Crate, Cross-Device Playlists & Spotify Converter"),
        ("sec15", "15. Web Lookups, Safe File Operations & 50-Step Undo / Redo"),
        ("sec16", "16. Complete Keyboard Shortcuts & Mouse Gestures Reference"),
    ]
    toc_left = "".join(
        f'<li><a class="toc-link" href="#{anchor}">{html.escape(label)}</a></li>'
        for anchor, label in toc_items[:8]
    )
    toc_right = "".join(
        f'<li><a class="toc-link" href="#{anchor}">{html.escape(label)}</a></li>'
        for anchor, label in toc_items[8:]
    )

    def _sec_h2(anchor: str, title: str) -> str:
        return (
            f'<h2><a name="{anchor}"></a>{html.escape(title)}'
            f' &nbsp;<a class="top-link" href="#toc">↑ Contents</a></h2>'
        )

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  body {{
    font-family: "Noto Sans", "DejaVu Sans", sans-serif;
    font-size: 9.5pt;
    line-height: 1.45;
    color: #1f2937;
  }}
  .cover {{
    text-align: center;
    padding-top: 2px;
  }}
  .cover-title {{
    font-size: 22pt;
    font-weight: 700;
    color: #0f172a;
    margin: 4px 0 2px 0;
  }}
  .cover-sub {{
    font-size: 10.5pt;
    color: #334155;
    margin: 0 0 4px 0;
  }}
  .cover-ver {{
    font-size: 9.2pt;
    font-weight: 700;
    color: #2563eb;
    margin: 0 0 8px 0;
  }}
  .toc-box {{
    background-color: #f8fafc;
    border: 1px solid #cbd5e1;
    padding: 8px 12px;
    margin-top: 8px;
    text-align: left;
  }}
  .toc-title {{
    font-size: 10.2pt;
    font-weight: 700;
    color: #0f172a;
    margin-bottom: 4px;
  }}
  .toc-list {{
    margin: 0;
    padding-left: 14px;
    font-size: 8.2pt;
    line-height: 1.38;
    color: #334155;
  }}
  a.toc-link {{
    color: #1e40af;
    text-decoration: none;
  }}
  a.top-link {{
    font-size: 7.6pt;
    font-weight: 400;
    color: #64748b;
    text-decoration: none;
  }}
  h2 {{
    font-size: 13.5pt;
    font-weight: 700;
    color: #1d4ed8;
    border-bottom: 1.5px solid #bfdbfe;
    padding-bottom: 3px;
    margin-top: 18px;
    margin-bottom: 8px;
    page-break-after: avoid;
  }}
  h3 {{
    font-size: 10.5pt;
    font-weight: 700;
    color: #0f172a;
    margin-top: 11px;
    margin-bottom: 4px;
    page-break-after: avoid;
  }}
  p {{
    margin-top: 0;
    margin-bottom: 7px;
  }}
  ul, ol {{
    margin-top: 2px;
    margin-bottom: 8px;
    padding-left: 20px;
  }}
  li {{
    margin-bottom: 3px;
  }}
  .callout {{
    background-color: #eff6ff;
    border-left: 4px solid #2563eb;
    padding: 8px 11px;
    margin: 8px 0 10px 0;
  }}
  .tip {{
    background-color: #f0fdf4;
    border-left: 4px solid #16a34a;
    padding: 8px 11px;
    margin: 8px 0 10px 0;
  }}
  .warn {{
    background-color: #fffbeb;
    border-left: 4px solid #d97706;
    padding: 8px 11px;
    margin: 8px 0 10px 0;
  }}
  .kbd {{
    font-family: "DejaVu Sans Mono", monospace;
    font-size: 8.4pt;
    font-weight: 700;
    background-color: #f1f5f9;
    border: 1px solid #cbd5e1;
    padding: 1px 4px;
    color: #0f172a;
  }}
  .code {{
    font-family: "DejaVu Sans Mono", monospace;
    font-size: 8.6pt;
    background-color: #f1f5f9;
    padding: 1px 4px;
    color: #0f172a;
  }}
  .data-table {{
    border-collapse: collapse;
    margin: 6px 0 10px 0;
    font-size: 8.8pt;
  }}
  .data-table th {{
    background-color: #e2e8f0;
    color: #0f172a;
    font-weight: 700;
    border: 1px solid #cbd5e1;
    padding: 5px 7px;
  }}
  .data-table td {{
    border: 1px solid #cbd5e1;
    padding: 4px 7px;
    vertical-align: top;
  }}
  .data-table tr.alt td {{
    background-color: #f8fafc;
  }}
  .key-col {{
    white-space: nowrap;
  }}
  .img-wrap {{
    text-align: center;
    margin: 6px 0 8px 0;
    page-break-inside: avoid;
  }}
  .caption {{
    font-size: 8.2pt;
    color: #475569;
    font-style: italic;
    margin-top: 4px;
  }}
  .page-break {{
    page-break-before: always;
  }}
</style>
</head>
<body>

<!-- ==================== COVER PAGE ==================== -->
<div class="cover">
  <img src="{icon_uri}" width="62" />
  <div class="cover-title">Riffle User Manual</div>
  <div class="cover-sub">The Complete Plain-Language Guide to Browsing, Tagging, Organizing &amp; Playlisting Your Music</div>
  <div class="cover-ver">Version {html.escape(__version__)} &nbsp;·&nbsp; Desktop Music Library &amp; Tag Workbench</div>
  {main_shot}
  <div class="toc-box">
    <div class="toc-title"><a name="toc"></a>What's Inside This Manual <span style="font-size:8pt; font-weight:400; color:#64748b;">(click any section to jump)</span></div>
    <table width="100%" cellspacing="0" cellpadding="2">
      <tr>
        <td width="50%" valign="top"><ul class="toc-list">{toc_left}</ul></td>
        <td width="50%" valign="top"><ul class="toc-list">{toc_right}</ul></td>
      </tr>
    </table>
  </div>
</div>

<!-- ==================== SECTION 1 ==================== -->
<div class="page-break"></div>
{_sec_h2("sec1", "1. Welcome to Riffle, Data Safety & Supported Formats")}
<p><b>Riffle</b> is a fast, keyboard-friendly desktop app built for exploring large local music collections, fixing tags and cover art safely, auto-tagging online with strict rules, calculating ReplayGain, organizing files into clean artist/album folder trees, cleaning duplicates and junk folders, staging tracks in <b>The Crate</b>, and building playlists for your phone, DAP, or computer.</p>

<div class="callout">
  <b>Safety First — How Riffle Protects Your Music:</b>
  <ul>
    <li><b>Read-only scanning:</b> Opening or scanning folders never modifies a single file.</li>
    <li><b>Atomic tag &amp; artwork writes:</b> Every edit writes to a temporary copy first, flushes it to disk (<span class="code">fsync</span>), verifies the audio stream and duration are intact, and only then swaps it into place. Combined tag + cover writes happen in a single all-or-nothing atomic pass.</li>
    <li><b>SHA-256 verified moves:</b> Cross-drive moves copy the file, verify the SHA-256 checksum byte-for-byte, and only delete the source after a 100% match.</li>
    <li><b>OS System Trash:</b> Deleting songs, duplicates, or junk/empty folders sends them to your operating system's Trash (never permanent unlink).</li>
    <li><b>50-step Undo / Redo:</b> Press <span class="kbd">Ctrl+Z</span> / <span class="kbd">Ctrl+Y</span> across tags, artwork, ReplayGain, Tag → File moves &amp; copies, Trash, Crate edits, and playlist updates.</li>
  </ul>
</div>

<h3>Supported Audio Formats</h3>
<p><b>FLAC</b> · <b>DSF / DFF (DSD)</b> · <b>ALAC (.m4a)</b> · <b>WAV</b> · <b>AIFF / AIF</b> · <b>WavPack (.wv)</b> · <b>Monkey's Audio (.ape)</b> · <b>MP3</b> · <b>Opus</b> · <b>OGG / OGA</b> · <b>AAC (.m4a / .m4b / .aac)</b> · <b>Musepack (.mpc)</b> · <b>WMA</b></p>
<div class="warn">
  <b>Note on raw <span class="code">.aac</span> and <span class="code">.dff</span> files:</b> Riffle scans and plays them normally, but these containers do not support writable tags or embedded cover art. Riffle protects them automatically as read-only — convert raw <span class="code">.aac</span> to <span class="code">.m4a</span> if you need editable tags.
</div>

<!-- ==================== SECTION 2 ==================== -->
{_sec_h2("sec2", "2. Tour of the Main Window")}
<ul>
  <li><b>Top Bar (left to right):</b> Split <b>Undo ▾ / Redo ▾</b> buttons with history menus, <b>Choose Folder...</b>, editable <b>Music Folder</b> path box, <b>Scan</b> (turns into <b>Cancel</b> during scans), <b>Clear</b> (turns into a progress bar during scans), the always-visible <b>Inline Audio Preview Player</b>, <b>Crate (N)</b> toggle, and the <b>ⓘ / ?</b> Shortcuts Cheatsheet button (<span class="kbd">F1</span>).</li>
  <li><b>Filter Bar:</b> Instant <b>Search</b> box (<span class="kbd">Ctrl+F</span>), <b>Language</b>, <b>Genre</b>, and <b>Format</b> dropdowns, <b>Artist</b> / <b>Album</b> / <b>Year</b> quick boxes, clickable <b>Decade</b> chips (<b>≤50s</b> to <b>2020s</b>), <b>Clean Folders</b>, <b>Find Duplicates</b>, <b>More Filters ▸</b> toggle, <b>↻ Refresh Filters</b> (<span class="kbd">Ctrl+R</span>), <b>Clear Filters</b> (<span class="kbd">Ctrl+Q</span>), and a clickable <b>Mini Cover Artwork Thumbnail</b> (click to open or hide the Cover Artwork panel).</li>
  <li><b>Main Track List:</b> Sortable, movable, resizable columns with pixel-smooth scrolling. <b>Right-click any column header</b> to show or hide optional columns (<i>Composer, Album Artist, Disc #, Sample Rate, Bit Depth, Comment, Cover, Track Gain, Track Peak, Album Gain, Album Peak, Date Added, Date Modified, Absolute Path</i>). Drag headers to reorder; all column widths, splitter positions, and window size/maximized state are saved automatically.</li>
  <li><b>Bottom Action Bar:</b> <b>Select All</b> (hold <span class="kbd">Alt</span> to flip it to <b>Deselect All</b>), <b>Crate →</b> (<span class="kbd">Ctrl+D</span>), split <b>Tag → File ▾</b> button (shows a live <span class="code">Tag → File (N)</span> badge when edited songs need renaming/moving), and <b>Actions ▾</b> (Online Auto-Tagger, Properties &amp; All Tags, ReplayGain Scanner, Copy, Move, Playlist &amp; Spotify tools, Clear Edit Markings).</li>
</ul>

<!-- ==================== SECTION 3 ==================== -->
{_sec_h2("sec3", "3. Loading Your Music (Scan & Drag-and-Drop)")}
<ul>
  <li><b>Scan a Folder:</b> Click <b>Choose Folder...</b> (or paste a path into the folder box) and click <b>Scan</b>. Riffle recursively reads all tags, technical audio specs, ReplayGain values, and cover-art presence. Click <b>Cancel</b> anytime to stop early.</li>
  <li><b>Drag-and-Drop Anything:</b> Drag any mix of audio files, folders, or <span class="code">.m3u</span> / <span class="code">.m3u8</span> playlists straight from your file manager into the main table. Riffle adds them immediately and skips duplicates.</li>
  <li><b>Clear List Safely:</b> Clicking <b>Clear</b> empties the main table without touching your files on disk and keeps <b>The Crate</b> intact. Press <span class="kbd">Ctrl+Z</span> if you cleared by accident.</li>
</ul>

<!-- ==================== SECTION 4 ==================== -->
{_sec_h2("sec4", "4. Power Search, Filters, Quality, Audit & Isolate")}

<h3>Smart Search Bar (<span class="kbd">Ctrl+F</span>)</h3>
<p>Matches across Title, Artist, Album Artist, Album, Composer, Genre, Language, Comment, Year/Date, Format, Folder Path, and audio specs — with automatic accent and punctuation tolerance (e.g. searching <span class="code">voila</span> matches <i>Voilà</i>):</p>
<table class="data-table" width="100%" cellspacing="0" cellpadding="4">
  <tr><th width="34%" align="left">Example Query</th><th align="left">What It Matches</th></tr>
  <tr><td><span class="code">pink floyd 1973</span></td><td>Songs matching <b>all</b> words (AND)</td></tr>
  <tr class="alt"><td><span class="code">"dark side"</span></td><td>Exact phrase match</td></tr>
  <tr><td><span class="code">jazz -live -remix</span></td><td>Includes <i>jazz</i>, excludes <i>live</i> and <i>remix</i></td></tr>
  <tr class="alt"><td><span class="code">rock | blues</span> (or <span class="code">rock OR blues</span>)</td><td>Either term matches</td></tr>
  <tr><td><span class="code">artist:anupam lang:bengali</span></td><td>Field prefixes: <span class="code">title:</span> <span class="code">artist:</span> <span class="code">album:</span> <span class="code">genre:</span> <span class="code">lang:</span> <span class="code">composer:</span> <span class="code">fmt:</span> <span class="code">path:</span></td></tr>
  <tr class="alt"><td><span class="code">year:1970-1979</span> · <span class="code">year:&gt;=2020</span></td><td>Year ranges and comparisons (<span class="code">&gt;=</span>, <span class="code">&lt;=</span>, <span class="code">&gt;</span>, <span class="code">&lt;</span>)</td></tr>
  <tr><td><span class="code">added:7d</span> · <span class="code">added:today</span> · <span class="code">modified:&gt;=2026-12-01</span></td><td>OS file-date filters: relative ages (<span class="code">24h</span>, <span class="code">7d</span>, <span class="code">2w</span>, <span class="code">3m</span>, <span class="code">today</span>, <span class="code">yesterday</span>) or ISO dates &amp; ranges (negate with <span class="code">-</span>)</td></tr>
  <tr class="alt"><td><span class="code">24bit 96khz</span> · <span class="code">hires</span> · <span class="code">lossless</span> · <span class="code">dsd</span></td><td>Audio quality and technical spec tokens</td></tr>
</table>

<h3>More Filters, Quality &amp; Library Audit</h3>
<p>Click <b>More Filters ▸</b> to expand extra text boxes (Title, Folder, Composer, Comment), numeric ranges (Bitrate kbps, Length <span class="code">mm:ss</span>), <b>Quality</b> filters (Lossless, Hi-Res / DSD, Lossy, 32/24/16-bit, DXD 352.8 kHz down to 44.1 kHz), and the <b>Audit</b> dropdown:</p>
<ul>
  <li><b>Edited This Session:</b> Shows every song edited in this session. Edited cells glow softly in amber, and hovering shows <span class="code">Was: ... / Now: ...</span>. Clear highlights via <b>Actions ▾ → Clear Edit Markings</b>.</li>
  <li><b>Path Out of Sync (Tag → File):</b> Lists every song whose folder or filename no longer matches your saved Tag → File naming pattern.</li>
  <li><b>Multiple Artists (Suspected):</b> Spots comma/ampersand/"feat." artist strings that may need splitting with <span class="code">; </span>.</li>
  <li><b>Missing Metadata Checks:</b> Missing Year/Date, Language, Genre, Album Artist, Cover Art, ReplayGain, or Missing Any Core Tag.</li>
</ul>

<h3>Column-Aware Isolate, Sticky Rows &amp; Quick Clear</h3>
<ul>
  <li><b>Isolate (<span class="kbd">Ctrl+I</span> / <span class="kbd">Ctrl+Shift+I</span>):</b> Focus any cell (e.g. an Artist, Album Artist, Album, Genre, Folder, or even an <span class="code">&lt;Empty&gt;</span> cell) and press <span class="kbd">Ctrl+I</span> (or right-click → <b>Isolate</b>) to view only matching songs without losing your other filters. Press <span class="kbd">Ctrl+Shift+I</span> to exit isolation.</li>
  <li><b>Sticky Edited Rows (<span class="kbd">Ctrl+R</span>):</b> When you edit a song under an active filter (such as <i>Missing Year</i>), it stays pinned in place so you can finish editing other columns on that row. Press <span class="kbd">Ctrl+R</span> (or click <b>↻</b>) to unpin and re-apply filters.</li>
  <li><b>Clear All Filters (<span class="kbd">Ctrl+Q</span>) &amp; Collapse (<span class="kbd">Ctrl+Shift+Q</span>):</b> <span class="kbd">Ctrl+Q</span> resets every search, filter, decade chip, and isolation. <span class="kbd">Ctrl+Shift+Q</span> clears all filters <b>and</b> collapses the <b>More Filters</b> panel in one keystroke.</li>
</ul>

<!-- ==================== SECTION 5 ==================== -->
{_sec_h2("sec5", "5. Inline Audio Preview Player & Media Transport")}
<p>The top bar includes an always-visible audio preview player powered by QtMultimedia that follows whichever list you last touched — <b>Main Table</b>, <b>The Crate</b>, <b>Online Auto-Tagger</b>, or <b>Duplicate Finder</b>:</p>
<ul>
  <li><span class="kbd">Space</span> — Play / Pause selected song &nbsp;|&nbsp; <span class="kbd">Shift+Space</span> — Stop playback</li>
  <li><span class="kbd">Alt+Left</span> / <span class="kbd">Alt+Right</span> — Previous / Next track</li>
  <li><span class="kbd">Ctrl+Left</span> / <span class="kbd">Ctrl+Right</span> — Seek ±2 seconds &nbsp;|&nbsp; <span class="kbd">Ctrl+Shift+Left</span> / <span class="kbd">Right</span> — Seek ±5 seconds</li>
  <li><span class="kbd">Ctrl+Up</span> / <span class="kbd">Ctrl+Down</span> — Increase / decrease preview volume (±5%, auto-unmutes when raised)</li>
  <li><b>RG button:</b> Live ReplayGain toggle — applies Track or Album ReplayGain with peak clipping prevention in real time so you can audition loudness normalization instantly.</li>
  <li><b>Auto button:</b> Automatically advances to the next track when a song finishes.</li>
</ul>

<!-- ==================== SECTION 6 ==================== -->
{_sec_h2("sec6", "6. Smart Selection, Navigation & Drag Gestures")}
<ul>
  <li><b>Sweep-Select Drag:</b> Click and drag across <i>unselected</i> rows to highlight a contiguous range of songs effortlessly.</li>
  <li><b>Ordered Drag to Crate:</b> Hold <span class="kbd">Ctrl</span> and click songs in any custom sequence, then drag any selected row into <b>The Crate</b> (or press <span class="kbd">Ctrl+D</span>) — Riffle preserves your exact click order!</li>
  <li><b>Scroll to Selection (<span class="kbd">Alt+S</span> / <span class="kbd">Alt+Shift+S</span>):</b> Jumps straight to your selected song(s) in visual order without losing selection — super handy after sorting or scrolling away.</li>
  <li><b>Switch Focus (<span class="kbd">Alt+1</span> / <span class="kbd">Alt+2</span>) &amp; Toggle Crate (<span class="kbd">Alt+C</span>):</b> Jump directly to the Main List (<span class="kbd">Alt+1</span>) or The Crate (<span class="kbd">Alt+2</span>, when open), and show or hide The Crate anytime with <span class="kbd">Alt+C</span>.</li>
  <li><b>Locate from Crate (<span class="kbd">Ctrl+M</span>):</b> With one or more Crate songs selected, press <span class="kbd">Ctrl+M</span> to highlight them in the main table (automatically clearing filters if hidden).</li>
</ul>

<!-- ==================== SECTION 7 ==================== -->
{_sec_h2("sec7", "7. Editing Tags (Inline, Batch, Properties & All Tags)")}
<h3>Inline &amp; Multi-Select Batch Editing</h3>
<ul>
  <li>Press <span class="kbd">F2</span> or double-click any editable tag cell (<i>Title, Artist, Album Artist, Album, Year/Date, Genre, Language, Composer, Comment, Track #, Disc #</i>).</li>
  <li><b>Batch Apply:</b> Select multiple songs first, then edit any cell (or press <span class="kbd">Ctrl+V</span> to paste) — Riffle applies the value atomically across all selected tracks.</li>
  <li><b>Smart Helpers:</b> The <b>Language</b> column has live autocomplete for 120+ languages; <b>Year</b> preserves full <span class="code">YYYY-MM-DD</span> release dates; <b>Track #</b> and <b>Disc #</b> accept <span class="code">num/total</span> (e.g. <span class="code">4/10</span>). Use <span class="code">; </span> (semicolon + space) to store multiple artists, genres, or composers cleanly.</li>
  <li><b>Copy Helpers:</b> <span class="kbd">Ctrl+C</span> copies the focused cell; <span class="kbd">Ctrl+Shift+C</span> copies <span class="code">Artist - Album</span>.</li>
</ul>

<h3>Unified Properties &amp; All Tags (<span class="kbd">Alt+Enter</span> / <span class="kbd">Ctrl+E</span>)</h3>
<ul>
  <li><span class="kbd">Alt+Enter</span> opens on the <b>Properties</b> tab (cover dimensions, file path/size, codec, sample rate, bit depth, bitrate, channels, FLAC MD5, and ReplayGain values).</li>
  <li><span class="kbd">Ctrl+E</span> opens directly on the <b>All Tags</b> tab to inspect, filter, edit, delete, or add any custom/extended raw tag key (e.g. <span class="code">LYRICIST</span>, <span class="code">LABEL</span>, <span class="code">ISRC</span>, <span class="code">MOOD</span>). Binary and embedded artwork frames are automatically protected as read-only.</li>
  <li>Use <span class="kbd">Alt+Left</span> / <span class="kbd">Alt+Right</span> inside the window to step through previous/next songs without closing it.</li>
</ul>

<!-- ==================== SECTION 8 ==================== -->
{_sec_h2("sec8", "8. Online Auto-Tagger, Tagging Rules & Gemini")}
<p>Open the <b>Online Auto-Tagger</b> with <span class="kbd">Ctrl+Shift+L</span> (all fields), <span class="kbd">Ctrl+L</span> (focused on the active main-table column only), or right-click any cell → <b>Auto-Tag Online ▸</b>.</p>

<h3>Sources &amp; Lookup Modes</h3>
<table class="data-table" width="100%" cellspacing="0" cellpadding="4">
  <tr><th width="34%" align="left">Source Option</th><th align="left">How It Works</th></tr>
  <tr><td><b>Free DBs + Gemini Enhance</b></td><td>Queries MusicBrainz (with work-level composer/language enrichment), iTunes, and Deezer first, then calls Gemini to verify/fill gaps when confidence is below your threshold or composer/language is missing.</td></tr>
  <tr class="alt"><td><b>Gemini (Google Search)</b></td><td>Fast Gemini lookup with Google Search Grounding; batches up to 8 songs per API call (or 1 call per album in <i>Match as Album</i> mode) to save free-tier quota.</td></tr>
  <tr><td><b>Deep Search</b></td><td>Runs 1-by-1 across every song: Free DBs Pass 1 + Pass 2 (filename/folder parsing + relaxed MusicBrainz) <b>plus</b> forced 1-by-1 Gemini verification &amp; merge (gets Gemini accuracy + iTunes/Deezer cover art &amp; track totals).</td></tr>
  <tr class="alt"><td><b>Deep Search (Gemini Only)</b></td><td>Dedicated 1-by-1 Gemini Google Search per song without waiting on Free DBs — ideal for regional/OST tracks and maximum Gemini accuracy.</td></tr>
  <tr><td><b>Free DBs / MusicBrainz / iTunes / Deezer</b></td><td>100% free, no API key required.</td></tr>
</table>

<p><b>Mode:</b> Choose <b>Track-by-Track</b> for mixed songs or <b>Match as Album</b> for consistent album-wide metadata (automatically locked to <i>Track-by-Track</i> in Deep Search modes). Use the Row 2 search box to enter a custom query for the active song and click <b>Search</b> or <b>Deep Search</b> without re-running the whole batch.</p>

<h3>Tagging Rules, Presets &amp; Custom Gemini Instructions</h3>
<p>Click <b>Tagging Rules...</b> to configure your library standard once — Riffle normalizes every lookup result to match your rules automatically (and re-normalizes loaded results instantly in memory without re-querying):</p>
<ul>
  <li><b>Rule Presets:</b> Switch between built-in presets (including <b>Universal Standard</b>) or save your own named custom presets.</li>
  <li><b>Date, Artist &amp; OST Rules:</b> Choose <b>Original</b> vs <b>Remaster</b> dates, <span class="code">YYYY-MM-DD</span> vs <span class="code">YYYY</span>, Featured Artist style, Composer-in-Artist handling, Track/Disc <span class="code">N/Total</span> preservation, and smart <b>Single- vs Multi-Composer OST</b> Album Artist logic (keeps <span class="code">Various Artists</span> on multi-composer soundtracks while using the sole composer on single-composer OSTs).</li>
  <li><b>Gemini Settings:</b> Enter your optional Gemini API key, click <b>Fetch Live Models</b>, toggle <b>Google Search Grounding</b>, and write <b>Custom Rule Instructions</b> (applied to all Gemini-powered modes).</li>
</ul>

<h3>Reviewing, Editing &amp; Applying Results</h3>
<ul>
  <li><b>Single-Field Switcher (<span class="kbd">Field:</span> dropdown):</b> Switch between <b>All Fields</b>, any single tag field, or <b>Cover Art</b> right inside the dialog without re-running lookup.</li>
  <li><b>Before → After Preview:</b> Copy any cell (<span class="kbd">Ctrl+C</span>), paste into Proposed (<span class="kbd">Ctrl+V</span>), edit inline (<span class="kbd">F2</span> or double-click), or right-click for <i>Copy Current → Proposed</i>, <i>Paste</i>, and <i>Edit</i>. All columns are resizable with hover tooltips and pixel-smooth scrolling.</li>
  <li><b>Click-to-Zoom Cover Art:</b> Click either the <b>Current</b> or <b>Online</b> cover thumbnail to inspect it full-size in Riffle's Artwork Viewer (clicking an unfetched <i>Online Ready</i> thumbnail downloads and opens it automatically).</li>
  <li><b>Upper-List Checkbox Menu:</b> Right-click the upper song list for <b>Check All</b>, <b>Uncheck All</b>, <b>Check Pending</b>, <b>Check Unapplied</b>, <b>Check Unscanned</b>, and <b>Invert Checks</b>.</li>
  <li><b>Apply Current &amp; Smart Apply Checked:</b>
    <ul>
      <li><b>Apply Current</b> (shown in multi-song mode) saves only the active song immediately, stays on the same row, marks it <span class="code">✓ Applied</span>, and unchecks it — keeping the window open so you can work song by song.</li>
      <li><b>Apply Checked</b> writes all checked songs in one Undo step: it <b>stays open</b> if unchecked/unapplied songs still remain in the list, and <b>closes automatically</b> once all songs are applied (or in 1-song mode).</li>
    </ul>
  </li>
  <li><b>Preview Playback Inside Auto-Tagger:</b> All transport shortcuts (<span class="kbd">Space</span>, <span class="kbd">Shift+Space</span>, <span class="kbd">Ctrl+Left/Right</span>, <span class="kbd">Ctrl+Up/Down</span>, <span class="kbd">Alt+Left/Right</span>) work right on the dialog tables.</li>
</ul>

<!-- ==================== SECTION 9 ==================== -->
{_sec_h2("sec9", "9. Cover Artwork Editor")}
<ul>
  <li>Click the <b>Mini Artwork Thumbnail</b> on the filter bar to toggle the right-hand Cover Artwork panel.</li>
  <li><b>Click the large cover</b> to open the full-size <b>Artwork Viewer</b> showing exact pixel dimensions, format, and file size.</li>
  <li><b>Replace Art Easily:</b> Drag and drop an image file directly onto the panel, press <span class="kbd">Ctrl+V</span> to paste an image from your clipboard, or click <b>Set / Replace...</b>. You can also <b>Export</b> embedded art or <b>Remove</b> it (supports multi-select batch apply + Undo/Redo).</li>
  <li><b>Artwork Warnings:</b> Automatically flags missing cover art, low resolution (&lt;500 px), oversized images, or non-square aspect ratios.</li>
</ul>

<!-- ==================== SECTION 10 ==================== -->
{_sec_h2("sec10", "10. ReplayGain Scanner (Ctrl+Shift+R)")}
<p>Open via <span class="kbd">Ctrl+Shift+R</span> or <b>Actions ▾ → ReplayGain Scanner...</b> to write foobar2000-accurate EBU R128 loudness tags using <span class="code">rsgain</span> (strictly read-only analysis) with automatic <span class="code">ffmpeg ebur128</span> fallback:</p>
<ul>
  <li><b>4 Scan Modes:</b> <i>Albums (by tags)</i>, <i>Albums (by folders)</i>, <i>Single Album</i>, and <i>Track Gain Only</i>.</li>
  <li><b>Configurable Options:</b> Target loudness (default <span class="code">-18 LUFS</span>), Sample Peak or 4× oversampled <b>True Peak</b>, <b>Skip already tagged</b>, and one-click <b>Remove ReplayGain Tags</b>.</li>
  <li>All writes are atomic and fully undoable with <span class="kbd">Ctrl+Z</span>. Show optional <i>Track Gain, Track Peak, Album Gain, Album Peak</i> columns via header right-click.</li>
</ul>

<!-- ==================== SECTION 11 ==================== -->
{_sec_h2("sec11", "11. Audio Quality Check, Spectrogram & Null Test (Ctrl+Shift+H)")}
<p>Open via <span class="kbd">Ctrl+Shift+H</span>, <b>Actions ▾ → Audio Quality Check...</b>, or by right-clicking any track(s) in the main list (<b>Audio Quality Check / Spectrogram...</b>). Works on every audio format Riffle supports (lossless PCM, DSD, and lossy) using <span class="code">ffmpeg</span> and optional <span class="code">flac -t</span> with zero extra Python packages.</p>

<h3>5 Forensic Analysis Pillars</h3>
<ul>
  <li><b>Fake Lossless &amp; Upsampling Detection:</b> Analyzes 5 representative windows at native sample rate (up to 192 kHz) to measure effective frequency cutoff and brickwall shelf steepness — distinguishing genuine lossless/Hi-Res and vintage analog <i>Natural Roll-off</i> from <b>Likely Transcode</b> (lossy-in-lossless) and <b>Fake Hi-Res</b> (44.1/48 kHz upsampled to 88.2/96/192 kHz).</li>
  <li><b>Forensic MDCT Frame-Pattern Detector:</b> Full-track coherent Goertzel DFT detects periodic <b>MP3 (576-sample)</b>, <b>AAC (1024-sample)</b>, and <b>Opus (960-sample @ 48 kHz)</b> block-boundary fingerprints — catching stealth 256–320 kbps transcodes even when there is no visible spectral cutoff.</li>
  <li><b>True / Effective Bit-Depth Check:</b> Inspects raw 32-bit PCM LSBs to catch 16-bit audio zero-padded into 24/32-bit containers (<b>Fake 24-bit</b>).</li>
  <li><b>Mastering &amp; Signal Diagnostics:</b> Single-pass EBU R128 + <span class="code">astats</span> + TT-DR analysis reports Dynamic Range (<b>DR1–DR20</b>), Crest Factor, RMS, Integrated LUFS &amp; LRA, 4× oversampled True Peak (<span class="code">dBTP</span>), Sample Peak, per-channel Peak/RMS/DR/Clipping (<span class="code">Ch 1</span> / <span class="code">Ch 2</span>), DC Offset, L/R Balance, Dual-Mono / Phase Correlation, total samples, abrupt mid-note truncation, and excessive leading/trailing silence (≥10 s).</li>
  <li><b>Bit-Perfect Integrity &amp; Null Test:</b> Verifies FLAC streams and embedded 32-character MD5 checksums (<span class="code">flac -t</span>) and full-stream decode integrity across all formats. Click <b>Compare with Another File (Null Test)...</b> (or right-click → <b>Null Test Against ▸</b>) to sample-align two versions of a song, subtract <span class="code">A − B</span>, and inspect exact difference RMS/Peak/Correlation and the difference spectrogram.</li>
</ul>

<h3>Interactive Spectrogram, Workflow &amp; Actions</h3>
<ul>
  <li><b>Live Pre-Populated Table &amp; Auto-Start:</b> Tracks in the chosen scope load immediately as <span class="code">Ready</span>; toggle the remembered <b>Auto-start</b> checkbox beside <i>Filter results...</i> if you want scans to launch automatically on open. Each row updates live through <span class="code">Spectral...</span> → <span class="code">Bit-Depth...</span> → <span class="code">Mastering...</span> → <span class="code">Forensic...</span> → final verdict.</li>
  <li><b>Interactive Spectrogram &amp; PSD Curve:</b> Switch between <b>Both (L+R)</b>, <b>Ch 1</b>, and <b>Ch 2</b>, choose from 6 palettes (<i>Magma, Intensity (Spek), Plasma, Fiery, Viridis, Cool</i>), toggle Linear/Log kHz, hover for live <span class="code">mm:ss.s | kHz</span> readouts, <b>Click</b> to Zoom full-size, <b>Ctrl+Click</b> (or right-click → <i>Play from Here</i>) to jump playback directly to that timestamp, or click <b>Save PNG</b>.</li>
  <li><b>Full Transport &amp; Batch Actions:</b> Use <span class="kbd">Space</span>, <span class="kbd">Shift+Space</span>, <span class="kbd">Ctrl+Left/Right</span>, <span class="kbd">Ctrl+Up/Down</span>, and <span class="kbd">Alt+Left/Right</span> right inside the dialog. Filter by verdict chips, view batch <i>Avg DR · Avg LUFS</i>, then <b>Isolate Checked</b> in the main table, <b>Add Checked to Crate</b>, <b>Move Checked to Trash</b> (Undoable), or <b>Export Report</b> (HTML / CSV).</li>
</ul>

<!-- ==================== SECTION 12 ==================== -->
{_sec_h2("sec12", "12. Tag → File Organizer, Formulas & Path-Sync Guard")}
<p>Rename files and reorganize folder trees directly from your tags using Puddletag-compatible formulas:</p>
<ul>
  <li><span class="kbd">Ctrl+Shift+T</span> — Open <b>Tag → File (Preview &amp; Pattern Editor)</b>.</li>
  <li><span class="kbd">Ctrl+T</span> — Run <b>Quick Tag → File</b> using your saved pattern (shows an inline diff confirmation and automatically pauses to open the full preview if any tag is missing or a filename conflict is detected).</li>
</ul>

<h3>Supported Formula Syntax</h3>
<p>Example: <span class="code">%albumartist%/%album%/$num(%track%,2) - %title% - $join(%artist%)</span></p>
<ul>
  <li><b>Tag placeholders:</b> <span class="code">%artist%</span>, <span class="code">%albumartist%</span>, <span class="code">%album%</span>, <span class="code">%title%</span>, <span class="code">%track%</span>, <span class="code">%disc%</span>, <span class="code">%year%</span>, <span class="code">%genre%</span>, <span class="code">%composer%</span>, <span class="code">%language%</span>.</li>
  <li><b>Functions &amp; blocks:</b> <span class="code">$num(%track%,2)</span> (zero-pad), <span class="code">$if2(%albumartist%,%artist%)</span> (fallback), <span class="code">$join(%artist%)</span> (clean multi-artist join), <span class="code">$lower(...)</span>, <span class="code">$replace(a,b,c)</span>, <span class="code">'...'</span> literals, and optional <span class="code">[...]</span> blocks that omit themselves when a tag inside is empty.</li>
</ul>

<h3>Preview, Diff Highlighting &amp; Out-of-Sync Guard</h3>
<ul>
  <li><b>Separate Library Folder &amp; Naming Pattern Presets:</b> Save multiple reusable patterns and insert tag chips with one click.</li>
  <li><b>2-Level Inline Diff Preview:</b> Changed words highlight in red/green directly inside the table, plus a wrapped <b>Current / New</b> diff strip below for the selected row and a <b>Show full paths</b> toggle.</li>
  <li><b>Live <span class="code">Tag → File (N)</span> Badge &amp; Exit Reminder:</b> Whenever tag edits put files out of sync with your naming pattern, the bottom button shows a live count badge and reminds you before closing Riffle. Riffle automatically adapts to whichever library folder you currently scanned so stale saved paths never hide mismatched files.</li>
  <li><b>Safe Extras:</b> Optionally move companion files (<span class="code">cover.jpg</span>, <span class="code">.lrc</span>, <span class="code">.cue</span>, <span class="code">.log</span>) with the album, delete empty folders to OS Trash, and undo the entire move or copy with <span class="kbd">Ctrl+Z</span>.</li>
</ul>

<!-- ==================== SECTION 13 ==================== -->
{_sec_h2("sec13", "13. Duplicate Finder & Junk / Empty Folder Cleaner")}

<h3>6-Mode Duplicate Finder (<span class="kbd">Ctrl+Shift+F</span>)</h3>
<ul>
  <li><b>6 Grouped Detection Modes:</b> <b>Recommended:</b> <i>Smart (Tags + FLAC Audio)</i> (fast default — smart subtitle/remaster tag matching + instant FLAC <span class="code">STREAMINFO</span> MD5 even when all tags differ); <b>Tag Matching:</b> <i>Same Artist + Title (±3s)</i>, <i>Same Artist + Album + Title</i>, <i>Same Title (±3s)</i> (keeps Live, Acoustic, Remix, and Ver. recordings separate); <b>Deep Audio &amp; File Matching:</b> <i>Exact Audio Stream (Ignores Tags)</i> (full 32-bit PCM audio hashing across FLAC, WAV, ALAC, MP3, Opus, etc.) and 3-stage <b>Exact Identical Files (SHA-256)</b>.</li>
  <li><b>Smart Quality Ranking &amp; Explanation:</b> Automatically marks the highest-quality copy in each group with a <b>★ Best</b> badge (lossless &gt; hi-res &gt; higher sample rate/bit depth/bitrate &gt; size &gt; cover art), explains <i>why</i> it won right in the group header and hover tooltip, and offers one-click <b>Auto-Select Lower Quality</b> or right-click <b>Keep Only This Copy</b>.</li>
  <li><b>Built-In Preview &amp; Safe Trash:</b> Audition duplicates right inside the dialog (<span class="kbd">Space</span>, <span class="kbd">Shift+Space</span>, <span class="kbd">Ctrl+Left/Right</span>, <span class="kbd">Ctrl+Up/Down</span>), move selected copies to OS System Trash (marked in red <span class="code">[Moved to Trash]</span>), and Undo/Redo live without leaving the dialog.</li>
</ul>

<h3>Safety-First Junk &amp; Empty Folder Cleaner (<span class="kbd">Ctrl+Shift+K</span>)</h3>
<ul>
  <li>Scans your library for <b>Empty Folders</b>, OS junk files (<span class="code">.DS_Store</span>, <span class="code">Thumbs.db</span>, <span class="code">ehthumbs.db</span>, <span class="code">._*</span>, <span class="code">.tmp</span>, <span class="code">.part</span>, <span class="code">.crdownload</span> — never touching <span class="code">.directory</span>, <span class="code">desktop.ini</span>, <span class="code">.desktop</span>, cover art, or lyrics), and optional <b>Orphan / Audio-less Folders</b>.</li>
  <li>Protected-root and symlink guards prevent ever deleting your library root; everything moves to OS System Trash with full Undo/Redo.</li>
</ul>

<!-- ==================== SECTION 14 ==================== -->
{_sec_h2("sec14", "14. The Crate, Cross-Device Playlists & Spotify Converter")}
<h3>The Crate Workbench</h3>
<p>Click <b>Crate (N)</b> to open the right-hand staging panel. Collect tracks across different searches with <span class="kbd">Ctrl+D</span> or drag-and-drop, reorder them freely, toggle <b>Allow Duplicates in Crate</b>, check live total duration and file size, or drop any <span class="code">.m3u</span> / <span class="code">.m3u8</span> playlist straight into The Crate (even without scanning your library first — Riffle automatically resolves local files for foreign phone/DAP playlists).</p>

<h3>Create &amp; Update Playlists</h3>
<p>Build or update <span class="code">.m3u</span> / <span class="code">.m3u8</span> playlists for Android phones, FiiO/HiBy/Walkman DAPs, Windows, or Linux. Save up to <b>100 custom device path prefixes</b> (e.g. <span class="code">/storage/9C33-6BBD/Music</span> or <span class="code">F:\\Music</span>), choose <span class="code">/</span> vs <span class="code">\\</span> separators, <span class="code">#EXTINF</span> headers, and CRLF/LF line endings. <b>Update Playlist</b> supports both <b>Sync Full List</b> (preserves existing paths 1-to-1) and <b>Append New Songs Only</b>.</p>
{pl_shot}

<h3>Refresh / Repair Playlist Paths &amp; Standalone Path Editor</h3>
<ul>
  <li><b>Refresh / Repair Playlist Paths</b> (<b>Actions ▾</b>): 4-tier repair tool that relinks broken playlist entries after re-tagging, format upgrades (e.g. MP3 → FLAC), or folder restructures — preserving original path prefixes, comments, and line endings, with candidate swapping, <b>Refresh #EXTINF Only</b>, and <span class="kbd">Ctrl+Z</span> Undo.</li>
  <li><b>Standalone Playlist Path Editor</b> (<b>Actions ▾</b>): Bulk-rewrite old prefixes to new prefixes across existing playlists (including Android SD-card volume-IDs) with live preview and atomic save.</li>
</ul>
{pe_shot}

<h3>Spotify Playlist → Local <span class="code">.m3u8</span> Converter</h3>
<p>Open from <b>Actions ▾ → Spotify Playlist to M3U8...</b>. Paste any public Spotify playlist URL (no API key needed for up to 100 tracks; optional API credentials for larger playlists) or load an Exportify <span class="code">.csv</span>. Riffle matches tracks against your local library using exact + fuzzy matching with lossless/hi-res tie-breaking, lets you swap candidates, send matches to <b>The Crate</b>, export <span class="code">.m3u8</span>, or export missing tracks (<span class="code">.txt</span> / <span class="code">.csv</span>).</p>

<!-- ==================== SECTION 15 ==================== -->
{_sec_h2("sec15", "15. Web Lookups, Safe File Operations & 50-Step Undo / Redo")}
<ul>
  <li><b>Custom Google Search (<span class="kbd">Ctrl+G</span> / <span class="kbd">Ctrl+Shift+G</span>):</b> Launch your browser with customizable <span class="code">%tag%</span> query templates and saved presets (e.g. searching original release dates, Discogs, or Wikipedia).</li>
  <li><b>Open Containing Folder (<span class="kbd">Ctrl+O</span>):</b> Reveals the selected song directly in your file manager (works from both Main List and Crate).</li>
  <li><b>Copy &amp; Verified Move:</b> Available under <b>Actions ▾</b> (or right-click). Copy streams files in chunks with free-space checks; Move copies, verifies SHA-256 checksums, and only then removes the source.</li>
  <li><b>Remove vs Trash:</b> <span class="kbd">Delete</span> removes songs from the current list (files on disk stay untouched). <span class="kbd">Ctrl+Delete</span> moves the actual files to OS System Trash (undoable via <span class="kbd">Ctrl+Z</span>).</li>
  <li><b>50-Step Undo / Redo History:</b> Click the arrow on the <b>Undo ▾</b> or <b>Redo ▾</b> toolbar buttons to inspect your history stack and step back or forward cleanly.</li>
</ul>

<!-- ==================== SECTION 16 ==================== -->
<div class="page-break"></div>
{_sec_h2("sec16", "16. Complete Keyboard Shortcuts & Mouse Gestures Reference")}
<p>Press <span class="kbd">F1</span> anytime inside Riffle to open the live, searchable version of this cheatsheet.</p>
{_shortcuts_html()}

</body>
</html>
"""


def render_pdf(output_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    writer = QPdfWriter(str(output_path))
    writer.setResolution(150)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(14, 14, 14, 16), QPageLayout.Unit.Millimeter)
    writer.setTitle(f"Riffle v{__version__} User Manual")
    writer.setCreator(f"Riffle {__version__}")

    doc = QTextDocument()
    doc.setDefaultFont(QFont("Noto Sans", 9))
    doc.setHtml(build_manual_html())

    # Convert page paint rect to logical 96-DPI-like coordinates via QPainter scale
    dpi = writer.resolution()
    page_rect = writer.pageLayout().paintRectPixels(dpi)
    scale = dpi / 96.0
    logical_w = page_rect.width() / scale
    logical_h = (page_rect.height() / scale) - 24.0  # reserve footer space

    doc.setPageSize(QSizeF(logical_w, logical_h))
    page_count = doc.pageCount()

    painter = QPainter(writer)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    footer_font = QFont("Noto Sans", 8)
    for page_idx in range(page_count):
        if page_idx > 0:
            writer.newPage()
        painter.save()
        painter.scale(scale, scale)
        painter.translate(0, -page_idx * logical_h)
        doc.drawContents(painter, doc.documentLayout().frameBoundingRect(doc.rootFrame()).intersected(
            __import__("PyQt6.QtCore", fromlist=["QRectF"]).QRectF(0, page_idx * logical_h, logical_w, logical_h)
        ))
        painter.restore()

        # Draw crisp page footer (skip page number on cover page 1)
        if page_idx > 0:
            painter.save()
            painter.scale(scale, scale)
            painter.setFont(footer_font)
            painter.setPen(QColor("#64748b"))
            footer_y = logical_h + 16
            painter.drawText(0, int(footer_y), f"Riffle v{__version__} User Manual")
            page_txt = f"Page {page_idx + 1} of {page_count}"
            fm = painter.fontMetrics()
            painter.drawText(int(logical_w - fm.horizontalAdvance(page_txt)), int(footer_y), page_txt)
            painter.restore()

    painter.end()
    print(f"Generated {output_path} ({page_count} pages, {output_path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    out = ROOT / "docs" / "Riffle_User_Manual.pdf"
    render_pdf(out)
