# Riffle — Pre-`v1.0.0` Improvements Walkthrough

````carousel
![Main window with full release dates in the Year column, always-visible mini cover thumbnail, Cover Artwork, and The Crate](./riffle_artwork_and_f2.png)
<!-- slide -->
![Artwork warning at the bottom of Cover Artwork for non-square / low-resolution / oversized / non-standard covers](./riffle_artwork_bad_warn.png)
<!-- slide -->
![Missing artwork warning rendered directly inside the cover box beneath "No Embedded Artwork..."](./riffle_artwork_missing_warn.png)
<!-- slide -->
![Create Playlist dialog with Path Separator radio buttons and remembered options & paths](./riffle_playlist_dialog.png)
````

## Latest 8 Fixes & Improvements (Local Pre-`v1.0.0` Build)

### 1. Root-Cause Fix for Window Growing Taller Than Screen (Even When Maximized) — [app.py](file:///home/pavel/Music/Riffle/riffle/app.py#L2224-L2341)
- **What caused it**: Previously, `ClickableCoverLabel` inherited `QLabel` and called `QLabel.setPixmap(scaled)`. Whenever `Cover Artwork` was tall (for example, while `The Crate` was hidden) and a song with cover art was selected, Qt updated `QLabel.minimumSizeHint()` to the scaled pixmap's pixel height (`450–650+ px`). Re-opening `The Crate` (plus `More Filters` / `PreviewPlayerBar` / lazy `QStatusBar`) pushed `MainWindow`'s vertical `minimumSizeHint` past the monitor's height — forcing the window manager on X11/Wayland to overflow the bottom of the window off-screen even when maximized.
- **How it's fixed**: Rebuilt `ClickableCoverLabel` as a custom-painted `QFrame` (`QPainter` with `SmoothPixmapTransform`, `QSizePolicy.Ignored`, fixed `minimumSizeHint` of `72×54`) that **never calls `QLabel.setPixmap`**, bounded `CrateTreeWidget` and `QTableView` minimum heights, and pre-initialized a fixed-height `QStatusBar` so it never pops in mid-session. Even with a `3200×4200` cover and every panel/filter open simultaneously, `MainWindow`'s minimum height never ratchets.

### 2. Saved Column Widths & Saved Window Size / Maximized State — [app.py](file:///home/pavel/Music/Riffle/riffle/app.py#L3170-L3475)
- **Live Debounced Persistence**: Dragging any column width/order/visibility in the main table or `The Crate` (where all 7 columns including `Title` are now freely interactive), resizing the window, or maximizing/unmaximizing saves automatically via a `250ms` debounced `QSettings.sync()` timer, as well as on `closeEvent`, `aboutToQuit`, and terminal `Ctrl+C` (`SIGINT`).
- **Maximized & Last Normal Size**: Explicitly tracks both `window_maximized` and `window_normal_width` / `window_normal_height`, calling `showMaximized()` on startup when last maximized while preserving your last non-maximized window dimensions when unmaximized.

### 3. Non-Collapsible Splitters & Remembered Artwork/Crate Sidebar Width — [app.py](file:///home/pavel/Music/Riffle/riffle/app.py#L3045-L3072), [app.py](file:///home/pavel/Music/Riffle/riffle/app.py#L3196-L3256)
- **No Accidental Collapse**: Both the main horizontal splitter (`table` ↔ `right_sidebar`) and the vertical sidebar splitter (`Cover Artwork` ↔ `The Crate`) now set `setChildrenCollapsible(False)` (`setCollapsible(0, False)`, `setCollapsible(1, False)`), so dragging a divider to its minimum stops smoothly and never hides the panel.
- **Restores Last Set Width**: Dragging the sidebar edge saves `sidebar_width` (and the vertical `Artwork`/`Crate` height split). Clicking **`Artwork`** (or the mini thumbnail) or **`Crate`** brings the sidebar back at your exact last-set width.

### 4. Full Release Date in the `Year` Column — [scanner.py](file:///home/pavel/Music/Riffle/riffle/scanner.py#L431-L447), [app.py](file:///home/pavel/Music/Riffle/riffle/app.py#L712-L714)
- Displays the full release date (`YYYY-MM-DD`, e.g. `1973-03-01` or `2006-05-15`) in the `Year` column whenever available, upgrades 4-digit original-year tags when a full-date tag on the file shares the same year, and sorts chronologically by year then full date.

### 5. Live `F2` Language Suggestions (`120+` Languages + `Enter` Selects) — [app.py](file:///home/pavel/Music/Riffle/riffle/app.py#L108-L246), [app.py](file:///home/pavel/Music/Riffle/riffle/app.py#L2044-L2198)
- Includes `120+` world & regional music languages (`English`, `Bangla`, `Hindi`, `Urdu`, `Instrumental`, `Arabic`, `Persian`, `Punjabi`, `Tamil`, `Telugu`, `Spanish`, `French`, `Japanese`, `Korean`, etc.) merged with any custom language tags in your library.
- As you type in `F2`, `_TagAutoCompleteEdit` ranks prefix matches first (so `en` → `English`, `ba` → `Bangla`, `hi` → `Hindi` appear highlighted at row #1), supports `; `-separated multi-language tags, and pressing **`Enter`** selects the highlighted match and saves immediately.

### 6. Embedded Artwork Quality & Missing-Artwork Warnings — [app.py](file:///home/pavel/Music/Riffle/riffle/app.py#L254-L280), [app.py](file:///home/pavel/Music/Riffle/riffle/app.py#L2445-L2492)
- **When artwork exists**: Audits format (`JPEG`/`PNG`), aspect ratio (`1:1` square), resolution (`500–3000 px`), and byte size (`≤2 MB`), displaying an amber warning line at the bottom of `Cover Artwork` whenever an issue is detected.
- **When artwork is missing**: Renders the amber `⚠ Missing cover artwork` warning and recommended spec directly inside the artwork box underneath `"No Embedded Artwork..."`.

---

## Validation Results
- **Automated Test Suite (`15/15 OK` in `1.14s`)**: Verified all 8 new behaviors alongside all prior tag/artwork/copy/move/trash/playlist tests, with zero `__pycache__` files in `/home/pavel/Music/Riffle` and all changes kept local and uncommitted for your testing.
