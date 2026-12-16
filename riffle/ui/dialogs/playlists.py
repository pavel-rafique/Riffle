"""Playlist creation, playlist path editor, and Spotify import dialogs."""

from __future__ import annotations

import html
import re

from PyQt6.QtCore import (
    QSettings,
    QThread,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush,
    QColor,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from pathlib import Path
from riffle.playlist import (
    analyze_playlist_sync,
    analyze_playlist_update,
    append_to_playlist,
    build_synced_playlist_lines,
    create_playlist,
    detect_playlist_settings,
    format_track_path,
    inspect_playlist_entries,
    rewrite_playlist_lines,
    save_rewritten_playlist,
    sync_playlist,
)
from riffle.scanner import Track
from riffle.spotify import (
    MatchResult,
    SpotifyPlaylistResult,
    export_missing_tracks,
    fetch_spotify_playlist,
    match_spotify_tracks_to_library,
    parse_spotify_csv,
)
from riffle.ui.common import ui_icon
from typing import Optional


class PlaylistDialog(QDialog):
    """Handles both creating a new playlist and updating an existing .m3u/.m3u8."""

    EMPTY_PREFIX_LABEL = "Leave EMPTY for relative path"
    file_overwritten = pyqtSignal(object, bytes, bytes)  # (Path, before_bytes, after_bytes)

    def __init__(
        self,
        mode: str,  # "create" or "update"
        selected_tracks: list[Track],
        all_tracks: list[Track],
        library_root: str,
        settings: QSettings,
        parent=None,
        loaded_playlist_path: Optional[Path] = None,
        default_update_action: str = "append",  # "sync" or "append"
    ):
        super().__init__(parent)
        self.mode = mode
        self.selected_tracks = selected_tracks
        self.all_tracks = all_tracks
        self.library_root = Path(library_root).resolve() if library_root else Path.home()
        self.settings = settings
        self.loaded_playlist_path: Optional[Path] = loaded_playlist_path
        self.default_update_action = default_update_action
        self.target_playlist_path: Optional[Path] = None

        self.setWindowTitle(
            "Create Playlist (.m3u / .m3u8)"
            if mode == "create"
            else "Update Existing Playlist (.m3u / .m3u8)"
        )
        self.setMinimumWidth(650)

        layout = QVBoxLayout(self)

        file_group = QGroupBox(
            "1. Target Playlist File (Choose or type path)"
            if mode == "create"
            else "1. Choose Existing Playlist to Update"
        )
        fg_layout = QVBoxLayout(file_group)
        row = QHBoxLayout()
        self.target_edit = QLineEdit()
        self.target_edit.setPlaceholderText(
            "Choose or type where to save .m3u8 / .m3u..."
            if mode == "create"
            else "Select or enter an existing .m3u or .m3u8 file..."
        )
        self.target_edit.textChanged.connect(self._on_target_text_changed)
        pick_btn = QPushButton(
            "Choose Save File..." if mode == "create" else "Browse Playlist..."
        )
        pick_btn.setIcon(ui_icon("document-open", QStyle.StandardPixmap.SP_DialogOpenButton))
        pick_btn.clicked.connect(self._pick_playlist_file)
        row.addWidget(self.target_edit, 1)
        row.addWidget(pick_btn)
        fg_layout.addLayout(row)

        if self.mode == "update":
            upd_mode_row = QHBoxLayout()
            upd_mode_row.addWidget(QLabel("Update Mode:"))
            self.upd_sync_rb = QRadioButton(
                "Sync Full List (adds, removals & order)"
            )
            self.upd_append_rb = QRadioButton(
                "Append New Songs Only"
            )
            if self.default_update_action == "sync":
                self.upd_sync_rb.setChecked(True)
            else:
                self.upd_append_rb.setChecked(True)
            self.upd_mode_group = QButtonGroup(self)
            self.upd_mode_group.addButton(self.upd_sync_rb, 0)
            self.upd_mode_group.addButton(self.upd_append_rb, 1)
            self.upd_mode_group.idToggled.connect(
                lambda _id, checked: checked and self._refresh_preview()
            )
            upd_mode_row.addWidget(self.upd_sync_rb)
            upd_mode_row.addWidget(self.upd_append_rb)
            upd_mode_row.addStretch()
            fg_layout.addLayout(upd_mode_row)

            self.preserve_existing_cb = QCheckBox(
                "Keep existing paths for songs already in playlist (apply prefix to new songs only)"
            )
            self.preserve_existing_cb.setChecked(True)
            self.preserve_existing_cb.stateChanged.connect(self._refresh_preview)
            self.preserve_existing_cb.setVisible(self.upd_sync_rb.isChecked())
            self.upd_sync_rb.toggled.connect(self.preserve_existing_cb.setVisible)
            fg_layout.addWidget(self.preserve_existing_cb)

            self.diff_label = QLabel("Select a playlist file to inspect changes.")
            self.diff_label.setWordWrap(True)
            fg_layout.addWidget(self.diff_label)
        layout.addWidget(file_group)

        path_group = QGroupBox("2. Path Format Configuration")
        pg_layout = QGridLayout(path_group)

        pg_layout.addWidget(QLabel("Custom Path Prefix:"), 0, 0)
        prefix_row = QHBoxLayout()
        prefix_row.setContentsMargins(0, 0, 0, 0)
        prefix_row.setSpacing(4)
        self.prefix_combo = QComboBox()
        self.prefix_combo.setEditable(True)
        self.prefix_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.prefix_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.prefix_combo.lineEdit().setPlaceholderText(
            "Leave EMPTY for relative path — or e.g. /storage/9C33-6BBD/Music  or  A:\\Music"
        )
        self._reload_prefix_combo()
        self.prefix_combo.activated.connect(self._on_prefix_activated)
        self.prefix_combo.currentTextChanged.connect(self._refresh_preview)

        self.save_prefix_btn = QPushButton("Save")
        self.save_prefix_btn.setToolTip("Save this custom path prefix to the dropdown list")
        self.save_prefix_btn.clicked.connect(self._save_current_prefix)
        self.del_prefix_btn = QPushButton("Remove")
        self.del_prefix_btn.setToolTip("Remove this prefix from the saved dropdown list")
        self.del_prefix_btn.clicked.connect(self._remove_current_prefix)

        prefix_row.addWidget(self.prefix_combo, 1)
        prefix_row.addWidget(self.save_prefix_btn)
        prefix_row.addWidget(self.del_prefix_btn)
        pg_layout.addLayout(prefix_row, 0, 1)

        pg_layout.addWidget(QLabel("Path Separator:"), 1, 0)
        sep_box = QWidget()
        sep_row = QHBoxLayout(sep_box)
        sep_row.setContentsMargins(0, 0, 0, 0)
        sep_row.setSpacing(14)
        self.sep_auto_rb = QRadioButton("Auto (from prefix)")
        self.sep_fwd_rb = QRadioButton("Forward Slash (/)")
        self.sep_back_rb = QRadioButton("Backslash (\\)")
        self.sep_auto_rb.setChecked(True)
        self.sep_group = QButtonGroup(self)
        self.sep_group.addButton(self.sep_auto_rb, 0)
        self.sep_group.addButton(self.sep_fwd_rb, 1)
        self.sep_group.addButton(self.sep_back_rb, 2)
        self.sep_group.idToggled.connect(
            lambda _btn_id, checked: checked and self._refresh_preview()
        )
        sep_row.addWidget(self.sep_auto_rb)
        sep_row.addWidget(self.sep_fwd_rb)
        sep_row.addWidget(self.sep_back_rb)
        sep_row.addStretch()
        pg_layout.addWidget(sep_box, 1, 1)

        self.extinf_cb = QCheckBox("Include #EXTM3U / #EXTINF metadata headers")
        self.extinf_cb.setChecked(True)
        self.extinf_cb.stateChanged.connect(self._refresh_preview)
        pg_layout.addWidget(self.extinf_cb, 2, 0, 1, 2)

        self.crlf_cb = QCheckBox("Use Windows line endings (CRLF)")
        self.crlf_cb.setChecked(False)
        self.crlf_cb.stateChanged.connect(self._refresh_preview)
        pg_layout.addWidget(self.crlf_cb, 3, 0, 1, 2)

        self.rel_to_file_cb = QCheckBox(
            "When prefix is empty, make paths relative to the saved playlist folder "
            "(unchecked = relative to music library root)"
        )
        self.rel_to_file_cb.setChecked(False)
        self.rel_to_file_cb.toggled.connect(self._on_rel_to_file_toggled)
        pg_layout.addWidget(self.rel_to_file_cb, 4, 0, 1, 2)

        layout.addWidget(path_group)

        layout.addWidget(QLabel("Live Path Preview (first 3 tracks):"))
        self.preview_box = QPlainTextEdit()
        self.preview_box.setReadOnly(True)
        self.preview_box.setMaximumHeight(115)
        layout.addWidget(self.preview_box)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        action_text = (
            f"Save Playlist ({len(selected_tracks)} songs)..."
            if mode == "create"
            else "Append New Songs"
        )
        self.action_btn = QPushButton(action_text)
        self.action_btn.setIcon(
            ui_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton)
        )
        self.action_btn.clicked.connect(self._execute)
        if mode == "update":
            self.action_btn.setEnabled(False)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.action_btn)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

        self._restore_saved_options()
        self._refresh_preview()

    def _set_separator_mode(self, sep: str):
        if sep == "/":
            self.sep_fwd_rb.setChecked(True)
        elif sep == "\\":
            self.sep_back_rb.setChecked(True)
        else:
            self.sep_auto_rb.setChecked(True)

    def _is_sync_update_mode(self) -> bool:
        return self.mode == "update" and hasattr(self, "upd_sync_rb") and self.upd_sync_rb.isChecked()

    def _on_rel_to_file_toggled(self, checked: bool):
        self.settings.setValue("pl_last_rel_to_file", checked)
        self._refresh_preview()

    def _apply_detected_playlist_settings(self, playlist_path: Path):
        detected = detect_playlist_settings(playlist_path, self.all_tracks)
        self.prefix_combo.setCurrentText(detected["prefix"])
        self._set_separator_mode(detected["separator"])
        self.crlf_cb.setChecked(detected["use_crlf"])
        self.extinf_cb.setChecked(detected["use_extinf"])
        if detected.get("relative_to_file", False):
            self.rel_to_file_cb.setChecked(True)

    def _restore_saved_options(self):
        widgets_to_block = (
            self.prefix_combo,
            self.sep_group,
            self.extinf_cb,
            self.crlf_cb,
            self.rel_to_file_cb,
            self.target_edit,
        )
        for w in widgets_to_block:
            w.blockSignals(True)
        try:
            saved_prefix = self.settings.value("pl_last_prefix", "", type=str)
            self.prefix_combo.setCurrentText(saved_prefix)
            self._set_separator_mode(
                self.settings.value("pl_last_sep_mode", "auto", type=str)
            )
            self.extinf_cb.setChecked(
                self.settings.value("pl_last_extinf", True, type=bool)
            )
            self.crlf_cb.setChecked(
                self.settings.value("pl_last_crlf", False, type=bool)
            )
            self.rel_to_file_cb.setChecked(
                self.settings.value("pl_last_rel_to_file", False, type=bool)
            )

            if self.mode == "create":
                if self.loaded_playlist_path is not None and self.loaded_playlist_path.is_file():
                    try:
                        self._apply_detected_playlist_settings(self.loaded_playlist_path)
                    except Exception:
                        pass
                last_create = self.settings.value("pl_last_create_path", "", type=str)
                if last_create:
                    p = Path(last_create).expanduser()
                    self.target_playlist_path = p
                    self.target_edit.setText(str(p))
            else:
                cand_update: Optional[Path] = None
                if self.loaded_playlist_path is not None and self.loaded_playlist_path.is_file():
                    cand_update = self.loaded_playlist_path
                else:
                    last_update = self.settings.value("pl_last_update_path", "", type=str)
                    if last_update:
                        p = Path(last_update).expanduser()
                        if p.is_file():
                            cand_update = p
                if cand_update is not None:
                    self.target_playlist_path = cand_update
                    self.target_edit.setText(str(cand_update))
                    try:
                        self._apply_detected_playlist_settings(cand_update)
                    except Exception:
                        pass
        finally:
            for w in widgets_to_block:
                w.blockSignals(False)

    def _save_dialog_preferences(self, target_path: Path):
        prefix = self._current_prefix()
        self._remember_prefix(prefix)
        self.settings.setValue("pl_last_prefix", prefix)
        self.settings.setValue("pl_last_sep_mode", self._separator_mode())
        self.settings.setValue("pl_last_extinf", self.extinf_cb.isChecked())
        self.settings.setValue("pl_last_crlf", self.crlf_cb.isChecked())
        self.settings.setValue("pl_last_rel_to_file", self.rel_to_file_cb.isChecked())
        self.settings.setValue("last_playlist_dir", str(target_path.parent))
        if self.mode == "create":
            self.settings.setValue("pl_last_create_path", str(target_path))
        else:
            self.settings.setValue("pl_last_update_path", str(target_path))

    def _on_target_text_changed(self, text: str):
        raw = text.strip()
        if not raw:
            self.target_playlist_path = None
            self._refresh_preview()
            return
        cand = Path(raw).expanduser()
        if self.mode == "create" and cand.suffix.lower() not in {".m3u", ".m3u8"}:
            cand = cand.with_suffix(".m3u8")
        prev_target = self.target_playlist_path
        self.target_playlist_path = cand
        if self.mode == "update" and cand.is_file() and cand != prev_target:
            widgets_to_block = (
                self.prefix_combo,
                self.sep_group,
                self.extinf_cb,
                self.crlf_cb,
                self.rel_to_file_cb,
            )
            for w in widgets_to_block:
                w.blockSignals(True)
            try:
                self._apply_detected_playlist_settings(cand)
            except Exception:
                pass
            finally:
                for w in widgets_to_block:
                    w.blockSignals(False)
        self._refresh_preview()

    def _separator_mode(self) -> str:
        checked_id = self.sep_group.checkedId()
        if checked_id == 1:
            return "/"
        if checked_id == 2:
            return "\\"
        return "auto"

    def _load_saved_prefixes(self) -> list[str]:
        raw = self.settings.value("recent_prefixes", None)
        items: list[str] = []
        if isinstance(raw, list):
            items = [str(x).strip() for x in raw if str(x).strip()]
        elif isinstance(raw, str) and raw.strip():
            items = [raw.strip()]
        # Deduplicate while preserving order
        seen: set[str] = set()
        uniq: list[str] = []
        for p in items:
            if p not in seen:
                seen.add(p)
                uniq.append(p)
        return uniq

    def _current_prefix(self) -> str:
        txt = self.prefix_combo.currentText()
        if txt.strip() == self.EMPTY_PREFIX_LABEL:
            return ""
        return txt

    def _on_prefix_activated(self, idx: int):
        if idx == 0:
            self.prefix_combo.setCurrentText("")

    def _reload_prefix_combo(self, keep_text: Optional[str] = None):
        cur = keep_text if keep_text is not None else self._current_prefix()
        self.prefix_combo.blockSignals(True)
        self.prefix_combo.clear()
        self.prefix_combo.addItem(self.EMPTY_PREFIX_LABEL, "")
        for p in self._load_saved_prefixes():
            self.prefix_combo.addItem(p, p)
        self.prefix_combo.setCurrentText(cur)
        self.prefix_combo.blockSignals(False)

    def _save_current_prefix(self):
        prefix = self._current_prefix().strip()
        if not prefix:
            return
        self._remember_prefix(prefix)

    def _remove_current_prefix(self):
        prefix = self._current_prefix().strip()
        if not prefix:
            return
        recent = self._load_saved_prefixes()
        if prefix in recent:
            recent.remove(prefix)
            self.settings.setValue("recent_prefixes", recent)
            self.settings.sync()
            self._reload_prefix_combo(keep_text="")
            self._refresh_preview()

    def _remember_prefix(self, prefix: str):
        prefix = prefix.strip()
        if not prefix:
            return
        recent = self._load_saved_prefixes()
        if prefix in recent:
            recent.remove(prefix)
        recent.insert(0, prefix)
        self.settings.setValue("recent_prefixes", recent[:100])
        self.settings.sync()
        self._reload_prefix_combo(keep_text=prefix)

    def _pick_playlist_file(self):
        last_dir = self.settings.value("last_playlist_dir", str(Path.home()), type=str)
        if self.mode == "create":
            start_target = (
                str(self.target_playlist_path)
                if self.target_playlist_path is not None
                else str(Path(last_dir) / "playlist.m3u8")
            )
            path_str, _ = QFileDialog.getSaveFileName(
                self,
                "Save Playlist As",
                start_target,
                "M3U8 Playlist (*.m3u8);;M3U Playlist (*.m3u)",
            )
            if not path_str:
                return
            playlist_path = Path(path_str)
            if playlist_path.suffix.lower() not in {".m3u", ".m3u8"}:
                playlist_path = playlist_path.with_suffix(".m3u8")
            self.target_playlist_path = playlist_path
            self.target_edit.blockSignals(True)
            self.target_edit.setText(str(playlist_path))
            self.target_edit.blockSignals(False)
            self.settings.setValue("last_playlist_dir", str(playlist_path.parent))
            self.settings.setValue("pl_last_create_path", str(playlist_path))
            self._refresh_preview()
            return

        start_open = (
            str(self.target_playlist_path)
            if (self.target_playlist_path and self.target_playlist_path.exists())
            else last_dir
        )
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Select Existing Playlist",
            start_open,
            "Playlists (*.m3u8 *.m3u);;All Files (*)",
        )
        if not path_str:
            return

        playlist_path = Path(path_str)
        self.target_playlist_path = playlist_path
        self.target_edit.blockSignals(True)
        self.target_edit.setText(str(playlist_path))
        self.target_edit.blockSignals(False)
        self.settings.setValue("last_playlist_dir", str(playlist_path.parent))
        self.settings.setValue("pl_last_update_path", str(playlist_path))

        try:
            self._apply_detected_playlist_settings(playlist_path)
        except Exception as exc:
            QMessageBox.warning(self, "Read Error", f"Could not inspect playlist:\n{exc}")
            return

        self._refresh_preview()

    def _effective_rel_dir(self) -> Optional[Path]:
        if not self.rel_to_file_cb.isChecked():
            return None
        if self.target_playlist_path is not None:
            return self.target_playlist_path.parent
        last_dir = self.settings.value("last_playlist_dir", "", type=str)
        if last_dir and Path(last_dir).is_dir():
            return Path(last_dir)
        return None

    def _refresh_preview(self):
        prefix = self._current_prefix()
        sep_mode = self._separator_mode()
        rel_dir = self._effective_rel_dir()

        if (
            self._is_sync_update_mode()
            and self.target_playlist_path
            and self.target_playlist_path.is_file()
        ):
            preserve_existing = self.preserve_existing_cb.isChecked()
            full_lines = build_synced_playlist_lines(
                playlist_path=self.target_playlist_path,
                tracks=self.selected_tracks,
                custom_prefix=prefix,
                separator_mode=sep_mode,
                use_extinf=self.extinf_cb.isChecked(),
                relative_to_dir=rel_dir,
                preserve_existing_paths=preserve_existing,
            )
            # Show first 3 entries (plus newly added entry if outside top 3)
            max_lines = 7 if self.extinf_cb.isChecked() else 4
            self.preview_box.setPlainText("\n".join(full_lines[:max_lines]))
        else:
            sample_tracks = self.selected_tracks[:3]
            lines = []
            if self.extinf_cb.isChecked():
                lines.append("#EXTM3U")
            for track in sample_tracks:
                if self.extinf_cb.isChecked():
                    display = f"{track.artist} - {track.title}" if track.artist else track.title
                    lines.append(f"#EXTINF:{track.duration},{display}")
                lines.append(format_track_path(track, prefix, sep_mode, rel_dir))
            self.preview_box.setPlainText("\n".join(lines))

        if self.mode == "update":
            if not self.target_playlist_path or not self.target_playlist_path.is_file():
                self.diff_label.setText("Select an existing .m3u or .m3u8 file to inspect changes.")
                self.action_btn.setEnabled(False)
                return
            try:
                if self._is_sync_update_mode():
                    sync_info = analyze_playlist_sync(
                        playlist_path=self.target_playlist_path,
                        tracks=self.selected_tracks,
                        custom_prefix=prefix,
                        separator_mode=sep_mode,
                        use_extinf=self.extinf_cb.isChecked(),
                        use_crlf=self.crlf_cb.isChecked(),
                        relative_to_dir=rel_dir,
                        preserve_existing_paths=self.preserve_existing_cb.isChecked(),
                    )
                    details: list[str] = []
                    if sync_info["added_count"]:
                        details.append(f"<b>+{sync_info['added_count']}</b> added")
                    if sync_info["removed_count"]:
                        details.append(f"<b>-{sync_info['removed_count']}</b> removed")
                    if sync_info["reordered"]:
                        details.append("reordered")
                    if sync_info["format_changed"]:
                        details.append("path/format changed")
                    detail_str = ", ".join(details) if details else "already identical to file"
                    self.diff_label.setText(
                        f"In file: <b>{sync_info['existing_count']}</b>  →  "
                        f"Updated total: <b>{sync_info['new_total']}</b>  ({detail_str})"
                    )
                    self.action_btn.setEnabled(sync_info["has_any_change"])
                    self.action_btn.setText(
                        f"Save Updated Playlist ({sync_info['new_total']} songs)"
                    )
                else:
                    existing_n, new_tracks, dups = analyze_playlist_update(
                        self.target_playlist_path,
                        self.selected_tracks,
                        prefix,
                        sep_mode,
                        rel_dir,
                    )
                    self.diff_label.setText(
                        f"Existing songs in file: <b>{existing_n}</b>  |  "
                        f"New songs to append: <b>{len(new_tracks)}</b>  |  "
                        f"Already present (skipped): <b>{dups}</b>"
                    )
                    self.action_btn.setEnabled(len(new_tracks) > 0)
                    self.action_btn.setText(f"Append {len(new_tracks)} New Songs")
            except Exception as exc:
                self.diff_label.setText(f"Error analyzing playlist: {exc}")
                self.action_btn.setEnabled(False)

    def _execute(self):
        prefix = self._current_prefix()
        sep_mode = self._separator_mode()
        use_extinf = self.extinf_cb.isChecked()
        use_crlf = self.crlf_cb.isChecked()

        if self.mode == "create":
            if self.target_playlist_path is None:
                self._pick_playlist_file()
                if self.target_playlist_path is None:
                    return

            out_path = self.target_playlist_path
            before_bytes: Optional[bytes] = None
            if out_path.exists():
                ans = QMessageBox.question(
                    self,
                    "Overwrite Existing Playlist?",
                    f"The file already exists:\n{out_path}\n\n"
                    "Do you want to overwrite it?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if ans != QMessageBox.StandardButton.Yes:
                    return
                try:
                    before_bytes = out_path.read_bytes()
                except OSError:
                    before_bytes = None

            rel_dir = out_path.parent if self.rel_to_file_cb.isChecked() else None
            try:
                create_playlist(
                    output_path=out_path,
                    tracks=self.selected_tracks,
                    library_root=self.library_root,
                    custom_prefix=prefix,
                    separator_mode=sep_mode,
                    use_extinf=use_extinf,
                    use_crlf=use_crlf,
                    relative_to_dir=rel_dir,
                )
                if before_bytes is not None:
                    try:
                        after_bytes = out_path.read_bytes()
                        if after_bytes != before_bytes:
                            self.file_overwritten.emit(out_path, before_bytes, after_bytes)
                    except OSError:
                        pass
                self._save_dialog_preferences(out_path)
                QMessageBox.information(
                    self,
                    "Playlist Saved",
                    f"Saved {len(self.selected_tracks)} songs to:\n{out_path}",
                )
                self.accept()
            except Exception as exc:
                QMessageBox.critical(self, "Error", str(exc))
        else:
            if not self.target_playlist_path or not self.target_playlist_path.is_file():
                QMessageBox.warning(self, "Missing File", "Please choose a valid existing playlist file.")
                return
            rel_dir = (
                self.target_playlist_path.parent
                if self.rel_to_file_cb.isChecked()
                else None
            )
            before_bytes: Optional[bytes] = None
            try:
                before_bytes = self.target_playlist_path.read_bytes()
            except OSError:
                before_bytes = None

            try:
                if self._is_sync_update_mode():
                    preserve_existing = self.preserve_existing_cb.isChecked()
                    sync_info = analyze_playlist_sync(
                        playlist_path=self.target_playlist_path,
                        tracks=self.selected_tracks,
                        custom_prefix=prefix,
                        separator_mode=sep_mode,
                        use_extinf=use_extinf,
                        use_crlf=use_crlf,
                        relative_to_dir=rel_dir,
                        preserve_existing_paths=preserve_existing,
                    )
                    if not sync_info["has_any_change"]:
                        QMessageBox.information(
                            self, "Up to Date", "The playlist on disk already matches these tracks and settings."
                        )
                        return
                    sync_playlist(
                        playlist_path=self.target_playlist_path,
                        tracks=self.selected_tracks,
                        library_root=self.library_root,
                        custom_prefix=prefix,
                        separator_mode=sep_mode,
                        use_extinf=use_extinf,
                        use_crlf=use_crlf,
                        relative_to_dir=rel_dir,
                        preserve_existing_paths=preserve_existing,
                    )
                    msg_body = (
                        f"Synced {sync_info['new_total']} song(s) "
                        f"(+{sync_info['added_count']} added, -{sync_info['removed_count']} removed) in:\n"
                        f"{self.target_playlist_path}"
                    )
                else:
                    _, new_tracks, dups = analyze_playlist_update(
                        self.target_playlist_path,
                        self.selected_tracks,
                        prefix,
                        sep_mode,
                        rel_dir,
                    )
                    if not new_tracks:
                        QMessageBox.information(
                            self, "Up to Date", "All selected songs are already in this playlist."
                        )
                        return
                    append_to_playlist(
                        playlist_path=self.target_playlist_path,
                        new_tracks=new_tracks,
                        library_root=self.library_root,
                        custom_prefix=prefix,
                        separator_mode=sep_mode,
                        use_extinf=use_extinf,
                        use_crlf=use_crlf,
                        relative_to_dir=rel_dir,
                    )
                    msg_body = (
                        f"Appended {len(new_tracks)} new songs ({dups} duplicates skipped) to:\n"
                        f"{self.target_playlist_path}"
                    )

                if before_bytes is not None:
                    try:
                        after_bytes = self.target_playlist_path.read_bytes()
                        if after_bytes != before_bytes:
                            self.file_overwritten.emit(
                                self.target_playlist_path, before_bytes, after_bytes
                            )
                    except OSError:
                        pass
                self._save_dialog_preferences(self.target_playlist_path)
                QMessageBox.information(self, "Playlist Updated", msg_body)
                self.accept()
            except Exception as exc:
                QMessageBox.critical(self, "Error", str(exc))


class PlaylistPathEditorDialog(QDialog):
    """Standalone editor to rewrite base path prefixes, slashes, and EOL in .m3u/.m3u8 files."""

    EMPTY_OLD_PREFIX_LABEL = "Leave EMPTY to prepend New Prefix"
    EMPTY_NEW_PREFIX_LABEL = "Leave EMPTY to strip to relative path"

    file_overwritten = pyqtSignal(object, bytes, bytes)  # (Path, before_bytes, after_bytes)

    def __init__(self, settings: QSettings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.source_path: Optional[Path] = None
        self._loaded_lines: list[str] = []
        self._loaded_use_crlf: bool = False

        self.setWindowTitle("Edit Playlist Paths (.m3u / .m3u8)")
        self.setMinimumWidth(680)

        layout = QVBoxLayout(self)

        file_group = QGroupBox("1. Playlist File")
        fg_layout = QVBoxLayout(file_group)
        file_row = QHBoxLayout()
        self.target_edit = QLineEdit()
        self.target_edit.setPlaceholderText("Select or type an existing .m3u or .m3u8 file...")
        self.target_edit.textChanged.connect(self._on_path_text_changed)
        browse_btn = QPushButton("Browse Playlist...")
        browse_btn.setAutoDefault(False)
        browse_btn.setIcon(ui_icon("document-open", QStyle.StandardPixmap.SP_DialogOpenButton))
        browse_btn.clicked.connect(self._pick_playlist_file)
        file_row.addWidget(self.target_edit, 1)
        file_row.addWidget(browse_btn)
        fg_layout.addLayout(file_row)

        self.info_label = QLabel("Choose a playlist file to inspect and rewrite its track paths.")
        fg_layout.addWidget(self.info_label)
        layout.addWidget(file_group)

        rules_group = QGroupBox("2. Path Rewrite Rules")
        rg_layout = QGridLayout(rules_group)

        rg_layout.addWidget(QLabel("Old Prefix to Replace:"), 0, 0)
        old_prefix_row = QHBoxLayout()
        old_prefix_row.setContentsMargins(0, 0, 0, 0)
        old_prefix_row.setSpacing(4)
        self.old_prefix_combo = QComboBox()
        self.old_prefix_combo.setEditable(True)
        self.old_prefix_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.old_prefix_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.old_prefix_edit = self.old_prefix_combo.lineEdit()
        self.old_prefix_edit.setClearButtonEnabled(True)
        self.old_prefix_edit.setPlaceholderText(
            "Auto-detected common prefix (leave empty to prepend New Prefix)"
        )
        self.old_prefix_combo.activated.connect(self._on_old_prefix_activated)
        self.old_prefix_combo.currentTextChanged.connect(self._refresh_preview)

        self.save_old_prefix_btn = QPushButton("Save")
        self.save_old_prefix_btn.setAutoDefault(False)
        self.save_old_prefix_btn.setToolTip("Save this prefix to the dropdown list")
        self.save_old_prefix_btn.clicked.connect(self._save_old_prefix)
        self.del_old_prefix_btn = QPushButton("Remove")
        self.del_old_prefix_btn.setAutoDefault(False)
        self.del_old_prefix_btn.setToolTip("Remove this prefix from the saved dropdown list")
        self.del_old_prefix_btn.clicked.connect(self._remove_old_prefix)

        old_prefix_row.addWidget(self.old_prefix_combo, 1)
        old_prefix_row.addWidget(self.save_old_prefix_btn)
        old_prefix_row.addWidget(self.del_old_prefix_btn)
        rg_layout.addLayout(old_prefix_row, 0, 1, 1, 2)

        rg_layout.addWidget(QLabel("New Prefix:"), 1, 0)
        new_prefix_row = QHBoxLayout()
        new_prefix_row.setContentsMargins(0, 0, 0, 0)
        new_prefix_row.setSpacing(4)
        self.new_prefix_combo = QComboBox()
        self.new_prefix_combo.setEditable(True)
        self.new_prefix_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.new_prefix_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.new_prefix_combo.lineEdit().setClearButtonEnabled(True)
        self.new_prefix_combo.lineEdit().setPlaceholderText(
            "Leave EMPTY to strip to relative — or e.g. /storage/9C33-6BBD/Music"
        )
        self.new_prefix_combo.activated.connect(self._on_new_prefix_activated)
        self.new_prefix_combo.currentTextChanged.connect(self._refresh_preview)

        pick_dir_btn = QPushButton()
        pick_dir_btn.setAutoDefault(False)
        pick_dir_btn.setIcon(ui_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon))
        pick_dir_btn.setToolTip("Browse Folder...")
        pick_dir_btn.setFixedWidth(30)
        pick_dir_btn.clicked.connect(self._pick_new_prefix_folder)

        self.save_new_prefix_btn = QPushButton("Save")
        self.save_new_prefix_btn.setAutoDefault(False)
        self.save_new_prefix_btn.setToolTip("Save this prefix to the dropdown list")
        self.save_new_prefix_btn.clicked.connect(self._save_new_prefix)
        self.del_new_prefix_btn = QPushButton("Remove")
        self.del_new_prefix_btn.setAutoDefault(False)
        self.del_new_prefix_btn.setToolTip("Remove this prefix from the saved dropdown list")
        self.del_new_prefix_btn.clicked.connect(self._remove_new_prefix)

        new_prefix_row.addWidget(self.new_prefix_combo, 1)
        new_prefix_row.addWidget(pick_dir_btn)
        new_prefix_row.addWidget(self.save_new_prefix_btn)
        new_prefix_row.addWidget(self.del_new_prefix_btn)
        rg_layout.addLayout(new_prefix_row, 1, 1, 1, 2)

        self._reload_prefix_combos(
            keep_old=self.settings.value("pl_edit_last_old_prefix", "", type=str),
            keep_new=self.settings.value("pl_edit_last_new_prefix", "", type=str),
        )

        rg_layout.addWidget(QLabel("Path Separator:"), 2, 0)
        sep_box = QWidget()
        sep_row = QHBoxLayout(sep_box)
        sep_row.setContentsMargins(0, 0, 0, 0)
        sep_row.setSpacing(14)
        self.sep_auto_rb = QRadioButton("Auto (keep / from new prefix)")
        self.sep_fwd_rb = QRadioButton("Forward Slash (/)")
        self.sep_back_rb = QRadioButton("Backslash (\\)")
        self.sep_auto_rb.setChecked(True)
        self.sep_group = QButtonGroup(self)
        self.sep_group.addButton(self.sep_auto_rb, 0)
        self.sep_group.addButton(self.sep_fwd_rb, 1)
        self.sep_group.addButton(self.sep_back_rb, 2)
        self.sep_group.idToggled.connect(
            lambda _btn_id, checked: checked and self._refresh_preview()
        )
        sep_row.addWidget(self.sep_auto_rb)
        sep_row.addWidget(self.sep_fwd_rb)
        sep_row.addWidget(self.sep_back_rb)
        sep_row.addStretch()
        rg_layout.addWidget(sep_box, 2, 1, 1, 2)

        self.case_cb = QCheckBox("Ignore case when matching old prefix")
        self.case_cb.setChecked(False)
        self.case_cb.stateChanged.connect(self._refresh_preview)
        rg_layout.addWidget(self.case_cb, 3, 0, 1, 3)

        self.crlf_cb = QCheckBox("Use Windows line endings (CRLF)")
        self.crlf_cb.setChecked(False)
        self.crlf_cb.stateChanged.connect(self._refresh_preview)
        rg_layout.addWidget(self.crlf_cb, 4, 0, 1, 3)

        layout.addWidget(rules_group)

        self.preview_stats_label = QLabel("Live Preview (Before → After):")
        layout.addWidget(self.preview_stats_label)
        self.preview_box = QPlainTextEdit()
        self.preview_box.setReadOnly(True)
        self.preview_box.setMinimumHeight(140)
        self.preview_box.setMaximumHeight(190)
        layout.addWidget(self.preview_box)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.save_btn = QPushButton("Save (Overwrite)")
        self.save_btn.setAutoDefault(False)
        self.save_btn.setIcon(ui_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton))
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._save_in_place)

        self.save_as_btn = QPushButton("Save As...")
        self.save_as_btn.setAutoDefault(False)
        self.save_as_btn.setIcon(
            ui_icon("document-save-as", QStyle.StandardPixmap.SP_DialogSaveButton)
        )
        self.save_as_btn.setEnabled(False)
        self.save_as_btn.clicked.connect(self._save_as)

        close_btn = QPushButton("Close")
        close_btn.setAutoDefault(False)
        close_btn.clicked.connect(self.reject)

        btn_row.addWidget(self.save_btn)
        btn_row.addWidget(self.save_as_btn)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        last_edit = self.settings.value("pl_last_edit_path", "", type=str)
        if last_edit:
            cand = Path(last_edit).expanduser()
            if cand.is_file():
                self.load_playlist(cand)

    def _separator_mode(self) -> str:
        checked_id = self.sep_group.checkedId()
        if checked_id == 1:
            return "/"
        if checked_id == 2:
            return "\\"
        return "auto"

    def _load_saved_prefixes(self) -> list[str]:
        raw = self.settings.value("recent_prefixes", None)
        items: list[str] = []
        if isinstance(raw, list):
            items = [str(x).strip() for x in raw if str(x).strip()]
        elif isinstance(raw, str) and raw.strip():
            items = [raw.strip()]
        seen: set[str] = set()
        uniq: list[str] = []
        for p in items:
            if p not in seen:
                seen.add(p)
                uniq.append(p)
        return uniq

    def _current_old_prefix(self) -> str:
        txt = self.old_prefix_combo.currentText()
        if txt.strip() == self.EMPTY_OLD_PREFIX_LABEL:
            return ""
        return txt

    def _current_new_prefix(self) -> str:
        txt = self.new_prefix_combo.currentText()
        if txt.strip() == self.EMPTY_NEW_PREFIX_LABEL:
            return ""
        return txt

    def _on_old_prefix_activated(self, idx: int):
        if idx == 0:
            self.old_prefix_combo.setCurrentText("")

    def _on_new_prefix_activated(self, idx: int):
        if idx == 0:
            self.new_prefix_combo.setCurrentText("")

    def _reload_prefix_combos(
        self,
        keep_old: Optional[str] = None,
        keep_new: Optional[str] = None,
    ):
        cur_old = keep_old if keep_old is not None else self._current_old_prefix()
        cur_new = keep_new if keep_new is not None else self._current_new_prefix()
        recent = self._load_saved_prefixes()

        self.old_prefix_combo.blockSignals(True)
        self.old_prefix_combo.clear()
        self.old_prefix_combo.addItem(self.EMPTY_OLD_PREFIX_LABEL, "")
        for p in recent:
            self.old_prefix_combo.addItem(p, p)
        self.old_prefix_combo.setCurrentText(cur_old)
        self.old_prefix_combo.blockSignals(False)

        self.new_prefix_combo.blockSignals(True)
        self.new_prefix_combo.clear()
        self.new_prefix_combo.addItem(self.EMPTY_NEW_PREFIX_LABEL, "")
        for p in recent:
            self.new_prefix_combo.addItem(p, p)
        self.new_prefix_combo.setCurrentText(cur_new)
        self.new_prefix_combo.blockSignals(False)

    def _save_old_prefix(self):
        prefix = self._current_old_prefix().strip()
        if not prefix:
            return
        self._remember_prefix(prefix)

    def _remove_old_prefix(self):
        prefix = self._current_old_prefix().strip()
        if not prefix:
            return
        recent = self._load_saved_prefixes()
        if prefix in recent:
            recent.remove(prefix)
            self.settings.setValue("recent_prefixes", recent)
            self.settings.sync()
            self._reload_prefix_combos(keep_old="")
            self._refresh_preview()

    def _save_new_prefix(self):
        prefix = self._current_new_prefix().strip()
        if not prefix:
            return
        self._remember_prefix(prefix)

    def _remove_new_prefix(self):
        prefix = self._current_new_prefix().strip()
        if not prefix:
            return
        recent = self._load_saved_prefixes()
        if prefix in recent:
            recent.remove(prefix)
            self.settings.setValue("recent_prefixes", recent)
            self.settings.sync()
            self._reload_prefix_combos(keep_new="")
            self._refresh_preview()

    def _remember_prefix(self, prefix: str):
        prefix = prefix.strip()
        if not prefix:
            return
        recent = self._load_saved_prefixes()
        if prefix in recent:
            recent.remove(prefix)
        recent.insert(0, prefix)
        self.settings.setValue("recent_prefixes", recent[:100])
        self.settings.sync()
        self._reload_prefix_combos()

    def _on_path_text_changed(self, text: str):
        raw = text.strip()
        if not raw:
            self.source_path = None
            self._loaded_lines = []
            self._refresh_preview()
            return
        cand = Path(raw).expanduser()
        if cand.is_file() and cand.suffix.lower() in {".m3u", ".m3u8"}:
            self.load_playlist(cand, update_text=False)
        else:
            self.source_path = None
            self._loaded_lines = []
            self.info_label.setText("Enter or browse to an existing .m3u or .m3u8 file.")
            self._refresh_preview()

    def _pick_playlist_file(self):
        last_dir = self.settings.value("last_playlist_dir", str(Path.home()), type=str)
        start_open = (
            str(self.source_path)
            if (self.source_path and self.source_path.exists())
            else last_dir
        )
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Select Playlist to Edit",
            start_open,
            "Playlists (*.m3u8 *.m3u);;All Files (*)",
        )
        if not path_str:
            return
        self.load_playlist(Path(path_str))

    def _pick_new_prefix_folder(self):
        start_dir = self._current_new_prefix().strip()
        if not start_dir or not Path(start_dir).is_dir():
            start_dir = str(self.source_path.parent) if self.source_path else str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "Choose New Base Folder", start_dir)
        if chosen:
            self.new_prefix_combo.setCurrentText(chosen)

    def load_playlist(self, playlist_path: Path, update_text: bool = True):
        try:
            info = inspect_playlist_entries(playlist_path)
            raw_bytes = playlist_path.read_bytes()
            self._loaded_lines = raw_bytes.decode("utf-8-sig", errors="replace").splitlines()
        except Exception as exc:
            QMessageBox.warning(self, "Read Error", f"Could not inspect playlist:\n{exc}")
            return

        self.source_path = playlist_path
        if update_text:
            self.target_edit.blockSignals(True)
            self.target_edit.setText(str(playlist_path))
            self.target_edit.blockSignals(False)

        self.settings.setValue("last_playlist_dir", str(playlist_path.parent))
        self.settings.setValue("pl_last_edit_path", str(playlist_path))

        self.old_prefix_combo.blockSignals(True)
        self.old_prefix_combo.setCurrentText(info["common_prefix"])
        self.old_prefix_combo.blockSignals(False)

        self._loaded_use_crlf = info["use_crlf"]
        self.crlf_cb.blockSignals(True)
        self.crlf_cb.setChecked(info["use_crlf"])
        self.crlf_cb.blockSignals(False)
        self.sep_auto_rb.setChecked(True)

        common_disp = info["common_prefix"] or "(none / relative)"
        self.info_label.setText(
            f"Loaded <b>{info['entry_count']}</b> entries  |  "
            f"Detected common prefix: <code>{html.escape(common_disp)}</code>"
        )
        self._refresh_preview()

    def _refresh_preview(self):
        has_file = self.source_path is not None and self.source_path.is_file()
        self.save_as_btn.setEnabled(has_file)

        if not has_file:
            self.save_btn.setEnabled(False)
            self.preview_stats_label.setText("Live Preview (Before → After):")
            self.preview_box.setPlainText("")
            return

        _, stats = rewrite_playlist_lines(
            self._loaded_lines,
            old_prefix=self._current_old_prefix(),
            new_prefix=self._current_new_prefix(),
            separator_mode=self._separator_mode(),
            case_insensitive=self.case_cb.isChecked(),
        )
        eol_changed = self.crlf_cb.isChecked() != self._loaded_use_crlf
        self.save_btn.setEnabled(stats["changed"] > 0 or eol_changed)
        self.preview_stats_label.setText(
            f"Live Preview (Before → After) — Entries: <b>{stats['total']}</b>  |  "
            f"Updated: <b>{stats['changed']}</b>  |  Unchanged: <b>{stats['unchanged']}</b>"
        )
        preview_lines = []
        for old_e, new_e, _changed in stats["samples"]:
            preview_lines.append(f"OLD: {old_e}")
            preview_lines.append(f"NEW: {new_e}")
            preview_lines.append("")
        self.preview_box.setPlainText("\n".join(preview_lines).rstrip())

    def _write_to_dest(self, dest_path: Path):
        if self.source_path is None:
            return
        old_prefix = self._current_old_prefix()
        new_prefix = self._current_new_prefix()
        before_bytes: Optional[bytes] = None
        if dest_path == self.source_path and dest_path.is_file():
            try:
                before_bytes = dest_path.read_bytes()
            except OSError:
                before_bytes = None
        try:
            stats = save_rewritten_playlist(
                source_path=self.source_path,
                dest_path=dest_path,
                old_prefix=old_prefix,
                new_prefix=new_prefix,
                separator_mode=self._separator_mode(),
                use_crlf=self.crlf_cb.isChecked(),
                case_insensitive=self.case_cb.isChecked(),
            )
            if before_bytes is not None:
                try:
                    after_bytes = dest_path.read_bytes()
                    if after_bytes != before_bytes:
                        self.file_overwritten.emit(dest_path, before_bytes, after_bytes)
                except OSError:
                    pass
            self._remember_prefix(old_prefix)
            self._remember_prefix(new_prefix)
            self.settings.setValue("pl_edit_last_old_prefix", old_prefix.strip())
            self.settings.setValue("pl_edit_last_new_prefix", new_prefix.strip())
            self.settings.setValue("last_playlist_dir", str(dest_path.parent))
            self.settings.setValue("pl_last_edit_path", str(dest_path))
            QMessageBox.information(
                self,
                "Playlist Saved",
                f"Updated {stats['changed']} of {stats['total']} entries "
                f"({stats['unchanged']} unchanged) in:\n{dest_path}",
            )
            self.load_playlist(dest_path)
        except Exception as exc:
            QMessageBox.critical(self, "Save Error", str(exc))

    def _save_in_place(self):
        if self.source_path is None:
            return
        self._write_to_dest(self.source_path)

    def _save_as(self):
        if self.source_path is None:
            return
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Save Edited Playlist As",
            str(self.source_path),
            "M3U8 Playlist (*.m3u8);;M3U Playlist (*.m3u)",
        )
        if not path_str:
            return
        dest_path = Path(path_str)
        if dest_path.suffix.lower() not in {".m3u", ".m3u8"}:
            dest_path = dest_path.with_suffix(self.source_path.suffix or ".m3u8")
        self._write_to_dest(dest_path)


