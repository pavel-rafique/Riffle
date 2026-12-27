"""File transfer (copy/move), keyboard shortcuts cheatsheet, and undo metadata worker."""

from __future__ import annotations

import re

from PyQt6.QtCore import (
    QEvent,
    QObject,
    QSettings,
    QThread,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QCloseEvent,
    QFont,
    QFontDatabase,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStyle,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)
from pathlib import Path
from riffle.file_ops import (
    TransferWorker,
    check_disk_space,
)
from riffle.player import ElidedLabel
from riffle.scanner import Track
from riffle.tag_editor import (
    ArtworkPayload,
    _apply_artwork_to_audio,
    _apply_tag_changes_to_audio,
    _atomic_mutate_track,
    atomic_apply_raw_tag_changes,
    atomic_set_track_artwork,
    atomic_update_track_tags,
)
from riffle.ui.common import (
    cleanup_qthread,
    format_size,
    format_total_duration,
    ui_icon,
)
from typing import (
    Callable,
    Optional,
)


class TransferDialog(QDialog):
    """Handles both 'copy' and verified 'move' (Copy -> SHA-256 Verify -> Delete Source)."""

    def __init__(
        self,
        tracks: list[Track],
        settings: QSettings,
        mode: str = "copy",  # "copy" or "move"
        before_start_cb: Optional[Callable[[list[Track]], None]] = None,
        on_moved_cb: Optional[Callable[[list[tuple[str, Path]]], None]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.tracks = tracks
        self.settings = settings
        self.mode = mode
        self.before_start_cb = before_start_cb
        self.on_moved_cb = on_moved_cb
        self.worker: Optional[TransferWorker] = None

        is_move = mode == "move"
        self.setWindowTitle(
            "Move Songs (Copy -> Verify -> Delete Source)" if is_move else "Copy Songs"
        )
        self.setMinimumWidth(580)

        self.total_size = sum(t.size for t in tracks)
        tot_dur = format_total_duration(sum(t.duration for t in tracks))
        layout = QVBoxLayout(self)

        if is_move:
            intro = (
                f"Ready to <b>move {len(tracks)}</b> songs "
                f"(<b>{format_size(self.total_size)}</b> · {tot_dur}).<br>"
                "Each file is copied, verified bit-for-bit with <b>SHA-256</b>, "
                "and only then permanently deleted from its source folder."
            )
        else:
            intro = (
                f"Ready to <b>copy {len(tracks)}</b> songs "
                f"(<b>{format_size(self.total_size)}</b> · {tot_dur})."
            )
        info_lbl = QLabel(intro)
        info_lbl.setWordWrap(True)
        layout.addWidget(info_lbl)

        dest_row = QHBoxLayout()
        self.dest_edit = QLineEdit()
        self.dest_edit.setPlaceholderText("Choose or type destination folder...")
        last_dest = self.settings.value("last_copy_dest", "", type=str)
        if last_dest:
            self.dest_edit.setText(last_dest)
        self.browse_btn = QPushButton("Browse...")
        self.browse_btn.setIcon(ui_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon))
        self.browse_btn.clicked.connect(self._browse_dest)
        dest_row.addWidget(self.dest_edit, 1)
        dest_row.addWidget(self.browse_btn)
        layout.addLayout(dest_row)

        self.preserve_cb = QCheckBox("Preserve subfolder structure (Artist/Album/Track)")
        self.preserve_cb.setChecked(
            self.settings.value("copy_preserve_structure", True, type=bool)
        )
        self.skip_cb = QCheckBox("Skip files that already exist in destination")
        self.skip_cb.setChecked(
            self.settings.value("copy_skip_existing", True, type=bool)
        )
        layout.addWidget(self.preserve_cb)
        layout.addWidget(self.skip_cb)

        pl_row = QHBoxLayout()
        self.export_pl_cb = QCheckBox("Also save a playlist in destination folder:")
        self.export_pl_cb.setChecked(False)
        self.export_pl_name = QLineEdit("Playlist.m3u8")
        self.export_pl_name.setEnabled(False)
        self.export_pl_cb.toggled.connect(self.export_pl_name.setEnabled)
        pl_row.addWidget(self.export_pl_cb)
        pl_row.addWidget(self.export_pl_name, 1)
        layout.addLayout(pl_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        self.status_label = ElidedLabel("")
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.status_label)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.start_btn = QPushButton("Start Verified Move" if is_move else "Start Copy")
        self.start_btn.setIcon(ui_icon("edit-copy", QStyle.StandardPixmap.SP_DialogApplyButton))
        self.start_btn.clicked.connect(self._start_transfer)
        self.cancel_btn = QPushButton("Close")
        self.cancel_btn.clicked.connect(self._cancel_or_close)
        btn_row.addWidget(self.start_btn)
        btn_row.addWidget(self.cancel_btn)
        layout.addLayout(btn_row)

    def _browse_dest(self):
        start_dir = self.dest_edit.text().strip() or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Select Destination Folder", start_dir)
        if folder:
            self.dest_edit.setText(folder)

    def _start_transfer(self):
        raw_dest = self.dest_edit.text().strip()
        if not raw_dest:
            QMessageBox.warning(self, "Missing Destination", "Please select or enter a destination folder.")
            return

        dest_path = Path(raw_dest).expanduser()
        enough_space, free_bytes = check_disk_space(dest_path, self.total_size)
        if not enough_space:
            ans = QMessageBox.warning(
                self,
                "Low Disk Space",
                f"Destination has {format_size(free_bytes)} free, "
                f"which is less than {format_size(self.total_size)}.\n\n"
                "Continue anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        if self.mode == "move":
            confirm = QMessageBox.question(
                self,
                "Confirm Move",
                f"Move {len(self.tracks)} song(s) ({format_size(self.total_size)}) to:\n"
                f"{dest_path}\n\n"
                "Original source files will be permanently deleted once SHA-256 verification passes.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if confirm != QMessageBox.StandardButton.Yes:
                return

        if self.before_start_cb is not None:
            self.before_start_cb(self.tracks)

        self.settings.setValue("last_copy_dest", str(dest_path))
        self.settings.setValue("copy_preserve_structure", self.preserve_cb.isChecked())
        self.settings.setValue("copy_skip_existing", self.skip_cb.isChecked())
        self._active_dest_path = dest_path.expanduser().resolve()
        self.dest_edit.setEnabled(False)
        self.browse_btn.setEnabled(False)
        self.preserve_cb.setEnabled(False)
        self.skip_cb.setEnabled(False)
        self.start_btn.setEnabled(False)
        self.cancel_btn.setText("Cancel")
        self.progress_bar.setValue(0)
        self.worker = TransferWorker(
            tracks=self.tracks,
            dest_dir=str(dest_path),
            mode=self.mode,
            preserve_structure=self.preserve_cb.isChecked(),
            skip_existing=self.skip_cb.isChecked(),
        )
        self.worker.progress.connect(self._on_progress)
        self.worker.finished_transfer.connect(self._on_finished)
        self.worker.start()

    def _on_progress(
        self,
        current: int,
        total: int,
        work_done: int,
        work_total: int,
        stage: str,
        filename: str,
    ):
        permille = int(round((work_done / max(1, work_total)) * 1000))
        self.progress_bar.setValue(max(0, min(1000, permille)))
        self.status_label.setText(f"{stage} ({current}/{total}): {filename}")

    def _write_dest_playlist(self, dest_entries: list[tuple[Track, Path]]) -> Optional[Path]:
        if not self.export_pl_cb.isChecked() or not dest_entries:
            return None
        dest_root = getattr(self, "_active_dest_path", None) or Path(
            self.dest_edit.text().strip()
        ).expanduser().resolve()
        raw_name = self.export_pl_name.text().strip() or "Playlist.m3u8"
        pl_path = dest_root / raw_name
        if pl_path.suffix.lower() not in {".m3u", ".m3u8"}:
            pl_path = pl_path.with_name(pl_path.name + ".m3u8")

        lines = ["#EXTM3U"]
        pl_dir = pl_path.parent.resolve()
        for track, dst_file in dest_entries:
            disp = f"{track.artist} - {track.title}" if track.artist else track.title
            disp = disp.replace("\r", " ").replace("\n", " ").strip()
            lines.append(f"#EXTINF:{track.duration},{disp}")
            rel = Path(os.path.relpath(str(dst_file.resolve()), start=str(pl_dir))).as_posix()
            lines.append(rel)
        pl_path.parent.mkdir(parents=True, exist_ok=True)
        with open(pl_path, "w", encoding="utf-8", newline="") as fh:
            fh.write("\n".join(lines) + "\n")
        return pl_path

    def _on_finished(
        self,
        succeeded: int,
        skipped: int,
        failed: int,
        errors: list,
        dest_entries: list,
        moved_pairs: list,
    ):
        self.dest_edit.setEnabled(True)
        self.browse_btn.setEnabled(True)
        self.preserve_cb.setEnabled(True)
        self.skip_cb.setEnabled(True)
        self.start_btn.setEnabled(True)
        self.cancel_btn.setText("Close")
        if not errors and (succeeded + skipped) == len(self.tracks):
            self.progress_bar.setValue(1000)

        if moved_pairs and self.on_moved_cb is not None:
            self.on_moved_cb(moved_pairs)

        pl_msg = ""
        try:
            saved_pl = self._write_dest_playlist(dest_entries)
            if saved_pl is not None:
                pl_msg = f"\nPlaylist saved: {saved_pl.name}"
        except Exception as exc:
            errors.append(f"Playlist creation error: {exc}")

        verb = "Moved" if self.mode == "move" else "Copied"
        title_noun = "Move" if self.mode == "move" else "Copy"
        summary = f"{verb}: {succeeded}  |  Skipped: {skipped}  |  Failed: {failed}"
        self.status_label.setText(summary)
        if errors:
            QMessageBox.warning(
                self,
                f"{title_noun} Completed with Warnings",
                summary + pl_msg + "\n\n" + "\n".join(errors[:10]),
            )
            if succeeded > 0 or skipped > 0:
                self.accept()
        else:
            QMessageBox.information(self, f"{title_noun} Complete", summary + pl_msg)
            self.accept()

    def _stop_worker_safely(self):
        if self.worker is not None:
            w = self.worker
            self.worker = None
            cleanup_qthread(
                w,
                signals=(w.progress, w.finished_transfer),
                timeout_ms=5000,
                cancel_fn=w.cancel,
            )

    def _cancel_or_close(self):
        if self.worker and self.worker.isRunning():
            self._cancelling = True
            self.worker.cancel()
            self.status_label.setText("Cancelling...")
        else:
            self.accept()

    def done(self, result: int):
        if self.worker and self.worker.isRunning() and not getattr(self, "_cancelling", False):
            self._cancelling = True
            self.worker.cancel()
            self.status_label.setText("Cancelling... (press Esc/close again to force)")
            return
        self._cancelling = False
        self._stop_worker_safely()
        super().done(result)

    def closeEvent(self, event: QCloseEvent):
        if self.worker and self.worker.isRunning() and not getattr(self, "_cancelling", False):
            self._cancelling = True
            self.worker.cancel()
            self.status_label.setText("Cancelling... (close again to force)")
            event.ignore()
            return
        self._cancelling = False
        self._stop_worker_safely()
        super().closeEvent(event)


CopyDialog = TransferDialog


class ShortcutCheatsheetDialog(QDialog):
    """Searchable keyboard shortcuts & mouse-gesture cheatsheet for Riffle."""

    SHORTCUTS: list[tuple[str, str, str]] = [
        ("Tagging & Editing", "F2 / Double-Click", "Edit selected tag cell inline"),
        ("Tagging & Editing", "Alt+Enter", "Properties & All Tags (opens on Properties tab)"),
        ("Tagging & Editing", "Ctrl+E", "Properties & All Tags (opens on All Tags editor tab)"),
        ("Tagging & Editing", "Ctrl+Shift+L", "Online Auto-Tagger (lookup tags & cover art using your Rules / Gemini)"),
        ("Tagging & Editing", "Ctrl+L", "Online Auto-Tagger for the focused column's field only"),
        ("Tagging & Editing", "Ctrl+Shift+R", "ReplayGain Scanner (scan, review & update Gain/Peak tags)"),
        ("Tagging & Editing", "Ctrl+V", "Paste text into focused tag cell, or paste Cover Artwork"),
        ("Tagging & Editing", "Ctrl+C", "Copy selected cell value"),
        ("Tagging & Editing", "Ctrl+Shift+C", "Copy Artist - Album"),
        ("Tagging & Editing", "Ctrl+Z", "Undo last action (tags, artwork, ReplayGain, Tag → File, Crate)"),
        ("Tagging & Editing", "Ctrl+Y / Ctrl+Shift+Z", "Redo last undone action"),
        ("Organizing & Files", "Ctrl+T", "Quick Tag → File (runs saved pattern; pauses on warnings)"),
        ("Organizing & Files", "Ctrl+Shift+T", "Tag → File (Preview & Pattern editor)"),
        ("Organizing & Files", "Ctrl+Shift+F", "Find Duplicate Songs (tag+duration & exact SHA-256)"),
        ("Organizing & Files", "Ctrl+Shift+H", "Audio Quality Check & Spectrogram (fake lossless, bit-depth, DR/LUFS, integrity)"),
        ("Organizing & Files", "Ctrl+Shift+K", "Clean Junk & Empty Folders (safety-first, OS Trash + Undo)"),
        ("Organizing & Files", "Ctrl+O", "Open Containing Folder for the selected song (Main list or Crate)"),
        ("Organizing & Files", "Delete", "Remove selected song(s) from main list (keeps files on disk)"),
        ("Organizing & Files", "Ctrl+Delete", "Move selected song(s) to System Trash"),
        ("Selection & Crate", "Drag unselected row", "Sweep-select multiple songs in the main list"),
        ("Selection & Crate", "Drag selected row", "Drag all selected song(s) into The Crate"),
        ("Selection & Crate", "Ctrl+D", "Add selected song(s) to The Crate"),
        ("Selection & Crate", "Ctrl+M", "Show selected Crate song(s) in main list (when Crate is focused)"),
        ("Selection & Crate", "Alt+S / Alt+Shift+S", "Scroll to / cycle through selected song(s) (Main list or Crate, keeps selection)"),
        ("Selection & Crate", "Alt+1 / Alt+2", "Focus Main list (Alt+1) or The Crate (Alt+2, if open)"),
        ("Selection & Crate", "Alt+C", "Show or hide The Crate staging panel"),
        ("Selection & Crate", "Delete (in Crate)", "Remove selected song(s) from The Crate"),
        ("Selection & Crate", "Ctrl+Shift+A", "Deselect all songs"),
        ("Selection & Crate", "Alt + Click Select All", "Deselect all songs (label changes while Alt is held)"),
        ("Playback & Search", "Space", "Play / Pause selected song (Main list, Crate, Auto-Tagger, Duplicate Finder, or Audio Quality Check)"),
        ("Playback & Search", "Shift+Space", "Stop preview playback"),
        ("Playback & Search", "Alt+Left / Alt+Right", "Play Previous / Next song in the inline player"),
        ("Playback & Search", "Ctrl+Left / Ctrl+Right", "Seek backward / forward 2 seconds"),
        ("Playback & Search", "Ctrl+Shift+Left / Ctrl+Shift+Right", "Seek backward / forward 5 seconds"),
        ("Playback & Search", "Ctrl+Up / Ctrl+Down", "Increase / decrease preview volume (±5%)"),
        ("Playback & Search", "Ctrl+F", "Focus main Search box (Esc clears / returns to list)"),
        ("Playback & Search", "Ctrl+I", "Isolate songs matching the focused cell's column & value"),
        ("Playback & Search", "Ctrl+Shift+I", "Clear active column isolation (keeps other filters)"),
        ("Playback & Search", "Ctrl+Q", "Clear All Filters (resets search, filters, decades & isolation)"),
        ("Playback & Search", "Ctrl+Shift+Q", "Clear All Filters and collapse More Filters"),
        ("Playback & Search", "Ctrl+R", "Refresh Filters (unpin edited rows & re-apply active filters)"),
        ("Playback & Search", "Ctrl+G", "Search Google using your active custom template"),
        ("Playback & Search", "Ctrl+Shift+G", "Customize Google Search template & saved presets"),
        ("All Tags Window", "Alt+Left / Alt+Right", "Step to Previous / Next song"),
        ("All Tags Window", "F2 / Double-Click", "Edit selected tag value"),
        ("All Tags Window", "Ctrl+C", "Copy selected property value"),
        ("General", "F1", "Open this Keyboard Shortcuts cheatsheet"),
    ]

    SHORTCUT_KEYWORDS: dict[tuple[str, str], str] = {
        ("Tagging & Editing", "F2 / Double-Click"): "rename metadata inline cell mouse",
        ("Tagging & Editing", "Alt+Enter"): "song info properties details technical specs bitrate sample rate md5 cover",
        ("Tagging & Editing", "Ctrl+E"): "metadata raw inspect extended custom tags properties",
        ("Tagging & Editing", "Ctrl+Shift+L"): "online auto tagger lookup gemini musicbrainz itunes deezer cover art rules",
        ("Tagging & Editing", "Ctrl+L"): "online auto tagger single field column lookup year date language composer genre",
        ("Tagging & Editing", "Ctrl+Shift+R"): "rg loudness volume normalize lufs ebu r128 peak",
        ("Tagging & Editing", "Ctrl+V"): "clipboard image picture album art cover",
        ("Tagging & Editing", "Ctrl+C"): "clipboard duplicate text",
        ("Tagging & Editing", "Ctrl+Shift+C"): "clipboard search artist album",
        ("Tagging & Editing", "Ctrl+Z"): "revert rollback back history",
        ("Tagging & Editing", "Ctrl+Y / Ctrl+Shift+Z"): "reapply forward history",
        ("Organizing & Files", "Ctrl+T"): "rename move organize folder pattern fast auto",
        ("Organizing & Files", "Ctrl+Shift+T"): "rename move organize folder pattern formula puddletag",
        ("Organizing & Files", "Ctrl+Shift+F"): "dedup dupes copies identical sha256 hash",
        ("Organizing & Files", "Ctrl+Shift+H"): "audio quality check spectrogram spek fake lossless transcode upsample hi-res 24bit dynamic range dr lufs clipping integrity md5 health",
        ("Organizing & Files", "Ctrl+Shift+K"): "broom sweep junk empty orphan folder cleanup",
        ("Organizing & Files", "Ctrl+O"): "open containing folder reveal explorer dolphin file manager show",
        ("Organizing & Files", "Delete"): "remove clear hide list",
        ("Organizing & Files", "Ctrl+Delete"): "bin recycle erase trash file",
        ("Selection & Crate", "Drag unselected row"): "mouse select highlight multiple",
        ("Selection & Crate", "Drag selected row"): "mouse stage playlist drop",
        ("Selection & Crate", "Ctrl+D"): "stage playlist collect",
        ("Selection & Crate", "Ctrl+M"): "locate reveal jump find crate main list",
        ("Selection & Crate", "Alt+S / Alt+Shift+S"): "scroll jump center locate cycle next previous selected sort header view",
        ("Selection & Crate", "Alt+1 / Alt+2"): "focus switch jump panel main list crate",
        ("Selection & Crate", "Alt+C"): "show hide toggle open close crate panel sidebar",
        ("Selection & Crate", "Delete (in Crate)"): "remove clear crate playlist",
        ("Selection & Crate", "Ctrl+Shift+A"): "unselect clear selection none",
        ("Selection & Crate", "Alt + Click Select All"): "unselect clear selection none mouse",
        ("Playback & Search", "Space"): "audio music preview toggle pause start crate duplicates auto tagger",
        ("Playback & Search", "Shift+Space"): "audio music preview stop halt transport",
        ("Playback & Search", "Alt+Left / Alt+Right"): "audio music skip prev next track transport",
        ("Playback & Search", "Ctrl+Left / Ctrl+Right"): "audio scrub jump rewind fast forward transport 2s",
        ("Playback & Search", "Ctrl+Shift+Left / Ctrl+Shift+Right"): "audio scrub jump rewind fast forward transport 5s",
        ("Playback & Search", "Ctrl+Up / Ctrl+Down"): "audio volume louder quieter sound level up down transport",
        ("Playback & Search", "Ctrl+F"): "find filter search box query focus",
        ("Playback & Search", "Ctrl+I"): "isolate filter column exact match cell artist album folder",
        ("Playback & Search", "Ctrl+Shift+I"): "clear unisolate reset isolation filter",
        ("Playback & Search", "Ctrl+Q"): "clear reset all filters search decades isolation unfilter",
        ("Playback & Search", "Ctrl+Shift+Q"): "clear reset all filters close collapse hide more filters",
        ("Playback & Search", "Ctrl+R"): "reload reapply unpin pinned refresh filter audit",
        ("Playback & Search", "Ctrl+G"): "web lookup browser internet",
        ("Playback & Search", "Ctrl+Shift+G"): "web lookup browser template preset",
        ("All Tags Window", "Alt+Left / Alt+Right"): "prev next navigate track",
        ("All Tags Window", "F2 / Double-Click"): "rename metadata inline mouse",
        ("All Tags Window", "Ctrl+C"): "clipboard copy property technical specs",
        ("General", "F1"): "help keys guide reference",
    }

    _KEY_ALIASES: dict[str, str] = {
        "control": "ctrl",
        "cmd": "ctrl",
        "del": "delete",
        "spacebar": "space",
        "dblclick": "double click",
        "esc": "escape",
        "prev": "previous",
        "fwd": "forward",
        "sec": "seconds",
        "secs": "seconds",
    }

    @classmethod
    def _normalize_search_text(cls, text: str) -> str:
        cleaned = re.sub(r"[+\-/_→(),]+", " ", text.lower())
        return re.sub(r"\s+", " ", cleaned).strip()

    @classmethod
    def _tokenize_query(cls, query: str) -> list[str]:
        norm = cls._normalize_search_text(query)
        if not norm:
            return []
        tokens: list[str] = []
        for raw in norm.split():
            mapped = cls._KEY_ALIASES.get(raw, raw)
            tokens.extend(mapped.split())
        return tokens

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Keyboard Shortcuts — Riffle")
        self.resize(640, 540)
        self.setMinimumSize(500, 380)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText(
            "Filter shortcuts (e.g. seek 5, ctrl f, rewind, broom, trash)..."
        )
        self.search_edit.textChanged.connect(self._apply_filter)
        self.search_edit.installEventFilter(self)
        layout.addWidget(self.search_edit)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Shortcut", "Action"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setAllColumnsShowFocus(True)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hdr = self.tree.header()
        hdr.setStretchLastSection(True)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tree.setColumnWidth(0, 260)

        cat_font = QFont()
        cat_font.setBold(True)
        mono_font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)

        self._cat_items: dict[str, QTreeWidgetItem] = {}
        self._entries: list[tuple[QTreeWidgetItem, QTreeWidgetItem, str, str, str]] = []
        for cat, keys, desc in self.SHORTCUTS:
            cat_item = self._cat_items.get(cat)
            if cat_item is None:
                cat_item = QTreeWidgetItem([cat, ""])
                cat_item.setFont(0, cat_font)
                cat_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.tree.addTopLevelItem(cat_item)
                cat_item.setFirstColumnSpanned(True)
                cat_item.setExpanded(True)
                self._cat_items[cat] = cat_item
            child = QTreeWidgetItem([keys, desc])
            child.setFont(0, mono_font)
            cat_item.addChild(child)
            extra = self.SHORTCUT_KEYWORDS.get((cat, keys), "")
            if "left" in keys.lower() or "right" in keys.lower():
                extra = f"{extra} arrow arrows"
            norm_blob = self._normalize_search_text(f"{cat} {keys} {desc} {extra}")
            raw_blob = f"{cat.lower()} {keys.lower()} {desc.lower()} {extra.lower()}"
            self._entries.append((cat_item, child, cat, norm_blob, raw_blob))

        layout.addWidget(self.tree, 1)

        footer = QHBoxLayout()
        self._default_tip = (
            "Tip: Search by key, action, or intent (Esc clears filter, ↓ jumps to list)."
        )
        self.count_label = QLabel(self._default_tip)
        self.count_label.setStyleSheet("color: #6b7280; font-size: 11px;")
        footer.addWidget(self.count_label, 1)
        close_btn = QPushButton("Close")
        close_btn.setDefault(True)
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        layout.addLayout(footer)

        self.search_edit.setFocus()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.search_edit and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Down:
                for _cat_item, child, _cat, _norm, _raw in self._entries:
                    if not child.isHidden():
                        self.tree.setFocus()
                        self.tree.setCurrentItem(child)
                        return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.search_edit.text():
            self.search_edit.clear()
            self.search_edit.setFocus()
            event.accept()
            return
        super().keyPressEvent(event)

    def _apply_filter(self, text: str):
        tokens = self._tokenize_query(text)
        visible = 0
        cat_visible: dict[str, int] = {cat: 0 for cat in self._cat_items}
        for _cat_item, child, cat, norm_blob, raw_blob in self._entries:
            if not tokens:
                match = True
            else:
                match = True
                for tok in tokens:
                    if len(tok) == 1:
                        if not re.search(rf"\b{re.escape(tok)}\b", norm_blob):
                            match = False
                            break
                    elif tok not in norm_blob and tok not in raw_blob:
                        match = False
                        break
            child.setHidden(not match)
            if match:
                visible += 1
                cat_visible[cat] += 1
        for cat, cat_item in self._cat_items.items():
            has_any = cat_visible[cat] > 0
            cat_item.setHidden(not has_any)
            if has_any:
                cat_item.setExpanded(True)
        if not tokens:
            self.count_label.setText(self._default_tip)
        elif visible == 0:
            self.count_label.setText(
                f'0 of {len(self.SHORTCUTS)} shortcuts — try "play", "seek", "tag", "trash", or "ctrl"'
            )
        else:
            self.count_label.setText(f"{visible} of {len(self.SHORTCUTS)} shortcuts")


class UndoMetadataWorker(QThread):
    """Atomically applies per-track tag, raw-tag, or artwork snapshots for Undo / Redo."""

    finished_apply = pyqtSignal(list, list)  # (updated_pairs, errors)

    def __init__(
        self,
        tracks_by_path: dict[str, Track],
        library_root: Optional[Path],
        tag_map: Optional[dict[str, dict[str, str]]] = None,
        art_map: Optional[dict[str, Optional[ArtworkPayload]]] = None,
        raw_ops: Optional[tuple[str, dict[str, str], list[str]]] = None,
    ):
        super().__init__()
        self.tracks_by_path = tracks_by_path
        self.library_root = library_root
        self.tag_map = tag_map
        self.art_map = art_map
        self.raw_ops = raw_ops
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        updated: list[tuple[str, Track]] = []
        errors: list[str] = []

        def _resolve_trk(p: str) -> Optional[Track]:
            t = self.tracks_by_path.get(p)
            if t is None:
                try:
                    t = self.tracks_by_path.get(str(Path(p).resolve()))
                except OSError:
                    pass
            return t

        if self.raw_ops:
            abs_p, set_tags, del_keys = self.raw_ops
            trk = _resolve_trk(abs_p)
            if trk is not None and not self._cancelled:
                try:
                    new_trk = atomic_apply_raw_tag_changes(
                        trk, set_tags, del_keys, self.library_root
                    )
                    updated.append((abs_p, new_trk))
                except Exception as exc:
                    errors.append(f"{Path(abs_p).name}: {exc}")
        elif self.tag_map or self.art_map:
            all_paths = list(
                dict.fromkeys(
                    [*(self.tag_map.keys() if self.tag_map else ()), *(self.art_map.keys() if self.art_map else ())]
                )
            )
            for abs_p in all_paths:
                if self._cancelled:
                    break
                trk = _resolve_trk(abs_p)
                if trk is None:
                    continue
                changes = self.tag_map.get(abs_p) if self.tag_map else None
                has_art = self.art_map is not None and abs_p in self.art_map
                payload = self.art_map[abs_p] if has_art else None
                try:
                    if changes and has_art:
                        def _combined_mutator(audio, _fc=changes, _ap=payload):
                            _apply_tag_changes_to_audio(audio, _fc)
                            _apply_artwork_to_audio(audio, _ap)

                        new_trk = _atomic_mutate_track(
                            trk, _combined_mutator, library_root=self.library_root
                        )
                    elif changes:
                        new_trk = atomic_update_track_tags(trk, changes, self.library_root)
                    elif has_art:
                        new_trk = atomic_set_track_artwork(trk, payload, self.library_root)
                    else:
                        continue
                    updated.append((abs_p, new_trk))
                except Exception as exc:
                    errors.append(f"{Path(abs_p).name}: {exc}")
        self.finished_apply.emit(updated, errors)

