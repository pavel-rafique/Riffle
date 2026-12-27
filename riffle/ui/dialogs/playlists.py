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
    PlaylistRepairAnalysis,
    analyze_playlist_repair,
    analyze_playlist_sync,
    analyze_playlist_update,
    append_to_playlist,
    build_synced_playlist_lines,
    create_playlist,
    detect_playlist_settings,
    format_track_path,
    inspect_playlist_entries,
    rewrite_playlist_lines,
    save_repaired_playlist,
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
from riffle.ui.common import cleanup_qthread, ui_icon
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
        if self.mode == "create" and not cand.is_dir() and cand.suffix.lower() not in {".m3u", ".m3u8"}:
            cand = cand.with_name(cand.name + ".m3u8")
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
                playlist_path = playlist_path.with_name(playlist_path.name + ".m3u8")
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
            self._apply_detected_playlist_settings(playlist_path)
        except Exception as exc:
            QMessageBox.warning(self, "Read Error", f"Could not inspect playlist:\n{exc}")
            return
        finally:
            for w in widgets_to_block:
                w.blockSignals(False)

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
            try:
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
            except Exception as exc:
                self.preview_box.setPlainText(f"Could not read playlist: {exc}")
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
        saved_dir = self.settings.value("pl_edit_browse_dir", "", type=str).strip()
        if not saved_dir or not Path(saved_dir).is_dir():
            if self.source_path and self.source_path.parent.is_dir():
                saved_dir = str(self.source_path.parent)
            else:
                saved_dir = self.settings.value("last_playlist_dir", str(Path.home()), type=str)
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Select Playlist to Edit",
            saved_dir,
            "Playlists (*.m3u8 *.m3u);;All Files (*)",
        )
        if not path_str:
            return
        picked = Path(path_str)
        self.settings.setValue("pl_edit_browse_dir", str(picked.parent))
        self.load_playlist(picked)

    def _pick_new_prefix_folder(self):
        start_dir = self.settings.value("pl_edit_new_prefix_browse_dir", "", type=str).strip()
        if not start_dir or not Path(start_dir).is_dir():
            cur_new = self._current_new_prefix().strip()
            if cur_new and Path(cur_new).is_dir():
                start_dir = cur_new
            else:
                start_dir = str(self.source_path.parent) if self.source_path else str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "Choose New Base Folder", start_dir)
        if chosen:
            self.settings.setValue("pl_edit_new_prefix_browse_dir", chosen)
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

        # Prefer the most-specific saved prefix that matches >= 1 entry (avoids extra subfolders
        # on 1-song / single-album playlists), else fall back to auto-detected common_prefix.
        chosen_old = info["common_prefix"]
        saved_prefixes = sorted(
            self._load_saved_prefixes(), key=lambda p: len(p), reverse=True
        )
        for pref in saved_prefixes:
            if pref.strip() in {"/", "\\"}:
                continue
            _, probe = rewrite_playlist_lines(
                self._loaded_lines,
                old_prefix=pref,
                new_prefix="__riffle_probe__",
                separator_mode="/",
                case_insensitive=self.case_cb.isChecked(),
            )
            if probe["changed"] > 0:
                chosen_old = pref
                break

        self.old_prefix_combo.blockSignals(True)
        self.old_prefix_combo.setCurrentText(chosen_old)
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
        if dest_path.is_file():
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
            is_save_as = dest_path != self.source_path
            if is_save_as:
                self.settings.setValue("pl_edit_save_as_dir", str(dest_path.parent))
            else:
                self.settings.setValue("last_playlist_dir", str(dest_path.parent))
                self.settings.setValue("pl_last_edit_path", str(dest_path))
            QMessageBox.information(
                self,
                "Playlist Saved",
                f"Updated {stats['changed']} of {stats['total']} entries "
                f"({stats['unchanged']} unchanged) in:\n{dest_path}",
            )
            if not is_save_as:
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
        saved_dir = self.settings.value("pl_edit_save_as_dir", "", type=str).strip()
        if saved_dir and Path(saved_dir).is_dir():
            start_save = str(Path(saved_dir) / self.source_path.name)
        else:
            start_save = str(self.source_path)
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Save Edited Playlist As",
            start_save,
            "M3U8 Playlist (*.m3u8);;M3U Playlist (*.m3u)",
        )
        if not path_str:
            return
        dest_path = Path(path_str)
        if dest_path.suffix.lower() not in {".m3u", ".m3u8"}:
            dest_path = dest_path.with_suffix(self.source_path.suffix or ".m3u8")
        self.settings.setValue("pl_edit_save_as_dir", str(dest_path.parent))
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

        self._cleanup_worker()
        self.fetch_btn.setEnabled(False)
        self.csv_btn.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.status_label.setText("Fetching Spotify playlist and matching against local library...")

        self.worker = SpotifyFetchWorker(url, self.library_tracks, cid, csec)
        self.worker.finished_ok.connect(self._on_fetch_ok)
        self.worker.failed.connect(self._on_fetch_failed)
        self.worker.start()

    def _import_csv(self):
        if self.worker and self.worker.isRunning():
            return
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
        self.csv_btn.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.populate_results(pl_res, matches)

    def _on_fetch_failed(self, err: str):
        self.fetch_btn.setEnabled(True)
        self.csv_btn.setEnabled(True)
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

    def _cleanup_worker(self):
        w = getattr(self, "worker", None)
        if w is not None:
            self.worker = None
            cleanup_qthread(w, signals=(w.finished_ok, w.failed), timeout_ms=1500)

    def done(self, result: int):
        self._cleanup_worker()
        super().done(result)

    def closeEvent(self, event):
        self._cleanup_worker()
        super().closeEvent(event)


