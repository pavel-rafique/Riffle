"""Crate tree widget and staging CratePanel."""

from __future__ import annotations

import dataclasses
import json
import os

from PyQt6.QtCore import (
    QSize,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QDragEnterEvent,
    QKeySequence,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStyle,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from pathlib import Path
from riffle.file_ops import is_inside_folder
from riffle.player import ElidedLabel
from riffle.scanner import Track
from riffle.ui.common import (
    RIFFLE_TRACKS_MIME,
    format_duration,
    format_size,
    format_total_duration,
    make_move_icon,
    ui_icon,
)
from typing import Optional


class CrateTreeWidget(QTreeWidget):
    """Flat multi-column list supporting internal reorder and drag-drop from the main table."""

    reordered = pyqtSignal()
    tracks_dropped = pyqtSignal(list, int)  # (abs_paths, insert_row; -1 = append)
    playlist_files_dropped = pyqtSignal(list)  # list[Path] (.m3u / .m3u8)

    def minimumSizeHint(self) -> QSize:
        return QSize(80, 44)

    @staticmethod
    def _extract_playlist_paths(mime_data) -> list[Path]:
        if mime_data is None or not mime_data.hasUrls():
            return []
        valid: list[Path] = []
        for url in mime_data.urls():
            if not url.isLocalFile():
                continue
            p = Path(url.toLocalFile())
            try:
                if p.is_file() and p.suffix.lower() in {".m3u", ".m3u8"}:
                    valid.append(p)
            except OSError:
                continue
        return valid

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasFormat(RIFFLE_TRACKS_MIME) or self._extract_playlist_paths(
            event.mimeData()
        ):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat(RIFFLE_TRACKS_MIME) or self._extract_playlist_paths(
            event.mimeData()
        ):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        pl_paths = self._extract_playlist_paths(event.mimeData())
        if pl_paths:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.playlist_files_dropped.emit(pl_paths)
            return
        if event.mimeData().hasFormat(RIFFLE_TRACKS_MIME):
            try:
                raw = bytes(event.mimeData().data(RIFFLE_TRACKS_MIME)).decode("utf-8")
                abs_paths = json.loads(raw)
                if not isinstance(abs_paths, list):
                    abs_paths = []
            except Exception:
                abs_paths = []
            if abs_paths:
                target_item = self.itemAt(event.position().toPoint())
                insert_row = (
                    self.indexOfTopLevelItem(target_item)
                    if target_item is not None
                    else -1
                )
                event.setDropAction(Qt.DropAction.CopyAction)
                event.accept()
                self.tracks_dropped.emit(abs_paths, insert_row)
                return
            event.ignore()
            return
        super().dropEvent(event)
        self.reordered.emit()


class CratePanel(QFrame):
    """Multi-column persistent staging list across searches & playlist loader."""

    COLUMNS = ["#", "Title", "Artist", "Duration", "Album", "Language", "Format", "Path"]
    DEFAULT_HIDDEN_COLS = {4, 5, 6, 7}

    changed = pyqtSignal()
    columns_changed = pyqtSignal()
    play_requested = pyqtSignal(object)  # Track
    copy_requested = pyqtSignal()
    move_requested = pyqtSignal()
    create_playlist_requested = pyqtSignal()
    update_playlist_requested = pyqtSignal()
    load_playlist_requested = pyqtSignal()
    import_spotify_requested = pyqtSignal()
    detach_loaded_playlist_requested = pyqtSignal()
    show_in_main_list_requested = pyqtSignal(object)  # list[Track] (or Track)
    allow_duplicates_changed = pyqtSignal(bool)
    crate_mutated = pyqtSignal(str, list, list)  # (label, before_tracks, after_tracks)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumWidth(290)
        self._last_snapshot: list[Track] = []
        self._suppress_undo_emit = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        header_row = QHBoxLayout()
        title_lbl = QLabel("<b>The Crate</b> (Staging List)")
        header_row.addWidget(title_lbl, 1)

        self.crate_actions_btn = QPushButton("Crate Actions")
        self.crate_actions_btn.setIcon(
            ui_icon("application-menu", QStyle.StandardPixmap.SP_FileDialogDetailedView)
        )
        self.crate_actions_btn.setToolTip(
            "Load playlists, import Spotify, save/update playlists, or copy/move Crate files"
        )
        crate_menu = QMenu(self.crate_actions_btn)
        self.load_file_act = QAction("Load .m3u / .m3u8 File...", crate_menu)
        self.load_file_act.setIcon(
            ui_icon("document-open", QStyle.StandardPixmap.SP_DialogOpenButton)
        )
        self.load_file_act.triggered.connect(self.load_playlist_requested.emit)

        self.load_spotify_act = QAction("Import Spotify Playlist Link...", crate_menu)
        self.load_spotify_act.setIcon(
            ui_icon("network-workgroup", QStyle.StandardPixmap.SP_DriveNetIcon)
        )
        self.load_spotify_act.triggered.connect(self.import_spotify_requested.emit)

        self.save_pl_act = QAction("Save Playlist...", crate_menu)
        self.save_pl_act.setIcon(
            ui_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton)
        )
        self.save_pl_act.triggered.connect(self.create_playlist_requested.emit)

        self.upd_pl_act = QAction("Update Playlist...", crate_menu)
        self.upd_pl_act.setIcon(
            ui_icon("view-refresh", QStyle.StandardPixmap.SP_BrowserReload)
        )
        self.upd_pl_act.triggered.connect(self.update_playlist_requested.emit)

        self.copy_crate_act = QAction("Copy Crate...", crate_menu)
        self.copy_crate_act.setIcon(
            ui_icon("edit-copy", QStyle.StandardPixmap.SP_DirLinkIcon)
        )
        self.copy_crate_act.triggered.connect(self.copy_requested.emit)

        self.move_crate_act = QAction("Move Crate...", crate_menu)
        self.move_crate_act.setIcon(make_move_icon())
        self.move_crate_act.triggered.connect(self.move_requested.emit)

        self.show_in_main_act = QAction("Show Selected in Main List\tCtrl+M", crate_menu)
        self.show_in_main_act.setIcon(
            ui_icon("edit-find", QStyle.StandardPixmap.SP_FileDialogContentsView)
        )
        self.show_in_main_act.triggered.connect(self._emit_show_selected_in_main)

        self.allow_duplicates_act = QAction("Allow Duplicates in Crate", crate_menu)
        self.allow_duplicates_act.setCheckable(True)
        self.allow_duplicates_act.setChecked(False)
        self.allow_duplicates_act.setToolTip(
            "When unchecked, songs already in The Crate are skipped when adding or dragging"
        )
        self.allow_duplicates_act.toggled.connect(self.allow_duplicates_changed.emit)

        crate_menu.addAction(self.load_file_act)
        crate_menu.addAction(self.load_spotify_act)
        crate_menu.addSeparator()
        crate_menu.addAction(self.save_pl_act)
        crate_menu.addAction(self.upd_pl_act)
        crate_menu.addSeparator()
        crate_menu.addAction(self.copy_crate_act)
        crate_menu.addAction(self.move_crate_act)
        crate_menu.addSeparator()
        crate_menu.addAction(self.show_in_main_act)
        crate_menu.addSeparator()
        crate_menu.addAction(self.allow_duplicates_act)

        self.crate_actions_btn.setMenu(crate_menu)
        # Keep alias for backwards compatibility
        self.load_pl_btn = self.crate_actions_btn
        header_row.addWidget(self.crate_actions_btn)
        layout.addLayout(header_row)

        self.loaded_pl_bar = QWidget()
        lp_row = QHBoxLayout(self.loaded_pl_bar)
        lp_row.setContentsMargins(2, 0, 2, 0)
        lp_row.setSpacing(4)
        self.loaded_pl_label = ElidedLabel("")
        self.loaded_pl_label.setStyleSheet("color: #2e7d32; font-size: 11px;")
        self.detach_pl_btn = QToolButton()
        self.detach_pl_btn.setText("×")
        self.detach_pl_btn.setToolTip("Detach loaded playlist file")
        self.detach_pl_btn.clicked.connect(self.detach_loaded_playlist_requested.emit)
        lp_row.addWidget(self.loaded_pl_label, 1)
        lp_row.addWidget(self.detach_pl_btn)
        self.loaded_pl_bar.setVisible(False)
        layout.addWidget(self.loaded_pl_bar)

        self.tree = CrateTreeWidget()
        self.tree.setMinimumHeight(44)
        self.tree.setColumnCount(len(self.COLUMNS))
        self.tree.setHeaderLabels(self.COLUMNS)
        self.tree.setRootIsDecorated(False)
        self.tree.setItemsExpandable(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setDragEnabled(True)
        self.tree.setAcceptDrops(True)
        self.tree.setDropIndicatorShown(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        root_item = self.tree.invisibleRootItem()
        root_item.setFlags(root_item.flags() | Qt.ItemFlag.ItemIsDropEnabled)

        hdr = self.tree.header()
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hdr.setStretchLastSection(True)
        hdr.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        hdr.customContextMenuRequested.connect(self._show_header_menu)

        self.DEFAULT_WIDTHS = {
            0: 36,   # #
            1: 135,  # Title
            2: 105,  # Artist
            3: 58,   # Duration
            4: 110,  # Album
            5: 76,   # Language
            6: 56,   # Format
            7: 180,  # Path
        }
        for col_idx, width in self.DEFAULT_WIDTHS.items():
            self.tree.setColumnWidth(col_idx, width)
        for c in self.DEFAULT_HIDDEN_COLS:
            self.tree.setColumnHidden(c, True)

        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.reordered.connect(self._on_reordered)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_item_context_menu)
        layout.addWidget(self.tree, 1)

        ord_row = QHBoxLayout()
        up_btn = QToolButton()
        up_btn.setIcon(ui_icon("go-up", QStyle.StandardPixmap.SP_ArrowUp))
        up_btn.setToolTip("Move Selected Up")
        up_btn.clicked.connect(lambda: self._move_selected(-1))

        down_btn = QToolButton()
        down_btn.setIcon(ui_icon("go-down", QStyle.StandardPixmap.SP_ArrowDown))
        down_btn.setToolTip("Move Selected Down")
        down_btn.clicked.connect(lambda: self._move_selected(1))

        rem_btn = QPushButton("Remove")
        rem_btn.setIcon(ui_icon("list-remove", QStyle.StandardPixmap.SP_TrashIcon))
        rem_btn.clicked.connect(self.remove_selected)

        clear_btn = QPushButton("Clear")
        clear_btn.setIcon(ui_icon("edit-clear", QStyle.StandardPixmap.SP_DialogResetButton))
        clear_btn.clicked.connect(self.clear_all)

        ord_row.addWidget(up_btn)
        ord_row.addWidget(down_btn)
        ord_row.addStretch()
        ord_row.addWidget(rem_btn)
        ord_row.addWidget(clear_btn)
        layout.addLayout(ord_row)

        self.summary_label = QLabel("Crate is empty.")
        self.summary_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.summary_label.setMinimumWidth(60)
        layout.addWidget(self.summary_label)

        del_shortcut = QShortcut(QKeySequence.StandardKey.Delete, self.tree)
        del_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        del_shortcut.activated.connect(self.remove_selected)

        self.changed.connect(self._refresh_summary)
        self._refresh_summary()

    def _toggle_crate_column(self, col_idx: int, visible: bool):
        self.tree.setColumnHidden(col_idx, not visible)
        if visible and self.tree.columnWidth(col_idx) <= 0:
            self.tree.setColumnWidth(col_idx, self.DEFAULT_WIDTHS.get(col_idx, 80))
        self.columns_changed.emit()

    def _show_header_menu(self, pos):
        menu = QMenu(self)
        header = self.tree.header()
        for col_idx, name in enumerate(self.COLUMNS):
            act = QAction(name, menu)
            act.setCheckable(True)
            act.setChecked(not self.tree.isColumnHidden(col_idx))
            if col_idx == 1:  # Keep Title visible
                act.setEnabled(False)
            act.toggled.connect(
                lambda checked, c=col_idx: self._toggle_crate_column(c, checked)
            )
            menu.addAction(act)
        menu.exec(header.mapToGlobal(pos))

    def _make_item(self, idx_num: int, track: Track) -> QTreeWidgetItem:
        item = QTreeWidgetItem(
            [
                str(idx_num),
                track.title,
                track.artist,
                format_duration(track.duration),
                track.album,
                track.language,
                track.fmt,
                track.abs_path,
            ]
        )
        item.setFlags(
            Qt.ItemFlag.ItemIsSelectable
            | Qt.ItemFlag.ItemIsEnabled
            | Qt.ItemFlag.ItemIsDragEnabled
        )
        item.setTextAlignment(0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        item.setTextAlignment(3, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        item.setData(0, Qt.ItemDataRole.UserRole, track)
        tip = (
            f"{track.artist} — {track.title}\n"
            f"Album: {track.album or '—'} ({track.year or '—'})\n"
            f"Language: {track.language or '—'} | Format: {track.fmt}\n"
            f"{track.rel_path}"
        )
        for c in range(len(self.COLUMNS)):
            item.setToolTip(c, tip)
        return item

    def _renumber_rows(self):
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setText(0, str(i + 1))

    def set_loaded_playlist_display(self, playlist_path: Optional[Path]):
        if playlist_path is None:
            self.loaded_pl_label.set_full_text("")
            self.loaded_pl_bar.setVisible(False)
        else:
            self.loaded_pl_label.set_full_text(f"Editing: {playlist_path.name}")
            self.loaded_pl_label.setToolTip(str(playlist_path))
            self.loaded_pl_bar.setVisible(True)

    def _emit_mutation(self, label: str, before: list[Track]):
        after = self.tracks()
        self._last_snapshot = list(after)
        if not self._suppress_undo_emit and before != after:
            self.crate_mutated.emit(label, before, after)

    def set_tracks_snapshot(self, tracks: list[Track]):
        """Restores Crate items without pushing a new Undo entry."""
        self._suppress_undo_emit = True
        try:
            self.tree.clear()
            for idx, trk in enumerate(tracks, start=1):
                self.tree.addTopLevelItem(self._make_item(idx, trk))
            self._last_snapshot = list(tracks)
            self.changed.emit()
        finally:
            self._suppress_undo_emit = False

    def _on_reordered(self):
        before = list(self._last_snapshot)
        self._renumber_rows()
        self._emit_mutation("Reorder Crate", before)
        self.changed.emit()

    def tracks(self) -> list[Track]:
        result: list[Track] = []
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            trk = item.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(trk, Track):
                result.append(trk)
        return result

    def count(self) -> int:
        return self.tree.topLevelItemCount()

    def allow_duplicates(self) -> bool:
        return self.allow_duplicates_act.isChecked()

    def set_allow_duplicates(self, enabled: bool):
        self.allow_duplicates_act.blockSignals(True)
        self.allow_duplicates_act.setChecked(bool(enabled))
        self.allow_duplicates_act.blockSignals(False)

    @staticmethod
    def _norm_track_key(abs_path: str) -> str:
        return os.path.normcase(os.path.normpath(abs_path))

    def add_tracks(
        self,
        new_tracks: list[Track],
        undo_label: str = "",
        insert_at: int = -1,
        allow_duplicates_override: Optional[bool] = None,
    ) -> tuple[int, int]:
        """Adds tracks to The Crate (respects Allow Duplicates menu toggle; optional insert_at row)."""
        if not new_tracks:
            return 0, 0
        before = self.tracks()
        allow_dups = (
            self.allow_duplicates()
            if allow_duplicates_override is None
            else bool(allow_duplicates_override)
        )
        existing_keys = set() if allow_dups else {self._norm_track_key(t.abs_path) for t in before}
        base_num = self.tree.topLevelItemCount()
        added = 0
        skipped = 0
        use_insert = 0 <= insert_at < base_num
        pos = insert_at
        for track in new_tracks:
            key = self._norm_track_key(track.abs_path) if not allow_dups else ""
            if not allow_dups and key in existing_keys:
                skipped += 1
                continue
            if not allow_dups:
                existing_keys.add(key)
            added += 1
            item = self._make_item(base_num + added, track)
            if use_insert:
                self.tree.insertTopLevelItem(pos, item)
                pos += 1
            else:
                self.tree.addTopLevelItem(item)
        if use_insert and added:
            self._renumber_rows()
        if added:
            lbl = undo_label or f"Add {added} song(s) to Crate"
            self._emit_mutation(lbl, before)
            self.changed.emit()
        return added, skipped

    def remove_by_paths(self, abs_paths: set[str]):
        if not abs_paths:
            return
        removed_any = False
        for i in range(self.tree.topLevelItemCount() - 1, -1, -1):
            item = self.tree.topLevelItem(i)
            trk = item.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(trk, Track) and trk.abs_path in abs_paths:
                self.tree.takeTopLevelItem(i)
                removed_any = True
        if removed_any:
            self._renumber_rows()
            self._last_snapshot = self.tracks()
            self.changed.emit()

    def apply_moved_paths(
        self,
        moved_pairs: list[tuple[str, Path]],
        library_root: Optional[Path],
    ):
        if not moved_pairs:
            return
        move_map = {old: new_dst for old, new_dst in moved_pairs}
        lib_resolved = library_root.resolve() if library_root and library_root.exists() else None
        changed_any = False
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            trk = item.data(0, Qt.ItemDataRole.UserRole)
            if not isinstance(trk, Track):
                continue
            new_dst = move_map.get(trk.abs_path)
            if new_dst is None:
                continue
            resolved_dst = new_dst.resolve(strict=False)
            if lib_resolved is not None and is_inside_folder(resolved_dst, lib_resolved):
                rel = resolved_dst.relative_to(lib_resolved).as_posix()
            else:
                rel = resolved_dst.name
            new_trk = dataclasses.replace(trk, abs_path=str(resolved_dst), rel_path=rel)
            item.setText(7, str(resolved_dst))
            item.setData(0, Qt.ItemDataRole.UserRole, new_trk)
            tip = (
                f"{new_trk.artist} — {new_trk.title}\n"
                f"Album: {new_trk.album or '—'} ({new_trk.year or '—'})\n"
                f"Language: {new_trk.language or '—'} | Format: {new_trk.fmt}\n"
                f"{new_trk.rel_path}"
            )
            for c in range(len(self.COLUMNS)):
                item.setToolTip(c, tip)
            changed_any = True
        if changed_any:
            self._last_snapshot = self.tracks()
            self.changed.emit()

    def apply_updated_tracks(self, updated_pairs: list[tuple[str, Track]]):
        if not updated_pairs:
            return
        upd_map = {old_abs: new_trk for old_abs, new_trk in updated_pairs}
        changed_any = False
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            trk = item.data(0, Qt.ItemDataRole.UserRole)
            if not isinstance(trk, Track):
                continue
            replacement = upd_map.get(trk.abs_path)
            if replacement is None:
                continue
            item.setText(1, replacement.title)
            item.setText(2, replacement.artist)
            item.setText(3, format_duration(replacement.duration))
            item.setText(4, replacement.album)
            item.setText(5, replacement.language)
            item.setText(6, replacement.fmt)
            item.setText(7, replacement.abs_path)
            item.setData(0, Qt.ItemDataRole.UserRole, replacement)
            tip = (
                f"{replacement.artist} — {replacement.title}\n"
                f"Album: {replacement.album or '—'} ({replacement.year or '—'})\n"
                f"Language: {replacement.language or '—'} | Format: {replacement.fmt}\n"
                f"{replacement.rel_path}"
            )
            for c in range(len(self.COLUMNS)):
                item.setToolTip(c, tip)
            changed_any = True
        if changed_any:
            self._last_snapshot = self.tracks()
            self.changed.emit()

    def remove_selected(self):
        rows = sorted(
            {self.tree.indexOfTopLevelItem(item) for item in self.tree.selectedItems()},
            reverse=True,
        )
        if not rows:
            return
        before = self.tracks()
        for row in rows:
            self.tree.takeTopLevelItem(row)
        self._renumber_rows()
        self._emit_mutation(f"Remove {len(rows)} from Crate", before)
        self.changed.emit()

    def clear_all(self):
        if self.tree.topLevelItemCount() == 0:
            return
        before = self.tracks()
        self.tree.clear()
        self._emit_mutation(f"Clear Crate ({len(before)} songs)", before)
        self.changed.emit()

    def _move_selected(self, delta: int):
        count = self.tree.topLevelItemCount()
        rows = sorted(
            {self.tree.indexOfTopLevelItem(i) for i in self.tree.selectedItems()}
        )
        if not rows:
            return
        if delta < 0 and rows[0] == 0:
            return
        if delta > 0 and rows[-1] == count - 1:
            return

        before = self.tracks()
        order = rows if delta < 0 else list(reversed(rows))
        new_rows: list[int] = []
        for row in order:
            item = self.tree.takeTopLevelItem(row)
            target = row + delta
            self.tree.insertTopLevelItem(target, item)
            new_rows.append(target)

        self.tree.clearSelection()
        for r in new_rows:
            self.tree.topLevelItem(r).setSelected(True)
        self._renumber_rows()
        self._emit_mutation("Reorder Crate", before)
        self.changed.emit()

    def selected_tracks(self) -> list[Track]:
        """Returns currently selected Crate tracks in top-to-bottom Crate order (falls back to current item)."""
        sel = self.tree.selectedItems()
        if sel:
            items = sorted(sel, key=self.tree.indexOfTopLevelItem)
        else:
            cur = self.tree.currentItem()
            items = [cur] if cur is not None else []
        out: list[Track] = []
        for item in items:
            trk = item.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(trk, Track):
                out.append(trk)
        return out

    def _emit_show_selected_in_main(self):
        self.show_in_main_list_requested.emit(self.selected_tracks())

    def _show_item_context_menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is not None and not item.isSelected():
            self.tree.clearSelection()
            item.setSelected(True)
            self.tree.setCurrentItem(item)
        sel = self.tree.selectedItems()
        active_item = item or (sel[0] if sel else self.tree.currentItem())
        trk = (
            active_item.data(0, Qt.ItemDataRole.UserRole)
            if active_item is not None
            else None
        )
        if not isinstance(trk, Track):
            return

        sel_tracks = self.selected_tracks()
        if not sel_tracks:
            sel_tracks = [trk]

        menu = QMenu(self)
        show_label = (
            f"Show {len(sel_tracks)} Songs in Main List\tCtrl+M"
            if len(sel_tracks) > 1
            else "Show in Main List\tCtrl+M"
        )
        show_act = QAction(show_label, menu)
        show_act.setIcon(
            ui_icon("edit-find", QStyle.StandardPixmap.SP_FileDialogContentsView)
        )
        show_act.triggered.connect(
            lambda _checked=False, ts=list(sel_tracks): self.show_in_main_list_requested.emit(ts)
        )
        menu.addAction(show_act)

        play_act = QAction("Play in Preview", menu)
        play_act.setIcon(
            ui_icon("media-playback-start", QStyle.StandardPixmap.SP_MediaPlay)
        )
        play_act.triggered.connect(lambda: self.play_requested.emit(trk))
        menu.addAction(play_act)

        menu.addSeparator()
        up_act = QAction("Move Up", menu)
        up_act.setIcon(ui_icon("go-up", QStyle.StandardPixmap.SP_ArrowUp))
        up_act.triggered.connect(lambda: self._move_selected(-1))
        menu.addAction(up_act)

        down_act = QAction("Move Down", menu)
        down_act.setIcon(ui_icon("go-down", QStyle.StandardPixmap.SP_ArrowDown))
        down_act.triggered.connect(lambda: self._move_selected(1))
        menu.addAction(down_act)

        menu.addSeparator()
        rem_act = QAction("Remove from Crate\tDel", menu)
        rem_act.setIcon(ui_icon("list-remove", QStyle.StandardPixmap.SP_TrashIcon))
        rem_act.triggered.connect(self.remove_selected)
        menu.addAction(rem_act)

        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _on_item_double_clicked(self, item: QTreeWidgetItem, _column: int):
        trk = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(trk, Track):
            self.play_requested.emit(trk)

    def _refresh_summary(self):
        trks = self.tracks()
        has_items = len(trks) > 0
        self.copy_crate_act.setEnabled(has_items)
        self.move_crate_act.setEnabled(has_items)
        self.save_pl_act.setEnabled(has_items)
        self.upd_pl_act.setEnabled(has_items)
        self.show_in_main_act.setEnabled(has_items)
        if not trks:
            self.summary_label.setText("Crate is empty.")
            return
        tot_dur = format_total_duration(sum(t.duration for t in trks))
        tot_size = format_size(sum(t.size for t in trks))
        self.summary_label.setText(f"<b>{len(trks)}</b> songs  ·  {tot_dur}  ·  {tot_size}")