class SpotifyFetchWorker(QThread):
    finished_ok = pyqtSignal(object, list)  # (SpotifyPlaylistResult, list[MatchResult])
    failed = pyqtSignal(str)

    def __init__(
        self,
        url_or_uri: str,
        library_tracks: list[Track],
        client_id: str = "",
        client_secret: str = "",
    ):
        super().__init__()
        self.url_or_uri = url_or_uri
        self.library_tracks = library_tracks
        self.client_id = client_id
        self.client_secret = client_secret

    def run(self):
        try:
            pl_res = fetch_spotify_playlist(
                self.url_or_uri,
                client_id=self.client_id,
                client_secret=self.client_secret,
            )
            matches = match_spotify_tracks_to_library(pl_res.tracks, self.library_tracks)
            self.finished_ok.emit(pl_res, matches)
        except Exception as exc:
            self.failed.emit(str(exc))


class SpotifyImportDialog(QDialog):
    """Fetch a Spotify playlist link, match against local library, and send to Crate or .m3u8."""

    def __init__(
        self,
        library_tracks: list[Track],
        settings: QSettings,
        parent=None,
    ):
        super().__init__(parent)
        self.library_tracks = library_tracks
        self.settings = settings
        self.worker: Optional[SpotifyFetchWorker] = None
        self.playlist_result: Optional[SpotifyPlaylistResult] = None
        self.match_results: list[MatchResult] = []
        self._row_combos: dict[int, QComboBox] = {}
        self.chosen_action: str = ""  # "crate" or "playlist"

        self.setWindowTitle("Import Spotify Playlist")
        self.setMinimumSize(820, 560)

        layout = QVBoxLayout(self)

        src_group = QGroupBox("1. Spotify Playlist Link")
        sg_layout = QVBoxLayout(src_group)
        url_row = QHBoxLayout()
        self.url_edit = QLineEdit()
        self.url_edit.setClearButtonEnabled(True)
        self.url_edit.setPlaceholderText(
            "Paste Spotify playlist URL (e.g. https://open.spotify.com/playlist/...)"
        )
        self.url_edit.returnPressed.connect(self._start_fetch)
        self.fetch_btn = QPushButton("Fetch & Match")
        self.fetch_btn.setAutoDefault(False)
        self.fetch_btn.setIcon(ui_icon("view-refresh", QStyle.StandardPixmap.SP_BrowserReload))
        self.fetch_btn.clicked.connect(self._start_fetch)

        self.csv_btn = QPushButton("Import CSV...")
        self.csv_btn.setAutoDefault(False)
        self.csv_btn.setIcon(ui_icon("document-open", QStyle.StandardPixmap.SP_DialogOpenButton))
        self.csv_btn.setToolTip(
            "Load an Exportify / Spotify CSV file (works for private, personalized, or >100-track playlists)"
        )
        self.csv_btn.clicked.connect(self._import_csv)

        url_row.addWidget(self.url_edit, 1)
        url_row.addWidget(self.fetch_btn)
        url_row.addWidget(self.csv_btn)
        sg_layout.addLayout(url_row)

        self.api_toggle_cb = QCheckBox(
            "Use Spotify Web API credentials (optional — needed for playlists with >100 tracks)"
        )
        saved_cid = self.settings.value("spotify_client_id", "", type=str)
        saved_csec = self.settings.value("spotify_client_secret", "", type=str)
        self.api_toggle_cb.setChecked(bool(saved_cid and saved_csec))
        sg_layout.addWidget(self.api_toggle_cb)

        self.api_box = QWidget()
        api_grid = QGridLayout(self.api_box)
        api_grid.setContentsMargins(12, 2, 0, 2)
        api_grid.addWidget(QLabel("Client ID:"), 0, 0)
        self.client_id_edit = QLineEdit(saved_cid)
        self.client_id_edit.setPlaceholderText("Spotify Developer Client ID")
        api_grid.addWidget(self.client_id_edit, 0, 1)
        api_grid.addWidget(QLabel("Client Secret:"), 0, 2)
        self.client_secret_edit = QLineEdit(saved_csec)
        self.client_secret_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.client_secret_edit.setPlaceholderText("Spotify Developer Client Secret")
        api_grid.addWidget(self.client_secret_edit, 0, 3)
        self.api_box.setVisible(self.api_toggle_cb.isChecked())
        self.api_toggle_cb.toggled.connect(self.api_box.setVisible)
        sg_layout.addWidget(self.api_box)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(False)
        sg_layout.addWidget(self.progress_bar)

        self.status_label = QLabel(
            f"Ready — will match against <b>{len(library_tracks)}</b> scanned local tracks."
            if library_tracks
            else "<b>Note:</b> No local tracks scanned — scan a music folder so Spotify tracks can be matched to real file paths."
        )
        self.status_label.setWordWrap(True)
        sg_layout.addWidget(self.status_label)
        layout.addWidget(src_group)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Use", "#", "Spotify Track", "Match", "Local Library Match"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

        btn_row = QHBoxLayout()
        self.export_missing_btn = QPushButton("Export Missing...")
        self.export_missing_btn.setAutoDefault(False)
        self.export_missing_btn.setEnabled(False)
        self.export_missing_btn.clicked.connect(self._export_missing)

        btn_row.addWidget(self.export_missing_btn)
        btn_row.addStretch()

        self.load_crate_btn = QPushButton("Load Matched into Crate")
        self.load_crate_btn.setAutoDefault(False)
        self.load_crate_btn.setIcon(
            ui_icon("folder-favorites", QStyle.StandardPixmap.SP_FileDialogListView)
        )
        self.load_crate_btn.setEnabled(False)
        self.load_crate_btn.clicked.connect(self._choose_crate)

        self.save_pl_btn = QPushButton("Create Playlist (.m3u8)...")
        self.save_pl_btn.setAutoDefault(False)
        self.save_pl_btn.setIcon(
            ui_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton)
        )
        self.save_pl_btn.setEnabled(False)
        self.save_pl_btn.clicked.connect(self._choose_playlist)

        close_btn = QPushButton("Close")
        close_btn.setAutoDefault(False)
        close_btn.clicked.connect(self.reject)

        btn_row.addWidget(self.load_crate_btn)
        btn_row.addWidget(self.save_pl_btn)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _start_fetch(self):
        url = self.url_edit.text().strip()
        if not url:
            QMessageBox.information(self, "Spotify URL", "Paste a Spotify playlist URL first.")
            return
        if self.worker and self.worker.isRunning():
            return

        cid = self.client_id_edit.text().strip() if self.api_toggle_cb.isChecked() else ""
        csec = self.client_secret_edit.text().strip() if self.api_toggle_cb.isChecked() else ""
        if self.api_toggle_cb.isChecked():
            self.settings.setValue("spotify_client_id", cid)
            self.settings.setValue("spotify_client_secret", csec)

        self.fetch_btn.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.status_label.setText("Fetching Spotify playlist and matching against local library...")

        self.worker = SpotifyFetchWorker(url, self.library_tracks, cid, csec)
        self.worker.finished_ok.connect(self._on_fetch_ok)
        self.worker.failed.connect(self._on_fetch_failed)
        self.worker.start()

    def _import_csv(self):
        last_dir = self.settings.value("last_playlist_dir", str(Path.home()), type=str)
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Import Spotify / Exportify CSV",
            last_dir,
            "CSV Files (*.csv);;All Files (*)",
        )
        if not path_str:
            return
        try:
            pl_res = parse_spotify_csv(Path(path_str))
            matches = match_spotify_tracks_to_library(pl_res.tracks, self.library_tracks)
            self.populate_results(pl_res, matches)
        except Exception as exc:
            QMessageBox.warning(self, "CSV Import Error", str(exc))

    def _on_fetch_ok(self, pl_res: SpotifyPlaylistResult, matches: list[MatchResult]):
        self.fetch_btn.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.populate_results(pl_res, matches)

    def _on_fetch_failed(self, err: str):
        self.fetch_btn.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.status_label.setText(f"<span style='color:#c62828;'>Error: {html.escape(err)}</span>")
        QMessageBox.warning(self, "Spotify Import Error", err)

    def populate_results(self, pl_res: SpotifyPlaylistResult, matches: list[MatchResult]):
        self.playlist_result = pl_res
        self.match_results = matches
        self._row_combos.clear()
        self.table.setRowCount(len(matches))

        exact_n = sum(1 for m in matches if m.status == "exact")
        fuzzy_n = sum(1 for m in matches if m.status == "fuzzy")
        miss_n = sum(1 for m in matches if m.status == "missing")

        for row, mr in enumerate(matches):
            sp = mr.spotify_track
            chk_item = QTableWidgetItem()
            has_match = mr.best_track is not None
            chk_item.setFlags(
                (Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                if has_match
                else Qt.ItemFlag.ItemIsEnabled
            )
            chk_item.setCheckState(
                Qt.CheckState.Checked if has_match else Qt.CheckState.Unchecked
            )
            self.table.setItem(row, 0, chk_item)

            num_item = QTableWidgetItem(str(sp.index))
            num_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(row, 1, num_item)

            sp_disp = f"{sp.artist} — {sp.title}" if sp.artist else sp.title
            sp_item = QTableWidgetItem(sp_disp)
            sp_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(row, 2, sp_item)

            if mr.status == "exact":
                st_text, st_color = f"Exact ({int(mr.score * 100)}%)", QColor(46, 125, 50)
            elif mr.status == "fuzzy":
                st_text, st_color = f"Fuzzy ({int(mr.score * 100)}%)", QColor(180, 110, 0)
            else:
                st_text, st_color = "Missing", QColor(198, 40, 40)
            st_item = QTableWidgetItem(st_text)
            st_item.setForeground(QBrush(st_color))
            st_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(row, 3, st_item)

            if mr.status == "fuzzy" and len(mr.candidates) > 1:
                combo = QComboBox()
                for cand_trk, cand_sc in mr.candidates:
                    lbl = f"{cand_trk.artist} — {cand_trk.title} [{cand_trk.fmt}] ({int(cand_sc * 100)}%)"
                    combo.addItem(lbl, cand_trk)
                self._row_combos[row] = combo
                self.table.setCellWidget(row, 4, combo)
            elif mr.best_track is not None:
                bt = mr.best_track
                loc_item = QTableWidgetItem(f"{bt.artist} — {bt.title} [{bt.fmt}]  ({bt.rel_path})")
                loc_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(row, 4, loc_item)
            else:
                loc_item = QTableWidgetItem("— Not found in scanned library —")
                loc_item.setForeground(QBrush(QColor(150, 150, 150)))
                loc_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(row, 4, loc_item)

        note = ""
        if pl_res.truncated_hint:
            note = " <i>(Embed fetch caps at 100 tracks; enter Spotify API credentials above for full playlist.)</i>"
        self.status_label.setText(
            f"Playlist: <b>{html.escape(pl_res.name)}</b> ({len(matches)} tracks via {pl_res.source}) — "
            f"<b>{exact_n}</b> Exact · <b>{fuzzy_n}</b> Fuzzy · <b>{miss_n}</b> Missing.{note}"
        )
        has_any_selected = bool(self.selected_matched_tracks())
        self.load_crate_btn.setEnabled(has_any_selected)
        self.save_pl_btn.setEnabled(has_any_selected)
        self.export_missing_btn.setEnabled(miss_n > 0)

    def selected_matched_tracks(self) -> list[Track]:
        out: list[Track] = []
        for row, mr in enumerate(self.match_results):
            chk_item = self.table.item(row, 0)
            if chk_item is None or chk_item.checkState() != Qt.CheckState.Checked:
                continue
            combo = self._row_combos.get(row)
            if combo is not None:
                trk = combo.currentData()
                if isinstance(trk, Track):
                    out.append(trk)
            elif mr.best_track is not None:
                out.append(mr.best_track)
        return out

    def missing_spotify_tracks(self):
        return [
            mr.spotify_track
            for mr in self.match_results
            if mr.best_track is None
        ]

    def _export_missing(self):
        missing = self.missing_spotify_tracks()
        if not missing:
            return
        last_dir = self.settings.value("last_playlist_dir", str(Path.home()), type=str)
        base_name = (
            re.sub(r"[^\w\- ]+", "_", self.playlist_result.name).strip()
            if self.playlist_result
            else "spotify"
        )
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export Missing Tracks",
            str(Path(last_dir) / f"{base_name}_missing.txt"),
            "Text File (*.txt);;CSV File (*.csv)",
        )
        if not path_str:
            return
        try:
            export_missing_tracks(Path(path_str), missing)
            QMessageBox.information(
                self, "Exported", f"Saved {len(missing)} missing track(s) to:\n{path_str}"
            )
        except Exception as exc:
            QMessageBox.critical(self, "Export Error", str(exc))

    def _choose_crate(self):
        if not self.selected_matched_tracks():
            QMessageBox.information(self, "No Tracks Checked", "Check at least one matched track.")
            return
        self.chosen_action = "crate"
        self.accept()

    def _choose_playlist(self):
        if not self.selected_matched_tracks():
            QMessageBox.information(self, "No Tracks Checked", "Check at least one matched track.")
            return
        self.chosen_action = "playlist"
        self.accept()