class _LibraryTrackPickerDialog(QDialog):
    """Searchable modal picker to manually choose a replacement track from the scanned library."""

    def __init__(self, library_tracks: list[Track], initial_query: str = "", parent=None):
        super().__init__(parent)
        self.library_tracks = library_tracks
        self.selected_track: Optional[Track] = None

        self.setWindowTitle("Pick Replacement Track from Library")
        self.setMinimumSize(680, 440)

        layout = QVBoxLayout(self)
        self.search_edit = QLineEdit(initial_query)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText("Filter by title, artist, album, or path...")
        self.search_edit.textChanged.connect(self._populate)
        layout.addWidget(self.search_edit)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Title", "Artist", "Album", "Relative Path"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.itemDoubleClicked.connect(lambda *_: self._accept_current())
        layout.addWidget(self.table, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        pick_btn = QPushButton("Select Track")
        pick_btn.setDefault(True)
        pick_btn.clicked.connect(self._accept_current)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setAutoDefault(False)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(pick_btn)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

        self._filtered: list[Track] = []
        self._populate()

    def _populate(self):
        q = self.search_edit.text().strip().lower()
        tokens = [tok for tok in q.split() if tok]
        matched: list[Track] = []
        for trk in self.library_tracks:
            if tokens:
                hay = f"{trk.title} {trk.artist} {trk.album_artist} {trk.album} {trk.rel_path}".lower()
                if not all(tok in hay for tok in tokens):
                    continue
            matched.append(trk)
            if len(matched) >= 300:
                break
        self._filtered = matched
        self.table.setRowCount(len(matched))
        for row, trk in enumerate(matched):
            self.table.setItem(row, 0, QTableWidgetItem(trk.title))
            self.table.setItem(row, 1, QTableWidgetItem(trk.artist))
            self.table.setItem(row, 2, QTableWidgetItem(trk.album))
            self.table.setItem(row, 3, QTableWidgetItem(trk.rel_path))
        if matched:
            self.table.selectRow(0)

    def _accept_current(self):
        row = self.table.currentRow()
        if 0 <= row < len(self._filtered):
            self.selected_track = self._filtered[row]
            self.accept()


class PlaylistRepairWorker(QThread):
    """Runs analyze_playlist_repair off the GUI thread so large playlists/libraries never freeze the UI."""

    progress = pyqtSignal(int, int)  # (done, total)
    finished_ok = pyqtSignal(object, object)  # (Path, PlaylistRepairAnalysis)
    failed = pyqtSignal(str)

    def __init__(
        self,
        playlist_path: Path,
        library_tracks: list[Track],
        move_map: dict[str, str],
        library_root: Optional[Path],
    ):
        super().__init__()
        self.playlist_path = playlist_path
        self.library_tracks = list(library_tracks)
        self.move_map = dict(move_map)
        self.library_root = library_root

    def run(self):
        try:
            analysis = analyze_playlist_repair(
                playlist_path=self.playlist_path,
                library_tracks=self.library_tracks,
                move_map=self.move_map,
                library_root=self.library_root,
                progress_cb=lambda done, total: self.progress.emit(done, total),
            )
            self.finished_ok.emit(self.playlist_path, analysis)
        except Exception as exc:
            self.failed.emit(str(exc))


class RefreshPlaylistDialog(QDialog):
    """Inspect and repair broken/moved track paths in any existing .m3u/.m3u8 playlist."""

    file_overwritten = pyqtSignal(object, bytes, bytes)  # (Path, before_bytes, after_bytes)

    def __init__(
        self,
        library_tracks: list[Track],
        library_root: Optional[str],
        settings: QSettings,
        move_map: Optional[dict[str, str]] = None,
        initial_playlist_path: Optional[Path] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.library_tracks = library_tracks
        self.library_root = Path(library_root) if library_root else None
        self.settings = settings
        self.move_map = dict(move_map or {})
        self.source_path: Optional[Path] = None
        self.analysis: Optional[PlaylistRepairAnalysis] = None
        self.worker: Optional[PlaylistRepairWorker] = None
        self._row_combos: dict[int, QComboBox] = {}
        self._row_checks: dict[int, QCheckBox] = {}
        self._row_prev_combo_idx: dict[int, int] = {}
        self._suppress_row_signals = False
        self.last_saved_path: Optional[Path] = None

        self._saved_only_broken: bool = self.settings.value(
            "refresh_pl_only_broken", True, type=bool
        )
        self._saved_refresh_extinf: bool = self.settings.value(
            "refresh_pl_refresh_extinf", True, type=bool
        )

        self.setWindowTitle("Refresh / Repair Playlist Paths (.m3u / .m3u8)")
        self.setMinimumSize(940, 580)

        layout = QVBoxLayout(self)

        # 1. Playlist File Bar
        file_group = QGroupBox("1. Playlist File")
        fg_layout = QVBoxLayout(file_group)
        file_row = QHBoxLayout()
        self.target_edit = QLineEdit()
        self.target_edit.setPlaceholderText("Select an existing .m3u or .m3u8 playlist file...")
        self.target_edit.returnPressed.connect(self._load_from_edit)

        self.browse_btn = QPushButton("Browse Playlist...")
        self.browse_btn.setAutoDefault(False)
        self.browse_btn.setIcon(ui_icon("document-open", QStyle.StandardPixmap.SP_DialogOpenButton))
        self.browse_btn.clicked.connect(self._pick_playlist_file)

        self.rescan_btn = QPushButton("Analyze")
        self.rescan_btn.setAutoDefault(False)
        self.rescan_btn.setIcon(ui_icon("view-refresh", QStyle.StandardPixmap.SP_BrowserReload))
        self.rescan_btn.clicked.connect(self._load_from_edit)

        file_row.addWidget(self.target_edit, 1)
        file_row.addWidget(self.browse_btn)
        file_row.addWidget(self.rescan_btn)
        fg_layout.addLayout(file_row)

        # Standard Riffle status + determinate progress bar row
        prog_row = QHBoxLayout()
        prog_row.setSpacing(8)
        self.summary_label = QLabel(
            f"Choose a playlist to check against <b>{len(library_tracks)}</b> scanned library track(s)."
            if library_tracks
            else "<b>Note:</b> No music folder is scanned yet — scan your library first so moved/renamed tracks can be matched automatically."
        )
        self.summary_label.setWordWrap(True)
        prog_row.addWidget(self.summary_label, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedWidth(180)
        self.progress_bar.setVisible(False)
        prog_row.addWidget(self.progress_bar)
        fg_layout.addLayout(prog_row)
        layout.addWidget(file_group)

        # 2. Options & Quick-Select Row
        opt_row = QHBoxLayout()
        self.only_broken_cb = QCheckBox("Show broken / changed entries only")
        self.only_broken_cb.setChecked(self._saved_only_broken)
        self.only_broken_cb.toggled.connect(self._on_only_broken_toggled)

        self.refresh_extinf_cb = QCheckBox("Also refresh #EXTINF artist/title metadata")
        self.refresh_extinf_cb.setChecked(self._saved_refresh_extinf)
        self.refresh_extinf_cb.setToolTip(
            "Updates #EXTINF duration and Artist - Title lines for all valid tracks using current tags"
        )
        self.refresh_extinf_cb.toggled.connect(self._on_refresh_extinf_toggled)

        self.format_badge = QLabel("")
        self.format_badge.setStyleSheet("color: #666; font-size: 11px;")

        opt_row.addWidget(self.only_broken_cb)
        opt_row.addSpacing(12)
        opt_row.addWidget(self.refresh_extinf_cb)
        opt_row.addStretch()
        opt_row.addWidget(self.format_badge)
        layout.addLayout(opt_row)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(6)
        self.select_all_valid_btn = QPushButton("Check All Valid Matches")
        self.select_all_valid_btn.setAutoDefault(False)
        self.select_all_valid_btn.setToolTip(
            "Check every broken entry that has a valid match in your library (Exact, Moved, and Fuzzy)"
        )
        self.select_all_valid_btn.setEnabled(False)
        self.select_all_valid_btn.clicked.connect(self._check_all_valid_matches)

        self.uncheck_all_btn = QPushButton("Uncheck All")
        self.uncheck_all_btn.setAutoDefault(False)
        self.uncheck_all_btn.setEnabled(False)
        self.uncheck_all_btn.clicked.connect(self._uncheck_all_rows)

        self.remove_missing_btn = QPushButton("Remove Missing")
        self.remove_missing_btn.setAutoDefault(False)
        self.remove_missing_btn.setToolTip(
            "Mark all unmatched Missing entries for removal from the playlist"
        )
        self.remove_missing_btn.setEnabled(False)
        self.remove_missing_btn.clicked.connect(lambda: self._set_missing_action("remove"))

        self.keep_missing_btn = QPushButton("Keep Missing")
        self.keep_missing_btn.setAutoDefault(False)
        self.keep_missing_btn.setToolTip("Keep all unmatched Missing entries untouched")
        self.keep_missing_btn.setEnabled(False)
        self.keep_missing_btn.clicked.connect(lambda: self._set_missing_action("keep"))

        quick_row.addWidget(self.select_all_valid_btn)
        quick_row.addWidget(self.uncheck_all_btn)
        quick_row.addSpacing(8)
        quick_row.addWidget(self.remove_missing_btn)
        quick_row.addWidget(self.keep_missing_btn)
        quick_row.addStretch()
        layout.addLayout(quick_row)

        # 3. Review Table
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Apply", "#", "Status", "Playlist Entry", "Matched Library Track / Action", "Info"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 48)
        self.table.setColumnWidth(1, 42)
        self.table.setColumnWidth(2, 125)
        self.table.setColumnWidth(5, 135)
        layout.addWidget(self.table, 1)

        # 4. Action Buttons
        btn_row = QHBoxLayout()

        self.refresh_extinf_only_btn = QPushButton("Refresh #EXTINF Only")
        self.refresh_extinf_only_btn.setAutoDefault(False)
        self.refresh_extinf_only_btn.setIcon(
            ui_icon("view-refresh", QStyle.StandardPixmap.SP_BrowserReload)
        )
        self.refresh_extinf_only_btn.setToolTip(
            "Update only the #EXTINF metadata lines for valid tracks without changing any file paths"
        )
        self.refresh_extinf_only_btn.setEnabled(False)
        self.refresh_extinf_only_btn.clicked.connect(lambda: self._save(save_as=False, extinf_only=True))

        btn_row.addWidget(self.refresh_extinf_only_btn)
        btn_row.addStretch()

        self.save_btn = QPushButton("Save Repaired Playlist")
        self.save_btn.setAutoDefault(False)
        self.save_btn.setIcon(ui_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton))
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(lambda: self._save(save_as=False, extinf_only=False))

        self.save_as_btn = QPushButton("Save As...")
        self.save_as_btn.setAutoDefault(False)
        self.save_as_btn.setIcon(
            ui_icon("document-save-as", QStyle.StandardPixmap.SP_DialogSaveButton)
        )
        self.save_as_btn.setEnabled(False)
        self.save_as_btn.clicked.connect(lambda: self._save(save_as=True, extinf_only=False))

        close_btn = QPushButton("Close")
        close_btn.setAutoDefault(False)
        close_btn.clicked.connect(self.reject)

        btn_row.addWidget(self.save_btn)
        btn_row.addWidget(self.save_as_btn)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        if initial_playlist_path and initial_playlist_path.is_file():
            self.target_edit.setText(str(initial_playlist_path))
            self.load_playlist(initial_playlist_path)

    def _on_only_broken_toggled(self, checked: bool):
        self._saved_only_broken = checked
        self.settings.setValue("refresh_pl_only_broken", checked)
        self._apply_row_visibility()

    def _on_refresh_extinf_toggled(self, checked: bool):
        if self.refresh_extinf_cb.isEnabled():
            self._saved_refresh_extinf = checked
            self.settings.setValue("refresh_pl_refresh_extinf", checked)
        self._update_save_buttons()

    def _stop_worker(self):
        if self.worker is not None:
            w = self.worker
            self.worker = None
            cleanup_qthread(w, signals=(w.progress, w.finished_ok, w.failed), timeout_ms=1500)

    def done(self, result: int):
        self._stop_worker()
        super().done(result)

    def closeEvent(self, event):
        self._stop_worker()
        super().closeEvent(event)

    def _pick_playlist_file(self):
        last_dir = self.settings.value("last_playlist_dir", str(Path.home()), type=str)
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Select Playlist to Refresh / Repair",
            last_dir,
            "Playlists (*.m3u8 *.m3u);;All Files (*)",
        )
        if not path_str:
            return
        pl_path = Path(path_str)
        self.settings.setValue("last_playlist_dir", str(pl_path.parent))
        self.target_edit.setText(str(pl_path))
        self.load_playlist(pl_path)

    def _load_from_edit(self):
        raw = self.target_edit.text().strip()
        if not raw:
            return
        pl_path = Path(raw).expanduser()
        if not pl_path.is_file():
            QMessageBox.warning(self, "File Not Found", f"Playlist file not found:\n{pl_path}")
            return
        self.load_playlist(pl_path)

    def load_playlist(self, playlist_path: Path):
        if self.worker is not None and self.worker.isRunning():
            return
        self._stop_worker()
        self.browse_btn.setEnabled(False)
        self.rescan_btn.setEnabled(False)
        self.save_btn.setEnabled(False)
        self.save_as_btn.setEnabled(False)
        self.refresh_extinf_only_btn.setEnabled(False)
        self.select_all_valid_btn.setEnabled(False)
        self.uncheck_all_btn.setEnabled(False)
        self.remove_missing_btn.setEnabled(False)
        self.keep_missing_btn.setEnabled(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.summary_label.setText(
            f"Analyzing <b>{html.escape(playlist_path.name)}</b> against "
            f"<b>{len(self.library_tracks)}</b> library track(s)..."
        )
        self.worker = PlaylistRepairWorker(
            playlist_path=playlist_path,
            library_tracks=self.library_tracks,
            move_map=self.move_map,
            library_root=self.library_root,
        )
        self.worker.progress.connect(self._on_analysis_progress)
        self.worker.finished_ok.connect(self._on_analysis_ok)
        self.worker.failed.connect(self._on_analysis_failed)
        self.worker.start()

    def _on_analysis_progress(self, done: int, total: int):
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(min(done, max(1, total)))

    def _cleanup_analysis_worker(self):
        if self.worker is not None:
            w = self.worker
            self.worker = None
            w.wait(2000)
            w.deleteLater()

    def _on_analysis_ok(self, playlist_path: Path, analysis: PlaylistRepairAnalysis):
        self._cleanup_analysis_worker()
        self.browse_btn.setEnabled(True)
        self.rescan_btn.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.source_path = playlist_path
        self.analysis = analysis
        self.format_badge.setText(f"Format: {analysis.format_description()}")
        self.refresh_extinf_cb.blockSignals(True)
        self.refresh_extinf_cb.setEnabled(analysis.has_extinf)
        self.refresh_extinf_cb.setChecked(
            self._saved_refresh_extinf if analysis.has_extinf else False
        )
        self.refresh_extinf_cb.blockSignals(False)
        self._populate_table()

    def _on_analysis_failed(self, err: str):
        self._cleanup_analysis_worker()
        self.browse_btn.setEnabled(True)
        self.rescan_btn.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.source_path = None
        self.analysis = None
        self.table.setRowCount(0)
        self._row_checkboxes = {}
        self._row_combos = {}
        self.format_badge.setText("Format: —")
        self.summary_label.setText(f"<span style='color:#c62828;'>Error: {html.escape(err)}</span>")
        QMessageBox.critical(self, "Read Error", f"Could not analyze playlist:\n{err}")
        self._update_save_buttons()

    @staticmethod
    def _format_entry_display(entry) -> str:
        """Returns a clean, scannable label for a playlist entry (full path stays in tooltip)."""
        norm = entry.raw_path.replace("\\", "/")
        parts = [p for p in norm.split("/") if p]
        short_path = "/".join(parts[-2:]) if len(parts) >= 2 else (parts[-1] if parts else entry.raw_path)
        if entry.extinf_line and "," in entry.extinf_line:
            ext_disp = entry.extinf_line.split(",", 1)[1].strip()
            if ext_disp:
                return f"{ext_disp}   [{short_path}]"
        return short_path

    def _make_checkbox_cell(self, checked: bool, enabled: bool, row: int) -> tuple[QWidget, QCheckBox]:
        wrap = QWidget()
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cb = QCheckBox()
        cb.setChecked(checked)
        cb.setEnabled(enabled)
        if enabled:
            cb.toggled.connect(lambda state, r=row: self._on_checkbox_toggled(r, state))
        lay.addWidget(cb)
        return wrap, cb

    def _populate_table(self):
        self._row_combos.clear()
        self._row_checks.clear()
        self._row_prev_combo_idx.clear()

        if self.analysis is None:
            self.table.setRowCount(0)
            self._update_save_buttons()
            return

        entries = self.analysis.entries
        ok_n = sum(1 for e in entries if e.status == "ok")
        outdated_n = sum(1 for e in entries if e.status == "ok" and e.extinf_outdated)
        exact_n = sum(1 for e in entries if e.status in {"moved_exact", "matched_high"})
        fuzzy_n = sum(1 for e in entries if e.status == "matched_fuzzy")
        miss_n = sum(1 for e in entries if e.status == "missing")

        parts = [
            f"<b>{html.escape(self.analysis.playlist_path.name)}</b>: <b>{len(entries)}</b> entries",
            f"<span style='color:#2e7d32;'><b>{ok_n}</b> OK</span>",
        ]
        if outdated_n:
            parts.append(f"<span style='color:#00796b;'><b>{outdated_n}</b> #EXTINF outdated</span>")
        if exact_n:
            parts.append(f"<span style='color:#1565c0;'><b>{exact_n}</b> exact/high</span>")
        if fuzzy_n:
            parts.append(f"<span style='color:#b46e00;'><b>{fuzzy_n}</b> fuzzy</span>")
        if miss_n:
            parts.append(f"<span style='color:#c62828;'><b>{miss_n}</b> missing</span>")
        self.summary_label.setText(" · ".join(parts))

        has_valid_matches = any(
            e.status in {"moved_exact", "matched_high", "matched_fuzzy"} and bool(e.candidates)
            for e in entries
        )
        has_broken = any(e.status != "ok" for e in entries)
        self.select_all_valid_btn.setEnabled(has_valid_matches)
        self.uncheck_all_btn.setEnabled(has_broken)
        self.remove_missing_btn.setEnabled(miss_n > 0)
        self.keep_missing_btn.setEnabled(miss_n > 0)

        self.table.setUpdatesEnabled(False)
        self.table.blockSignals(True)
        self._suppress_row_signals = True
        try:
            self.table.setRowCount(0)
            self.table.setRowCount(len(entries))
            for row, entry in enumerate(entries):
                is_ok = entry.status == "ok"
                auto_check = entry.status in {"moved_exact", "matched_high"}
                cb_wrap, cb = self._make_checkbox_cell(
                    checked=auto_check, enabled=not is_ok, row=row
                )
                self.table.setCellWidget(row, 0, cb_wrap)
                self._row_checks[row] = cb

                num_item = QTableWidgetItem(str(entry.index))
                num_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                num_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(row, 1, num_item)

                row_tint: Optional[QColor] = None
                if is_ok and entry.extinf_outdated:
                    st_text, st_color = "#EXTINF Outdated", QColor(0, 121, 107)
                    row_tint = QColor(0, 121, 107, 18)
                elif is_ok:
                    st_text, st_color = "OK", QColor(46, 125, 50)
                elif entry.status == "moved_exact":
                    st_text, st_color = "Moved (100%)", QColor(21, 101, 192)
                    row_tint = QColor(21, 101, 192, 16)
                elif entry.status == "matched_high":
                    st_text, st_color = f"Exact ({int(entry.score * 100)}%)", QColor(46, 125, 50)
                    row_tint = QColor(46, 125, 50, 16)
                elif entry.status == "matched_fuzzy":
                    st_text, st_color = f"Fuzzy ({int(entry.score * 100)}%)", QColor(180, 110, 0)
                    row_tint = QColor(217, 119, 6, 22)
                else:
                    st_text, st_color = "Missing", QColor(198, 40, 40)
                    row_tint = QColor(198, 40, 40, 20)

                st_item = QTableWidgetItem(st_text)
                st_item.setForeground(QBrush(st_color))
                st_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(row, 2, st_item)

                old_disp = self._format_entry_display(entry)
                old_item = QTableWidgetItem(old_disp)
                old_item.setToolTip(
                    f"Path: {entry.raw_path}\n{entry.extinf_line}"
                    if entry.extinf_line
                    else f"Path: {entry.raw_path}"
                )
                old_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(row, 3, old_item)

                if is_ok:
                    if entry.matched_track is not None:
                        mt = entry.matched_track
                        if entry.extinf_outdated:
                            old_lbl = (
                                entry.extinf_line.split(",", 1)[1].strip()
                                if entry.extinf_line and "," in entry.extinf_line
                                else "(missing #EXTINF)"
                            )
                            new_lbl = f"{mt.artist} - {mt.title}" if mt.artist else mt.title
                            lbl = f"{old_lbl}  →  {new_lbl}"
                        else:
                            lbl = f"{mt.artist} — {mt.title} [{mt.fmt}] ({mt.rel_path})"
                    else:
                        lbl = "— Valid on disk —"
                    ok_item = QTableWidgetItem(lbl)
                    ok_item.setToolTip(lbl)
                    ok_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    self.table.setItem(row, 4, ok_item)
                else:
                    combo = QComboBox()
                    combo.setSizeAdjustPolicy(
                        QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
                    )
                    combo.setMinimumContentsLength(18)
                    for cand_trk, cand_sc in entry.candidates:
                        pct = int(round(cand_sc * 100))
                        lbl = f"[{pct}%] {cand_trk.artist} — {cand_trk.title} [{cand_trk.fmt}] ({cand_trk.rel_path})"
                        combo.addItem(lbl, ("apply", cand_trk))
                    keep_idx = combo.count()
                    combo.addItem("Keep old path (no change)", ("keep", None))
                    combo.addItem("Remove entry from playlist", ("remove", None))
                    if self.library_tracks:
                        combo.addItem("Pick from library...", ("__pick__", None))

                    if entry.status == "missing" or not entry.candidates:
                        combo.setCurrentIndex(keep_idx)
                    else:
                        combo.setCurrentIndex(0)

                    self._row_prev_combo_idx[row] = combo.currentIndex()
                    combo.activated.connect(
                        lambda idx, r=row: self._on_combo_activated(r, idx)
                    )
                    self._row_combos[row] = combo
                    self.table.setCellWidget(row, 4, combo)

                info_item = QTableWidgetItem(entry.reason)
                info_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(row, 5, info_item)

                if row_tint is not None:
                    tint_brush = QBrush(row_tint)
                    for col_i in (1, 2, 3, 4, 5):
                        it = self.table.item(row, col_i)
                        if it is not None:
                            it.setBackground(tint_brush)

            # Apply visibility while updates are still paused
            any_visible_changed = any(
                (e.status != "ok") or e.extinf_outdated for e in entries
            )
            self.only_broken_cb.blockSignals(True)
            if not any_visible_changed and len(entries) > 0:
                self.only_broken_cb.setChecked(False)
            else:
                self.only_broken_cb.setChecked(self._saved_only_broken)
            self.only_broken_cb.blockSignals(False)
            hide_ok = self.only_broken_cb.isChecked()
            for row, entry in enumerate(entries):
                is_clean_ok = entry.status == "ok" and not entry.extinf_outdated
                self.table.setRowHidden(row, hide_ok and is_clean_ok)
        finally:
            self._suppress_row_signals = False
            self.table.blockSignals(False)
            self.table.setUpdatesEnabled(True)

        self._update_save_buttons()

    def _apply_row_visibility(self):
        if self.analysis is None:
            return
        self.table.setUpdatesEnabled(False)
        try:
            hide_ok = self.only_broken_cb.isChecked()
            for row, entry in enumerate(self.analysis.entries):
                is_clean_ok = entry.status == "ok" and not entry.extinf_outdated
                self.table.setRowHidden(row, hide_ok and is_clean_ok)
        finally:
            self.table.setUpdatesEnabled(True)

    def _on_checkbox_toggled(self, row: int, checked: bool):
        if self._suppress_row_signals:
            return
        combo = self._row_combos.get(row)
        cb = self._row_checks.get(row)
        if combo is None or cb is None:
            self._update_save_buttons()
            return
        data = combo.currentData()
        if checked and isinstance(data, tuple) and data[0] == "keep":
            # Checking a row currently set to "Keep old path": pick best candidate if available, else open library picker
            first_data = combo.itemData(0) if combo.count() > 0 else None
            if isinstance(first_data, tuple) and first_data[0] == "apply":
                self._suppress_row_signals = True
                try:
                    combo.setCurrentIndex(0)
                    self._row_prev_combo_idx[row] = 0
                finally:
                    self._suppress_row_signals = False
            elif self.library_tracks:
                self._open_picker_for_row(row)
                return
            else:
                self._suppress_row_signals = True
                try:
                    cb.setChecked(False)
                finally:
                    self._suppress_row_signals = False
        self._update_save_buttons()

    def _open_picker_for_row(self, row: int):
        combo = self._row_combos.get(row)
        cb = self._row_checks.get(row)
        if combo is None or cb is None:
            return
        entry = (
            self.analysis.entries[row]
            if self.analysis and row < len(self.analysis.entries)
            else None
        )
        seed = Path(entry.raw_path).stem if entry else ""
        picker = _LibraryTrackPickerDialog(self.library_tracks, initial_query=seed, parent=self)
        self._suppress_row_signals = True
        try:
            if picker.exec() == QDialog.DialogCode.Accepted and picker.selected_track is not None:
                picked = picker.selected_track
                lbl = f"[Manual] {picked.artist} — {picked.title} [{picked.fmt}] ({picked.rel_path})"
                combo.insertItem(0, lbl, ("apply", picked))
                combo.setCurrentIndex(0)
                self._row_prev_combo_idx[row] = 0
                cb.setChecked(True)
            else:
                prev = self._row_prev_combo_idx.get(row, 0)
                combo.setCurrentIndex(prev)
                prev_data = combo.itemData(prev)
                if not (isinstance(prev_data, tuple) and prev_data[0] in {"apply", "remove"}):
                    cb.setChecked(False)
        finally:
            self._suppress_row_signals = False
        self._update_save_buttons()

    def _on_combo_activated(self, row: int, idx: int):
        if self._suppress_row_signals:
            return
        combo = self._row_combos.get(row)
        cb = self._row_checks.get(row)
        if combo is None or cb is None:
            return
        data = combo.itemData(idx)
        if not isinstance(data, tuple):
            return
        action, _trk = data
        if action == "__pick__":
            self._open_picker_for_row(row)
            return

        self._row_prev_combo_idx[row] = idx
        self._suppress_row_signals = True
        try:
            cb.setChecked(action in {"apply", "remove"})
        finally:
            self._suppress_row_signals = False
        self._update_save_buttons()

    def _check_all_valid_matches(self):
        if self.analysis is None:
            return
        self._suppress_row_signals = True
        try:
            for row, entry in enumerate(self.analysis.entries):
                if entry.status not in {"moved_exact", "matched_high", "matched_fuzzy"}:
                    continue
                combo = self._row_combos.get(row)
                cb = self._row_checks.get(row)
                if combo is None or cb is None:
                    continue
                first_data = combo.itemData(0) if combo.count() > 0 else None
                if isinstance(first_data, tuple) and first_data[0] == "apply":
                    cur_data = combo.currentData()
                    if not (isinstance(cur_data, tuple) and cur_data[0] == "apply"):
                        combo.setCurrentIndex(0)
                        self._row_prev_combo_idx[row] = 0
                    cb.setChecked(True)
        finally:
            self._suppress_row_signals = False
        self._update_save_buttons()

    def _uncheck_all_rows(self):
        if self.analysis is None:
            return
        self._suppress_row_signals = True
        try:
            for row, cb in self._row_checks.items():
                if cb.isEnabled():
                    cb.setChecked(False)
        finally:
            self._suppress_row_signals = False
        self._update_save_buttons()

    def _set_missing_action(self, target_action: str):
        if self.analysis is None:
            return
        self._suppress_row_signals = True
        try:
            for row, entry in enumerate(self.analysis.entries):
                if entry.status != "missing":
                    continue
                combo = self._row_combos.get(row)
                cb = self._row_checks.get(row)
                if combo is None or cb is None:
                    continue
                for i in range(combo.count()):
                    d = combo.itemData(i)
                    if isinstance(d, tuple) and d[0] == target_action:
                        combo.setCurrentIndex(i)
                        self._row_prev_combo_idx[row] = i
                        cb.setChecked(target_action == "remove")
                        break
        finally:
            self._suppress_row_signals = False
        self._update_save_buttons()

    def collect_decisions(self) -> dict[int, tuple[str, Optional[Track]]]:
        """Returns {1-based entry_index: (action, Track|None)} for all rows."""
        decisions: dict[int, tuple[str, Optional[Track]]] = {}
        if self.analysis is None:
            return decisions
        for row, entry in enumerate(self.analysis.entries):
            if entry.status == "ok":
                decisions[entry.index] = ("keep", None)
                continue
            cb = self._row_checks.get(row)
            combo = self._row_combos.get(row)
            if cb is None or not cb.isChecked() or combo is None:
                decisions[entry.index] = ("keep", None)
                continue
            data = combo.currentData()
            if isinstance(data, tuple) and data[0] in {"apply", "remove"}:
                decisions[entry.index] = data
            else:
                decisions[entry.index] = ("keep", None)
        return decisions

    def _pending_change_counts(self) -> tuple[int, int]:
        """Returns (path_changes_count, extinf_outdated_count)."""
        if self.analysis is None:
            return 0, 0
        decisions = self.collect_decisions()
        path_changes = sum(1 for act, _ in decisions.values() if act in {"apply", "remove"})
        ext_outdated = (
            sum(1 for e in self.analysis.entries if e.status == "ok" and e.extinf_outdated)
            if self.analysis.has_extinf
            else 0
        )
        return path_changes, ext_outdated

    def _update_save_buttons(self):
        has_file = self.source_path is not None and self.analysis is not None
        path_changes, ext_outdated = self._pending_change_counts()
        ext_enabled = bool(
            has_file and self.analysis is not None and self.analysis.has_extinf and self.refresh_extinf_cb.isChecked()
        )
        total_changes = path_changes + (ext_outdated if ext_enabled else 0)
        self.save_btn.setText(
            f"Save Repaired Playlist ({total_changes})"
            if total_changes > 0
            else "Save Repaired Playlist"
        )
        self.save_btn.setEnabled(has_file and (path_changes > 0 or (ext_enabled and ext_outdated > 0)))
        self.save_as_btn.setEnabled(has_file)
        self.refresh_extinf_only_btn.setText(
            f"Refresh #EXTINF Only ({ext_outdated})"
            if ext_outdated > 0
            else "Refresh #EXTINF Only"
        )
        self.refresh_extinf_only_btn.setEnabled(
            has_file and self.analysis is not None and self.analysis.has_extinf and ext_outdated > 0
        )

    def _save(self, save_as: bool = False, extinf_only: bool = False):
        if self.source_path is None or self.analysis is None:
            return
        dest_path = self.source_path
        if save_as:
            suggested = str(
                self.source_path.with_name(
                    f"{self.source_path.stem}_repaired{self.source_path.suffix}"
                )
            )
            path_str, _ = QFileDialog.getSaveFileName(
                self,
                "Save Repaired Playlist As",
                suggested,
                "M3U8 Playlist (*.m3u8);;M3U Playlist (*.m3u)",
            )
            if not path_str:
                return
            dest_path = Path(path_str)
            if dest_path.suffix.lower() not in {".m3u", ".m3u8"}:
                dest_path = dest_path.with_suffix(".m3u8")

        if extinf_only:
            decisions = {e.index: ("keep", None) for e in self.analysis.entries}
            refresh_ext = True
        else:
            decisions = self.collect_decisions()
            refresh_ext = self.refresh_extinf_cb.isChecked()

        existed = dest_path.is_file()
        try:
            before_bytes = dest_path.read_bytes() if existed else None
            stats = save_repaired_playlist(
                source_path=self.source_path,
                dest_path=dest_path,
                analysis=self.analysis,
                decisions=decisions,
                refresh_extinf=refresh_ext,
            )
            after_bytes = dest_path.read_bytes()
            if existed and before_bytes is not None and before_bytes != after_bytes:
                self.file_overwritten.emit(dest_path, before_bytes, after_bytes)
        except Exception as exc:
            QMessageBox.critical(self, "Save Error", f"Could not save playlist:\n{exc}")
            return

        self.last_saved_path = dest_path
        parts = []
        if stats["repaired"]:
            parts.append(f"{stats['repaired']} path(s) repaired")
        if stats["removed"]:
            parts.append(f"{stats['removed']} removed")
        if stats["refreshed_extinf"]:
            parts.append(f"{stats['refreshed_extinf']} #EXTINF refreshed")
        summary = ", ".join(parts) if parts else "No changes needed"
        QMessageBox.information(
            self,
            "Playlist Saved",
            f"Saved playlist to:\n{dest_path}\n\n{summary}.",
        )
        if not save_as:
            self.load_playlist(dest_path)

