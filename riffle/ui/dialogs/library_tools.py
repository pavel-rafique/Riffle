"""ReplayGain scanner, Duplicate Finder, and Folder Cleaner dialogs."""

from __future__ import annotations

from PyQt6.QtCore import (
    QSettings,
    QTimer,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QCloseEvent,
    QColor,
    QFont,
    QKeySequence,
    QPalette,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)
from pathlib import Path
from riffle.cleaner import (
    CleanCandidate,
    CleanExecuteWorker,
    CleanScanWorker,
)
from riffle.duplicates import (
    DuplicateGroup,
    DuplicateScanWorker,
)
from riffle.file_ops import (
    TrashWorker,
    reveal_file_in_file_manager,
)
from riffle.organizer import prune_empty_dirs
from riffle.player import (
    ElidedLabel,
    PreviewPlayerBar,
    SeekSlider,
    _fmt_ms,
)
from riffle.replaygain import (
    RG_DEFAULT_TARGET_LUFS,
    ReplayGainResult,
    ReplayGainScanWorker,
    detect_rg_engine,
    track_has_replaygain,
)
from riffle.scanner import Track
from riffle.tag_editor import MetadataWriteWorker
from riffle.ui.common import (
    cleanup_qthread,
    format_duration,
    format_sample_spec,
    format_size,
    ui_icon,
)
from typing import Optional


class ReplayGainDialog(QDialog):
    """Unified foobar2000-accurate ReplayGain scanner, previewer, and tag updater."""

    MODE_OPTIONS = [
        ("Albums (by tags)", "albums_by_tags"),
        ("Albums (by folders)", "albums_by_folders"),
        ("Single album", "single_album"),
        ("Track gain only", "track"),
    ]

    tags_committed = pyqtSignal(list, str, dict, dict)  # (updated_pairs, label, before_tags, after_tags)

    def __init__(
        self,
        tracks: list[Track],
        settings: QSettings,
        library_root: Optional[Path] = None,
        release_player_cb=None,
        parent=None,
    ):
        super().__init__(parent)
        self.tracks = list(tracks)
        self.settings = settings
        self.library_root = library_root
        self._release_player_cb = release_player_cb
        self.engine = detect_rg_engine()
        self.scan_worker: Optional[ReplayGainScanWorker] = None
        self.remove_worker: Optional[MetadataWriteWorker] = None
        self._pending_remove_before: dict[str, dict[str, str]] = {}
        self._pending_remove_after: dict[str, dict[str, str]] = {}
        self.results: list[ReplayGainResult] = []
        self.requested_action: Optional[str] = None  # "update" | None
        self.per_file_changes: dict[str, dict[str, str]] = {}

        self.setWindowTitle(f"ReplayGain Scanner ({len(self.tracks)} song(s))")
        saved_w = int(self.settings.value("rg_dialog_width", 840))
        saved_h = int(self.settings.value("rg_dialog_height", 520))
        self.resize(max(680, saved_w), max(380, saved_h))
        self.setMinimumSize(680, 380)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # --- Top controls bar ---
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(8)
        ctrl_row.addWidget(QLabel("Mode:"))
        self.mode_combo = QComboBox()
        for label, key in self.MODE_OPTIONS:
            self.mode_combo.addItem(label, key)
        saved_mode = self.settings.value("rg_scan_mode", "albums_by_tags", type=str)
        for i in range(self.mode_combo.count()):
            if self.mode_combo.itemData(i) == saved_mode:
                self.mode_combo.setCurrentIndex(i)
                break
        ctrl_row.addWidget(self.mode_combo)

        ctrl_row.addWidget(QLabel("Target:"))
        self.lufs_spin = QDoubleSpinBox()
        self.lufs_spin.setRange(-26.0, -10.0)
        self.lufs_spin.setSingleStep(1.0)
        self.lufs_spin.setDecimals(0)
        self.lufs_spin.setSuffix(" LUFS")
        self.lufs_spin.setToolTip(
            "Target loudness (-18 LUFS is the ReplayGain 2.0 / foobar2000 standard = 89 dB SPL)"
        )
        saved_lufs = round(float(self.settings.value("rg_target_lufs", RG_DEFAULT_TARGET_LUFS)))
        self.lufs_spin.setValue(float(saved_lufs))
        ctrl_row.addWidget(self.lufs_spin)

        self.true_peak_cb = QCheckBox("True Peak")
        self.true_peak_cb.setToolTip(
            "4x oversampled True Peak (slower; catches inter-sample peaks). Unchecked = Sample Peak (foobar2000 default)."
        )
        self.true_peak_cb.setChecked(self.settings.value("rg_true_peak", False, type=bool))
        ctrl_row.addWidget(self.true_peak_cb)

        self.skip_existing_cb = QCheckBox("Skip already tagged")
        self.skip_existing_cb.setToolTip("Skip tracks/albums that already have ReplayGain tags")
        self.skip_existing_cb.setChecked(
            self.settings.value("rg_skip_existing", False, type=bool)
        )
        ctrl_row.addWidget(self.skip_existing_cb)

        # Persist all parameters immediately whenever changed
        self.mode_combo.currentIndexChanged.connect(lambda _i: self._save_options())
        self.lufs_spin.valueChanged.connect(lambda _v: self._save_options())
        self.true_peak_cb.toggled.connect(lambda _c: self._save_options())
        self.skip_existing_cb.toggled.connect(lambda _c: self._save_options())

        ctrl_row.addStretch(1)

        self.scan_btn = QPushButton("Scan")
        self.scan_btn.setAutoDefault(False)
        self.scan_btn.setIcon(
            ui_icon("system-search", QStyle.StandardPixmap.SP_BrowserReload)
        )
        self.scan_btn.clicked.connect(self._on_scan_or_cancel)
        ctrl_row.addWidget(self.scan_btn)
        layout.addLayout(ctrl_row)

        # --- Inline progress + status ---
        prog_row = QHBoxLayout()
        prog_row.setSpacing(8)
        engine_disp = (
            "rsgain (libebur128)"
            if self.engine == "rsgain"
            else ("ffmpeg (ebur128)" if self.engine == "ffmpeg" else "No scanner found")
        )
        self.status_lbl = ElidedLabel(
            f"Ready — {len(self.tracks)} song(s) selected · Engine: {engine_disp}"
        )
        prog_row.addWidget(self.status_lbl, 1)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, max(1, len(self.tracks)))
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedWidth(180)
        self.progress_bar.setVisible(False)
        prog_row.addWidget(self.progress_bar)
        layout.addLayout(prog_row)

        # --- Results table ---
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Title", "Album / Group", "Status", "Track Gain", "Track Peak", "Album Gain", "Album Peak"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        for c in (3, 4, 5, 6):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(1, 180)
        layout.addWidget(self.table, 1)

        # Pre-populate existing tags so user can see current state right away
        self._populate_initial_rows()

        # --- Bottom buttons ---
        btn_row = QHBoxLayout()
        has_any_rg = any(
            track_has_replaygain(t) and Path(t.abs_path).suffix.lower() not in {".aac", ".dff"}
            for t in self.tracks
        )
        self.remove_btn = QPushButton("Remove Existing Tags")
        self.remove_btn.setAutoDefault(False)
        self.remove_btn.setEnabled(has_any_rg)
        self.remove_btn.setToolTip(
            "Remove all ReplayGain & Peak tags from the selected song(s) (Undoable with Ctrl+Z)"
        )
        self.remove_btn.clicked.connect(self._on_remove_tags)
        btn_row.addWidget(self.remove_btn)
        btn_row.addStretch(1)

        self.apply_btn = QPushButton("Update File Tags")
        self.apply_btn.setAutoDefault(False)
        self.apply_btn.setIcon(
            ui_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton)
        )
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self._on_apply_tags)
        btn_row.addWidget(self.apply_btn)

        self.close_btn = QPushButton("Close")
        self.close_btn.setAutoDefault(False)
        self.close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.close_btn)
        layout.addLayout(btn_row)

        if not self.engine:
            self.scan_btn.setEnabled(False)
            self.status_lbl.setText(
                "No ReplayGain scanner found. Please install 'rsgain' or 'ffmpeg'."
            )

    def _populate_initial_rows(self):
        self._row_by_path: dict[str, int] = {}
        self.table.setRowCount(len(self.tracks))
        for r, trk in enumerate(self.tracks):
            self._row_by_path[trk.abs_path] = r
            title = trk.title or Path(trk.abs_path).name
            group = trk.album or Path(trk.abs_path).parent.name
            status = "Tagged" if track_has_replaygain(trk) else "Not scanned"
            vals = [
                title,
                group,
                status,
                trk.rg_track_gain,
                trk.rg_track_peak,
                trk.rg_album_gain,
                trk.rg_album_peak,
            ]
            for c, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c >= 3:
                    item.setTextAlignment(
                        int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    )
                self.table.setItem(r, c, item)

    def _save_options(self):
        self.settings.setValue("rg_scan_mode", self.mode_combo.currentData())
        self.settings.setValue("rg_target_lufs", int(round(self.lufs_spin.value())))
        self.settings.setValue("rg_true_peak", self.true_peak_cb.isChecked())
        self.settings.setValue("rg_skip_existing", self.skip_existing_cb.isChecked())
        self.settings.setValue("rg_dialog_width", self.width())
        self.settings.setValue("rg_dialog_height", self.height())
        self.settings.sync()

    def _set_controls_enabled(self, enabled: bool):
        self.mode_combo.setEnabled(enabled)
        self.lufs_spin.setEnabled(enabled)
        self.true_peak_cb.setEnabled(enabled)
        self.skip_existing_cb.setEnabled(enabled)
        self.remove_btn.setEnabled(
            enabled and any(track_has_replaygain(t) for t in self.tracks)
        )

    def _on_scan_or_cancel(self):
        if self.scan_worker and self.scan_worker.isRunning():
            self.scan_btn.setEnabled(False)
            self.status_lbl.setText("Cancelling scan...")
            self.scan_worker.cancel()
            return
        self.start_scan()

    def start_scan(self):
        if not self.engine or not self.tracks:
            return
        self._save_options()
        self.results = []
        if self.table.rowCount() != len(self.tracks) or not getattr(self, "_row_by_path", None):
            self._populate_initial_rows()
        for r in range(self.table.rowCount()):
            status_item = self.table.item(r, 2)
            if status_item is None:
                status_item = QTableWidgetItem("Pending...")
                self.table.setItem(r, 2, status_item)
            else:
                status_item.setText("Pending...")
            for c in range(self.table.columnCount()):
                cell = self.table.item(r, c)
                if cell is not None:
                    cell.setForeground(QBrush())
        self.apply_btn.setEnabled(False)
        self._set_controls_enabled(False)
        self.scan_btn.setText("Cancel Scan")
        self.progress_bar.setRange(0, len(self.tracks))
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.status_lbl.setText("Starting ReplayGain scan...")

        self.scan_worker = ReplayGainScanWorker(
            tracks=self.tracks,
            mode=str(self.mode_combo.currentData() or "albums_by_tags"),
            target_lufs=self.lufs_spin.value(),
            true_peak=self.true_peak_cb.isChecked(),
            skip_existing=self.skip_existing_cb.isChecked(),
            engine=self.engine,
        )
        self.scan_worker.progress.connect(self._on_scan_progress)
        self.scan_worker.group_scanned.connect(self._on_group_scanned)
        self.scan_worker.finished_scan.connect(self._on_scan_finished)
        self.scan_worker.error.connect(self._on_scan_error)
        self.scan_worker.start()

    def _on_scan_progress(self, done: int, total: int, label: str):
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(done)
        self.status_lbl.setText(f"{done}/{total} — {label}")

    def _on_group_scanned(self, batch: list[ReplayGainResult]):
        row_map = getattr(self, "_row_by_path", {})
        for res in batch:
            r = row_map.get(res.abs_path)
            if r is None or r >= self.table.rowCount():
                r = self.table.rowCount()
                self.table.insertRow(r)
                row_map[res.abs_path] = r
            vals = [
                res.title,
                res.group_label,
                res.status,
                res.track_gain,
                res.track_peak,
                res.album_gain,
                res.album_peak,
            ]
            is_err = res.status.startswith("Error")
            for c, txt in enumerate(vals):
                item = self.table.item(r, c)
                if item is None:
                    item = QTableWidgetItem(txt)
                    if c >= 3:
                        item.setTextAlignment(
                            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                        )
                    self.table.setItem(r, c, item)
                else:
                    item.setText(txt)
                item.setForeground(QBrush(QColor(210, 60, 60)) if is_err else QBrush())

    def _cleanup_worker(self):
        if self.scan_worker is not None:
            self.scan_worker.wait(3000)
            self.scan_worker.deleteLater()
            self.scan_worker = None

    def _on_scan_finished(self, results: list[ReplayGainResult]):
        was_cancelled = bool(self.scan_worker and self.scan_worker.was_cancelled)
        self._cleanup_worker()
        self.results = list(results)
        if was_cancelled:
            for r in range(self.table.rowCount()):
                st_item = self.table.item(r, 2)
                if st_item is not None and st_item.text() == "Pending...":
                    st_item.setText("Cancelled")
        self.progress_bar.setVisible(False)
        self._set_controls_enabled(True)
        self.scan_btn.setText("Scan")
        self.scan_btn.setEnabled(True)

        ok_count = sum(1 for r in self.results if r.status == "OK")
        skip_count = sum(1 for r in self.results if r.status.startswith("Skipped"))
        err_count = sum(1 for r in self.results if r.status.startswith("Error"))
        prefix = "Scan cancelled — " if was_cancelled else "Scanned "
        parts = [f"{prefix}{ok_count} ready to update"]
        if skip_count:
            parts.append(f"{skip_count} skipped")
        if err_count:
            parts.append(f"{err_count} failed")
        parts.append(f"Target: {int(round(self.lufs_spin.value()))} LUFS")
        parts.append("True Peak" if self.true_peak_cb.isChecked() else "Sample Peak")
        self.status_lbl.setText(" · ".join(parts))
        writable_ok = sum(
            1
            for r in self.results
            if r.status == "OK" and Path(r.abs_path).suffix.lower() not in {".aac", ".dff"}
        )
        self.apply_btn.setEnabled(writable_ok > 0)

    def _on_scan_error(self, msg: str):
        self._cleanup_worker()
        for r in range(self.table.rowCount()):
            st_item = self.table.item(r, 2)
            if st_item is not None and st_item.text() == "Pending...":
                trk = self.tracks[r] if r < len(self.tracks) else None
                st_item.setText(
                    "Tagged" if (trk is not None and track_has_replaygain(trk)) else "Not scanned"
                )
        self.progress_bar.setVisible(False)
        self._set_controls_enabled(True)
        self.scan_btn.setText("Scan")
        self.scan_btn.setEnabled(True)
        self.status_lbl.setText(f"Scan error: {msg}")
        QMessageBox.warning(self, "ReplayGain Scan Error", msg)

    def _on_apply_tags(self):
        changes: dict[str, dict[str, str]] = {}
        for res in self.results:
            if res.status != "OK":
                continue
            if Path(res.abs_path).suffix.lower() in {".aac", ".dff"}:
                continue
            file_map: dict[str, str] = {
                "rg_track_gain": res.track_gain,
                "rg_track_peak": res.track_peak,
            }
            if res.is_album_mode:
                file_map["rg_album_gain"] = res.album_gain
                file_map["rg_album_peak"] = res.album_peak
            changes[res.abs_path] = file_map
        if not changes:
            return
        self._save_options()
        self.per_file_changes = changes
        self.requested_action = "update"
        self.accept()

    def _on_remove_tags(self):
        if self.remove_worker and self.remove_worker.isRunning():
            return
        tagged = [
            t
            for t in self.tracks
            if track_has_replaygain(t)
            and Path(t.abs_path).suffix.lower() not in {".aac", ".dff"}
        ]
        if not tagged:
            return
        ans = QMessageBox.question(
            self,
            "Remove ReplayGain Tags",
            f"Remove all ReplayGain & Peak tags from {len(tagged)} song(s)?\n\n"
            "You can undo this with Ctrl+Z.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.start_remove_tags(tagged)

    def start_remove_tags(self, tagged: list[Track]):
        """Remove ReplayGain tags in-place while keeping this window open for further actions."""
        if not tagged or (self.remove_worker and self.remove_worker.isRunning()):
            return
        self._save_options()
        if self._release_player_cb is not None:
            self._release_player_cb(tagged)

        clear_fields = {
            "rg_track_gain": "",
            "rg_track_peak": "",
            "rg_album_gain": "",
            "rg_album_peak": "",
        }
        self._pending_remove_before = {
            t.abs_path: {k: str(getattr(t, k, "") or "") for k in clear_fields}
            for t in tagged
        }
        self._pending_remove_after = {t.abs_path: dict(clear_fields) for t in tagged}

        self._set_controls_enabled(False)
        self.scan_btn.setEnabled(False)
        self.apply_btn.setEnabled(False)
        self.progress_bar.setRange(0, len(tagged))
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.status_lbl.setText(f"Removing ReplayGain tags from {len(tagged)} song(s)...")

        self.remove_worker = MetadataWriteWorker(
            tracks=tagged,
            library_root=self.library_root,
            per_file_tag_changes=self._pending_remove_after,
        )
        self.remove_worker.progress.connect(
            lambda cur, tot, fn: (
                self.progress_bar.setRange(0, max(1, tot)),
                self.progress_bar.setValue(cur),
                self.status_lbl.setText(f"Removing ({cur}/{tot}): {fn}"),
            )
        )
        self.remove_worker.finished_write.connect(self._on_remove_finished)
        self.remove_worker.start()

    def _cleanup_remove_worker(self):
        if self.remove_worker is not None:
            self.remove_worker.wait(3000)
            self.remove_worker.deleteLater()
            self.remove_worker = None

    def _on_remove_finished(self, updated_pairs: list, errors: list):
        self._cleanup_remove_worker()
        self.progress_bar.setVisible(False)
        if updated_pairs:
            by_old = {old_p: new_trk for old_p, new_trk in updated_pairs}
            self.tracks = [by_old.get(t.abs_path, t) for t in self.tracks]
            succeeded = set(by_old.keys())
            before_ok = {
                k: v for k, v in self._pending_remove_before.items() if k in succeeded
            }
            after_ok = {
                k: v for k, v in self._pending_remove_after.items() if k in succeeded
            }
            self.tags_committed.emit(
                updated_pairs, "Removing ReplayGain Tags", before_ok, after_ok
            )
            self.results = []
            self._populate_initial_rows()
            for r, trk in enumerate(self.tracks):
                if trk.abs_path in succeeded:
                    item = self.table.item(r, 2)
                    if item is not None:
                        item.setText("Removed")

        self._pending_remove_before = {}
        self._pending_remove_after = {}
        self._set_controls_enabled(True)
        self.scan_btn.setEnabled(bool(self.engine))
        self.apply_btn.setEnabled(False)

        if errors:
            self.status_lbl.setText(
                f"Removed from {len(updated_pairs)} song(s) · {len(errors)} failed"
            )
            QMessageBox.warning(
                self,
                "ReplayGain Remove Warnings",
                f"Removed: {len(updated_pairs)}  |  Failed: {len(errors)}\n\n"
                + "\n".join(errors[:10]),
            )
        else:
            self.status_lbl.setText(
                f"Removed ReplayGain tags from {len(updated_pairs)} song(s). Ready to scan again."
            )

    def _cleanup_on_close(self):
        if getattr(self, "_closed_cleaned", False):
            return
        self._closed_cleaned = True
        self._save_options()
        if self.scan_worker is not None:
            w = self.scan_worker
            self.scan_worker = None
            cleanup_qthread(
                w,
                signals=(w.progress, w.group_scanned, w.finished_scan, w.error),
                timeout_ms=3000,
                cancel_fn=w.cancel,
            )
        if self.remove_worker is not None:
            rw = self.remove_worker
            self.remove_worker = None
            cleanup_qthread(
                rw,
                signals=(rw.progress, rw.finished_write),
                timeout_ms=3000,
                cancel_fn=rw.cancel,
            )

    def done(self, result: int):
        self._cleanup_on_close()
        super().done(result)

    def closeEvent(self, event: QCloseEvent):
        self._cleanup_on_close()
        super().closeEvent(event)


class FindDuplicatesDialog(QDialog):
    """Dedicated duplicate-song finder with quality ranking, preview, and safe cleanup."""

    MODE_GROUPS = [
        (
            "Recommended",
            [
                (
                    "Smart (Tags + FLAC Audio)",
                    "smart",
                    "Fast · Matches normalized Artist + Title (±3s) across all formats and checks FLAC audio MD5s even when tags differ.",
                ),
            ],
        ),
        (
            "Tag Matching",
            [
                (
                    "Same Artist + Title (±3s)",
                    "artist_title",
                    "Fast · Matches normalized Artist + Title within ±3s (ignores subtitle/remaster tags; keeps Live, Remix, and Ver. separate).",
                ),
                (
                    "Same Artist + Album + Title",
                    "artist_album_title",
                    "Fast · Finds duplicate copies inside the same album only.",
                ),
                (
                    "Same Title (±3s)",
                    "title_duration",
                    "Fast · Matches by normalized title and length regardless of artist (great for compilations or mismatched artist tags).",
                ),
            ],
        ),
        (
            "Deep Audio & File Matching",
            [
                (
                    "Exact Audio Stream (Ignores Tags)",
                    "exact_audio",
                    "Deep · Compares decoded audio across all formats (FLAC, WAV, ALAC, MP3, Opus, etc.) — completely ignores tags and cover art.",
                ),
                (
                    "Exact Identical Files (SHA-256)",
                    "exact_sha256",
                    "Strict · Matches literal byte-for-byte identical files only (tags and cover art must also match).",
                ),
            ],
        ),
    ]
    MODE_OPTIONS = [
        (label, key)
        for _group_name, items in MODE_GROUPS
        for label, key, _desc in items
    ]
    MODE_DESCRIPTIONS = {
        key: desc
        for _group_name, items in MODE_GROUPS
        for _label, key, desc in items
    }

    tracks_trashed = pyqtSignal(list, list, bool, list)  # (paths, pairs, prune_empty, protected_roots)
    tracks_removed_from_list = pyqtSignal(list)        # list[str] abs_paths

    def __init__(
        self,
        all_tracks: list[Track],
        filtered_tracks: list[Track],
        settings: QSettings,
        library_root: Optional[Path] = None,
        play_track_cb=None,
        stop_player_cb=None,
        release_player_cb=None,
        undo_cb=None,
        redo_cb=None,
        player_bar: Optional[PreviewPlayerBar] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.all_tracks = list(all_tracks)
        self.filtered_tracks = list(filtered_tracks)
        self.settings = settings
        self.library_root = library_root
        self._play_track_cb = play_track_cb
        self._stop_player_cb = stop_player_cb
        self._release_player_cb = release_player_cb
        self._undo_cb = undo_cb
        self._redo_cb = redo_cb
        self._player_bar: Optional[PreviewPlayerBar] = player_bar
        self._dup_scrubbing = False
        self._played_in_dialog = False
        self._trashed_paths: set[str] = set()
        self.scan_worker: Optional[DuplicateScanWorker] = None
        self.trash_worker: Optional[TrashWorker] = None
        self.groups: list[DuplicateGroup] = []
        self._item_to_track: dict[int, Track] = {}

        self.setWindowTitle("Find Duplicate Songs")
        saved_w = int(self.settings.value("dup_dialog_width", 960))
        saved_h = int(self.settings.value("dup_dialog_height", 580))
        self.resize(max(740, saved_w), max(420, saved_h))
        self.setMinimumSize(740, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # --- Top Controls ---
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(8)
        ctrl_row.addWidget(QLabel("Match:"))
        self.mode_combo = QComboBox()
        self.mode_combo.setMinimumWidth(250)
        combo_model = self.mode_combo.model()
        header_font = QFont(self.mode_combo.font())
        header_font.setBold(True)
        header_font.setPointSize(max(8, header_font.pointSize() - 1))
        for g_idx, (group_title, group_items) in enumerate(self.MODE_GROUPS):
            if g_idx > 0:
                self.mode_combo.insertSeparator(self.mode_combo.count())
            hdr_row = self.mode_combo.count()
            self.mode_combo.addItem(f"— {group_title} —", None)
            hdr_item = combo_model.item(hdr_row) if hasattr(combo_model, "item") else None
            if hdr_item is not None:
                hdr_item.setFlags(Qt.ItemFlag.NoItemFlags)
                hdr_item.setFont(header_font)
                hdr_item.setForeground(QBrush(QColor("#667080")))
            for label, key, desc in group_items:
                item_row = self.mode_combo.count()
                self.mode_combo.addItem(label, key)
                self.mode_combo.setItemData(item_row, desc, Qt.ItemDataRole.ToolTipRole)

        saved_mode = self.settings.value("dup_match_mode", "smart", type=str)
        target_idx = self.mode_combo.findData(saved_mode)
        if target_idx < 0:
            target_idx = self.mode_combo.findData("smart")
        if target_idx >= 0:
            self.mode_combo.setCurrentIndex(target_idx)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        ctrl_row.addWidget(self.mode_combo)

        ctrl_row.addWidget(QLabel("Scope:"))
        self.scope_combo = QComboBox()
        self.scope_combo.addItem(f"All Loaded Songs ({len(self.all_tracks)})", "all")
        self.scope_combo.addItem(f"Current Filtered View ({len(self.filtered_tracks)})", "filtered")
        saved_scope = self.settings.value("dup_scope", "all", type=str)
        if saved_scope == "filtered":
            self.scope_combo.setCurrentIndex(1)
        self.scope_combo.currentIndexChanged.connect(lambda _i: self._save_options())
        ctrl_row.addWidget(self.scope_combo)

        self.prune_empty_cb = QCheckBox("Delete empty folders")
        self.prune_empty_cb.setToolTip(
            "After moving duplicates to Trash, delete parent folders that become 100% empty "
            "(never touches your library root or non-empty folders).\n"
            "Press Ctrl+Z in Riffle to restore both the file and its deleted empty parent folder."
        )
        self.prune_empty_cb.setChecked(
            self.settings.value("dup_prune_empty", False, type=bool)
        )
        self.prune_empty_cb.toggled.connect(lambda _c: self._save_options())
        ctrl_row.addWidget(self.prune_empty_cb)

        ctrl_row.addStretch(1)

        self.scan_btn = QPushButton("Scan")
        self.scan_btn.setAutoDefault(False)
        self.scan_btn.setIcon(
            ui_icon("edit-find", QStyle.StandardPixmap.SP_FileDialogContentsView)
        )
        self.scan_btn.clicked.connect(self._on_scan_or_cancel)
        ctrl_row.addWidget(self.scan_btn)
        layout.addLayout(ctrl_row)

        # --- Live Mode Explanation Hint ---
        self.mode_hint_lbl = ElidedLabel("")
        self.mode_hint_lbl.setStyleSheet("color: #5c6670; font-size: 11px; padding-left: 2px;")
        layout.addWidget(self.mode_hint_lbl)
        self._update_mode_hint()

        # --- Status + Inline Progress ---
        prog_row = QHBoxLayout()
        prog_row.setSpacing(8)
        self.status_lbl = ElidedLabel("Choose a match mode and click Scan to find duplicates.")
        prog_row.addWidget(self.status_lbl, 1)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedWidth(180)
        self.progress_bar.setVisible(False)
        prog_row.addWidget(self.progress_bar)
        layout.addLayout(prog_row)

        # --- Grouped Duplicate Tree ---
        self.tree = QTreeWidget()
        self.tree.setColumnCount(8)
        self.tree.setHeaderLabels(
            ["Song / Group", "Artist", "Album", "Format", "Quality", "Length", "Size", "Path"]
        )
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_tree_menu)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.itemChanged.connect(self._on_item_changed)

        hdr = self.tree.header()
        hdr.setMinimumSectionSize(20)
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hdr.setStretchLastSection(False)
        default_widths = {0: 210, 1: 120, 2: 130, 3: 58, 4: 118, 5: 56, 6: 68, 7: 260}
        saved_w_raw = self.settings.value("dup_tree_col_widths", "", type=str)
        saved_w_map: dict[int, int] = {}
        for part in saved_w_raw.split(","):
            if ":" in part:
                k_s, v_s = part.split(":", 1)
                if k_s.strip().isdigit() and v_s.strip().isdigit():
                    wv = int(v_s.strip())
                    if wv >= 20:
                        saved_w_map[int(k_s.strip())] = wv
        for c, dw in default_widths.items():
            self.tree.setColumnWidth(c, saved_w_map.get(c, dw))
        hdr.sectionResized.connect(lambda *_: self._save_options())
        layout.addWidget(self.tree, 1)

        # --- Slim Inline Preview Seekbar (icon-only Play/Pause + Stop + clickable SeekSlider) ---
        preview_row = QHBoxLayout()
        preview_row.setContentsMargins(0, 0, 0, 0)
        preview_row.setSpacing(6)

        self.preview_btn = QToolButton()
        self.preview_btn.setIcon(
            ui_icon("media-playback-start", QStyle.StandardPixmap.SP_MediaPlay)
        )
        self.preview_btn.setToolTip("Play / Pause preview (Space)")
        self.preview_btn.setEnabled(False)
        self.preview_btn.clicked.connect(self._toggle_or_preview_current_item)
        preview_row.addWidget(self.preview_btn)

        self.stop_preview_btn = QToolButton()
        self.stop_preview_btn.setIcon(
            ui_icon("media-playback-stop", QStyle.StandardPixmap.SP_MediaStop)
        )
        self.stop_preview_btn.setToolTip("Stop preview playback")
        self.stop_preview_btn.setEnabled(self._stop_player_cb is not None)
        self.stop_preview_btn.clicked.connect(self._stop_preview)
        preview_row.addWidget(self.stop_preview_btn)

        self.dup_seek_slider = SeekSlider(Qt.Orientation.Horizontal)
        self.dup_seek_slider.setRange(0, 0)
        self.dup_seek_slider.setFixedHeight(14)
        self.dup_seek_slider.setToolTip(
            "Seek (Ctrl+Left/Right: ±2s, Ctrl+Shift+Left/Right: ±5s)"
        )
        self.dup_seek_slider.setStyleSheet(
            "QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: rgba(128,128,128,0.35); }"
            "QSlider::sub-page:horizontal { height: 4px; border-radius: 2px; background: palette(highlight); }"
            "QSlider::handle:horizontal { width: 10px; height: 10px; margin: -3px 0; border-radius: 5px; background: palette(highlight); }"
        )
        self.dup_seek_slider.sliderPressed.connect(self._on_dup_slider_pressed)
        self.dup_seek_slider.sliderMoved.connect(self._on_dup_slider_moved)
        self.dup_seek_slider.sliderReleased.connect(self._on_dup_slider_released)
        self.dup_seek_slider.seek_requested.connect(self._on_dup_seek_to)
        preview_row.addWidget(self.dup_seek_slider, 2)

        self.dup_time_lbl = QLabel("0:00 / 0:00")
        self.dup_time_lbl.setMinimumWidth(82)
        self.dup_time_lbl.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred
        )
        self.dup_time_lbl.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.dup_time_lbl.setStyleSheet("color: #6b7280; font-size: 11px;")
        preview_row.addWidget(self.dup_time_lbl)

        self.dup_now_lbl = ElidedLabel("")
        self.dup_now_lbl.setMinimumWidth(140)
        self.dup_now_lbl.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.dup_now_lbl.setStyleSheet("color: #6b7280; font-size: 11px;")
        preview_row.addWidget(self.dup_now_lbl, 1)

        layout.addLayout(preview_row)

        # --- Bottom Action Bar ---
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self.auto_select_btn = QPushButton("Auto-Select Lower Quality")
        self.auto_select_btn.setAutoDefault(False)
        self.auto_select_btn.setToolTip(
            "Checks lower-quality duplicate copies in each group, always keeping the best copy unchecked"
        )
        self.auto_select_btn.setEnabled(False)
        self.auto_select_btn.clicked.connect(self.auto_select_lower_quality)
        btn_row.addWidget(self.auto_select_btn)

        self.uncheck_btn = QPushButton("Uncheck All")
        self.uncheck_btn.setAutoDefault(False)
        self.uncheck_btn.setEnabled(False)
        self.uncheck_btn.clicked.connect(self.uncheck_all)
        btn_row.addWidget(self.uncheck_btn)

        btn_row.addStretch(1)

        self.remove_list_btn = QPushButton("Remove Checked from List")
        self.remove_list_btn.setAutoDefault(False)
        self.remove_list_btn.setToolTip(
            "Remove checked songs from Riffle's main list only (files on disk stay untouched; undoable with Ctrl+Z)"
        )
        self.remove_list_btn.setEnabled(False)
        self.remove_list_btn.clicked.connect(self.remove_checked_from_list)
        btn_row.addWidget(self.remove_list_btn)

        self.trash_btn = QPushButton("Move Checked to Trash...")
        self.trash_btn.setAutoDefault(False)
        self.trash_btn.setIcon(ui_icon("user-trash", QStyle.StandardPixmap.SP_TrashIcon))
        self.trash_btn.setEnabled(False)
        self.trash_btn.clicked.connect(self._on_trash_checked)
        btn_row.addWidget(self.trash_btn)

        self.close_btn = QPushButton("Close")
        self.close_btn.setAutoDefault(False)
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.close_btn)
        layout.addLayout(btn_row)

        self.tree.currentItemChanged.connect(self._update_button_states)

        if self._undo_cb is not None:
            def _safe_dup_undo():
                if (self.scan_worker and self.scan_worker.isRunning()) or (
                    self.trash_worker and self.trash_worker.isRunning()
                ):
                    return
                self._undo_cb()
            QShortcut(QKeySequence("Ctrl+Z"), self).activated.connect(_safe_dup_undo)
        if self._redo_cb is not None:
            def _safe_dup_redo():
                if (self.scan_worker and self.scan_worker.isRunning()) or (
                    self.trash_worker and self.trash_worker.isRunning()
                ):
                    return
                self._redo_cb()
            QShortcut(QKeySequence("Ctrl+Y"), self).activated.connect(_safe_dup_redo)
            QShortcut(QKeySequence("Ctrl+Shift+Z"), self).activated.connect(_safe_dup_redo)

        # Matching media transport shortcuts inside Duplicate Finder
        QShortcut(QKeySequence(Qt.Key.Key_Space), self).activated.connect(
            self._toggle_or_preview_current_item
        )
        QShortcut(QKeySequence("Shift+Space"), self).activated.connect(
            self._stop_preview
        )
        QShortcut(QKeySequence("Ctrl+Left"), self).activated.connect(
            lambda: self._seek_preview(-2000)
        )
        QShortcut(QKeySequence("Ctrl+Right"), self).activated.connect(
            lambda: self._seek_preview(2000)
        )
        QShortcut(QKeySequence("Ctrl+Shift+Left"), self).activated.connect(
            lambda: self._seek_preview(-5000)
        )
        QShortcut(QKeySequence("Ctrl+Shift+Right"), self).activated.connect(
            lambda: self._seek_preview(5000)
        )
        QShortcut(QKeySequence("Ctrl+Up"), self).activated.connect(
            lambda: self._adjust_preview_volume(5)
        )
        QShortcut(QKeySequence("Ctrl+Down"), self).activated.connect(
            lambda: self._adjust_preview_volume(-5)
        )

        self._preview_sync_timer = QTimer(self)
        self._preview_sync_timer.setInterval(150)
        self._preview_sync_timer.timeout.connect(self._sync_preview_bar)
        self.finished.connect(self._on_dialog_finished)
        if self._player_bar is not None:
            self._preview_sync_timer.start()
            self._sync_preview_bar()

    def _update_mode_hint(self):
        mode_key = str(self.mode_combo.currentData() or "smart")
        desc = self.MODE_DESCRIPTIONS.get(mode_key, "")
        if hasattr(self, "mode_hint_lbl"):
            self.mode_hint_lbl.setText(desc)
        self.mode_combo.setToolTip(desc)

    def _on_mode_changed(self, _index: int):
        self._update_mode_hint()
        self._save_options()

    def _save_options(self):
        mode_val = self.mode_combo.currentData()
        if mode_val:
            self.settings.setValue("dup_match_mode", mode_val)
        self.settings.setValue("dup_scope", self.scope_combo.currentData())
        self.settings.setValue("dup_prune_empty", self.prune_empty_cb.isChecked())
        widths = ",".join(
            f"{c}:{self.tree.columnWidth(c)}"
            for c in range(self.tree.columnCount())
            if self.tree.columnWidth(c) >= 20
        )
        self.settings.setValue("dup_tree_col_widths", widths)
        self.settings.setValue("dup_dialog_width", self.width())
        self.settings.setValue("dup_dialog_height", self.height())
        self.settings.sync()

    def _active_scope_tracks(self) -> list[Track]:
        if self.scope_combo.currentData() == "filtered":
            return self.filtered_tracks
        return self.all_tracks

    def _on_scan_or_cancel(self):
        if self.scan_worker and self.scan_worker.isRunning():
            self.scan_btn.setEnabled(False)
            self.status_lbl.setText("Cancelling duplicate scan...")
            self.scan_worker.cancel()
            return
        self.start_scan()

    def start_scan(self):
        if self.trash_worker and self.trash_worker.isRunning():
            return
        tracks = self._active_scope_tracks()
        if len(tracks) < 2:
            self.tree.clear()
            self.groups = []
            self.status_lbl.setText("Need at least 2 songs to search for duplicates.")
            self._update_button_states()
            return
        self._save_options()
        self.tree.clear()
        self._item_to_track.clear()
        self.groups = []
        self.mode_combo.setEnabled(False)
        self.scope_combo.setEnabled(False)
        self.scan_btn.setText("Cancel")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(True)
        self.status_lbl.setText(f"Scanning {len(tracks)} song(s) for duplicates...")
        self._update_button_states()

        self.scan_worker = DuplicateScanWorker(
            tracks=tracks,
            mode=str(self.mode_combo.currentData() or "smart"),
        )
        self.scan_worker.progress.connect(self._on_scan_progress)
        self.scan_worker.finished_scan.connect(self._on_scan_finished)
        self.scan_worker.error.connect(self._on_scan_error)
        self.scan_worker.start()

    def _on_scan_progress(self, cur: int, tot: int, label: str):
        self.progress_bar.setRange(0, max(1, tot))
        self.progress_bar.setValue(cur)
        self.status_lbl.setText(f"{cur}/{tot} — {label}")

    def _cleanup_scan_worker(self):
        if self.scan_worker is not None:
            self.scan_worker.wait(3000)
            self.scan_worker.deleteLater()
            self.scan_worker = None

    def _on_scan_finished(self, groups: list[DuplicateGroup]):
        was_cancelled = bool(self.scan_worker and self.scan_worker.was_cancelled)
        self._cleanup_scan_worker()
        self.progress_bar.setVisible(False)
        self.mode_combo.setEnabled(True)
        self.scope_combo.setEnabled(True)
        self.scan_btn.setText("Scan")
        self.scan_btn.setEnabled(True)

        self.groups = list(groups)
        self._populate_tree()
        if was_cancelled:
            self.status_lbl.setText("Duplicate scan cancelled.")
        elif not self.groups:
            self.status_lbl.setText("No duplicate songs found for the selected mode.")
        else:
            total_songs = sum(len(g.tracks) for g in self.groups)
            rec_bytes = sum(g.recoverable_bytes for g in self.groups)
            self.status_lbl.setText(
                f"Found {len(self.groups)} duplicate group(s) ({total_songs} songs) · "
                f"{format_size(rec_bytes)} recoverable"
            )
        self._update_button_states()

    def _on_scan_error(self, msg: str):
        self._cleanup_scan_worker()
        self.progress_bar.setVisible(False)
        self.mode_combo.setEnabled(True)
        self.scope_combo.setEnabled(True)
        self.scan_btn.setText("Scan")
        self.scan_btn.setEnabled(True)
        self.status_lbl.setText(f"Scan error: {msg}")
        QMessageBox.warning(self, "Duplicate Scan Error", msg)

    def _populate_tree(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        self._item_to_track.clear()

        bold_font = QFont()
        bold_font.setBold(True)
        is_dark = QApplication.palette().color(QPalette.ColorRole.Base).lightness() < 128
        grp_bg = QBrush(QColor(48, 56, 70) if is_dark else QColor(235, 241, 250))
        best_fg = QBrush(QColor(110, 220, 150) if is_dark else QColor(15, 118, 62))

        for grp in self.groups:
            parent_item = QTreeWidgetItem(self.tree)
            parent_item.setData(0, Qt.ItemDataRole.UserRole, grp.label)
            reason_part = f" · Best: {grp.best_reason}" if grp.best_reason else ""
            parent_item.setText(
                0,
                f"{grp.label}  ({len(grp.tracks)} copies · {format_size(grp.recoverable_bytes)} extra{reason_part})",
            )
            if grp.best_reason:
                parent_item.setToolTip(0, f"Best copy chosen by: {grp.best_reason}")
            parent_item.setFirstColumnSpanned(True)
            parent_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            parent_item.setFont(0, bold_font)
            parent_item.setBackground(0, grp_bg)

            for trk in grp.tracks:
                is_best = trk.abs_path == grp.best_abs_path
                child = QTreeWidgetItem(parent_item)
                child.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                child.setCheckState(0, Qt.CheckState.Unchecked)
                title_disp = trk.title or Path(trk.abs_path).name
                if is_best:
                    title_disp = f"★ Best · {title_disp}"
                spec = format_sample_spec(trk)
                br = f"{trk.bitrate} kbps" if trk.bitrate > 0 else ""
                qual_disp = " · ".join(p for p in (spec, br) if p)

                child.setText(0, title_disp)
                child.setText(1, trk.artist)
                child.setText(2, trk.album)
                child.setText(3, trk.fmt)
                child.setText(4, qual_disp)
                child.setText(5, format_duration(trk.duration))
                child.setText(6, format_size(trk.size))
                child.setText(7, trk.abs_path)
                child.setToolTip(7, trk.abs_path)
                if is_best and grp.best_reason:
                    best_tip = f"Chosen as Best: {grp.best_reason}"
                    for col_t in (0, 3, 4):
                        child.setToolTip(col_t, best_tip)
                child.setData(0, Qt.ItemDataRole.UserRole, trk.abs_path)
                child.setData(0, Qt.ItemDataRole.UserRole + 1, is_best)
                for col_r in (3, 5, 6):
                    child.setTextAlignment(
                        col_r, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    )
                if is_best:
                    child.setForeground(0, best_fg)
                self._item_to_track[id(child)] = trk

            parent_item.setExpanded(True)
        self.tree.blockSignals(False)

    def _iter_child_items(self):
        for i in range(self.tree.topLevelItemCount()):
            parent_item = self.tree.topLevelItem(i)
            for j in range(parent_item.childCount()):
                yield parent_item, parent_item.child(j)

    def checked_tracks(self) -> list[Track]:
        out: list[Track] = []
        for _p, child in self._iter_child_items():
            if child.checkState(0) == Qt.CheckState.Checked:
                trk = self._item_to_track.get(id(child))
                if trk is not None and trk.abs_path not in self._trashed_paths:
                    out.append(trk)
        return out

    def auto_select_lower_quality(self):
        self.tree.blockSignals(True)
        for i in range(self.tree.topLevelItemCount()):
            parent_item = self.tree.topLevelItem(i)
            active_children = [
                parent_item.child(j)
                for j in range(parent_item.childCount())
                if parent_item.child(j).data(0, Qt.ItemDataRole.UserRole) not in self._trashed_paths
            ]
            if len(active_children) < 2:
                continue
            best_item = active_children[0]
            for ch in active_children:
                if bool(ch.data(0, Qt.ItemDataRole.UserRole + 1)):
                    best_item = ch
                    break
            for ch in active_children:
                ch.setCheckState(
                    0,
                    Qt.CheckState.Unchecked if ch is best_item else Qt.CheckState.Checked,
                )
        self.tree.blockSignals(False)
        self._update_button_states()

    def uncheck_all(self):
        self.tree.blockSignals(True)
        for _p, child in self._iter_child_items():
            child.setCheckState(0, Qt.CheckState.Unchecked)
        self.tree.blockSignals(False)
        self._update_button_states()

    def keep_only_item(self, target_child: QTreeWidgetItem):
        parent_item = target_child.parent()
        if parent_item is None:
            return
        self.tree.blockSignals(True)
        for j in range(parent_item.childCount()):
            ch = parent_item.child(j)
            p = ch.data(0, Qt.ItemDataRole.UserRole)
            if p in self._trashed_paths:
                ch.setCheckState(0, Qt.CheckState.Unchecked)
                continue
            ch.setCheckState(
                0,
                Qt.CheckState.Unchecked if ch is target_child else Qt.CheckState.Checked,
            )
        self.tree.blockSignals(False)
        self._update_button_states()

    def _on_item_changed(self, _item: QTreeWidgetItem, _col: int):
        self._update_button_states()

    def _update_button_states(self, *_args):
        has_groups = self.tree.topLevelItemCount() > 0
        checked = self.checked_tracks()
        scan_busy = bool(self.scan_worker and self.scan_worker.isRunning())
        trash_busy = bool(self.trash_worker and self.trash_worker.isRunning())
        busy = scan_busy or trash_busy
        if not scan_busy:
            self.scan_btn.setEnabled(not trash_busy)
            self.mode_combo.setEnabled(not trash_busy)
            self.scope_combo.setEnabled(not trash_busy)
        self.auto_select_btn.setEnabled(has_groups and not busy)
        self.uncheck_btn.setEnabled(bool(checked) and not busy)
        cur = self.tree.currentItem()
        cur_trk = self._item_to_track.get(id(cur)) if cur is not None else None
        is_cur_trashed = cur_trk is not None and cur_trk.abs_path in self._trashed_paths
        has_active_preview = (
            self._player_bar is not None and self._player_bar.current_track is not None
        )
        self.preview_btn.setEnabled(
            (cur_trk is not None and not is_cur_trashed and self._play_track_cb is not None)
            or has_active_preview
        )
        self.remove_list_btn.setEnabled(bool(checked) and not busy)
        self.trash_btn.setEnabled(bool(checked) and not busy)
        if checked:
            total_sz = sum(max(0, t.size) for t in checked)
            self.trash_btn.setText(f"Move {len(checked)} to Trash ({format_size(total_sz)})...")
        else:
            self.trash_btn.setText("Move Checked to Trash...")

    def _on_item_double_clicked(self, item: QTreeWidgetItem, _col: int):
        trk = self._item_to_track.get(id(item))
        if (
            trk is not None
            and trk.abs_path not in self._trashed_paths
            and self._play_track_cb is not None
        ):
            self._played_in_dialog = True
            self._play_track_cb(trk)

    def _preview_current_item(self):
        cur = self.tree.currentItem()
        if cur is not None:
            self._on_item_double_clicked(cur, 0)
            self._sync_preview_bar()

    def _toggle_or_preview_current_item(self):
        cur = self.tree.currentItem()
        cur_trk = self._item_to_track.get(id(cur)) if cur is not None else None
        pb = self._player_bar
        if pb is not None and pb.current_track is not None:
            if cur_trk is None or pb.current_track.abs_path == cur_trk.abs_path:
                self._played_in_dialog = True
                pb.toggle_play_pause()
                self._sync_preview_bar()
                return
        if cur_trk is not None and cur_trk.abs_path not in self._trashed_paths:
            self._preview_current_item()

    def _stop_preview(self):
        self._played_in_dialog = False
        if self._stop_player_cb is not None:
            self._stop_player_cb()
        elif self._player_bar is not None:
            self._player_bar.stop_and_hide()
        self._sync_preview_bar()

    def _seek_preview(self, delta_ms: int):
        if self._player_bar is not None:
            if self._player_bar.seek_relative(delta_ms):
                self._sync_preview_bar()

    def _adjust_preview_volume(self, delta: int):
        if self._player_bar is not None:
            self._player_bar.adjust_volume(delta)

    def _on_dup_slider_pressed(self):
        self._dup_scrubbing = True

    def _on_dup_slider_moved(self, pos_ms: int):
        dur = self.dup_seek_slider.maximum()
        self.dup_time_lbl.setText(f"{_fmt_ms(pos_ms)} / {_fmt_ms(dur)}")

    def _on_dup_slider_released(self):
        self._dup_scrubbing = False
        self._on_dup_seek_to(self.dup_seek_slider.value())

    def _on_dup_seek_to(self, pos_ms: int):
        if self._player_bar is not None and self._player_bar.current_track is not None:
            self._player_bar._seek_to(pos_ms)
            self._player_bar.seek_slider.setValue(pos_ms)
            self._sync_preview_bar()

    def _sync_preview_bar(self):
        pb = self._player_bar
        if pb is None or pb.current_track is None:
            if not self._dup_scrubbing:
                self.dup_seek_slider.setRange(0, 0)
                self.dup_time_lbl.setText("0:00 / 0:00")
            self.dup_now_lbl.set_full_text("")
            self.preview_btn.setIcon(
                ui_icon("media-playback-start", QStyle.StandardPixmap.SP_MediaPlay)
            )
            return
        trk = pb.current_track
        dur_ms = pb._duration_ms
        if dur_ms <= 0 and trk.duration > 0:
            dur_ms = int(trk.duration * 1000)
        pos_ms = pb.player.position() if pb.player is not None else 0
        if not self._dup_scrubbing:
            if self.dup_seek_slider.maximum() != dur_ms:
                self.dup_seek_slider.setRange(0, max(0, dur_ms))
            self.dup_seek_slider.setValue(max(0, min(pos_ms, max(0, dur_ms))))
            self.dup_time_lbl.setText(f"{_fmt_ms(pos_ms)} / {_fmt_ms(dur_ms)}")
        spec = format_sample_spec(trk)
        tag = f" [{trk.fmt}{f' · {spec}' if spec else ''}]" if trk.fmt else ""
        self.dup_now_lbl.set_full_text(f"{trk.title or Path(trk.abs_path).name}{tag}")
        from PyQt6.QtMultimedia import QMediaPlayer

        is_playing = (
            pb.player is not None
            and pb.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        )
        if is_playing:
            self.preview_btn.setIcon(
                ui_icon("media-playback-pause", QStyle.StandardPixmap.SP_MediaPause)
            )
        else:
            self.preview_btn.setIcon(
                ui_icon("media-playback-start", QStyle.StandardPixmap.SP_MediaPlay)
            )

    def _on_dialog_finished(self, _result: int = 0):
        if hasattr(self, "_preview_sync_timer"):
            self._preview_sync_timer.stop()
        if self._played_in_dialog and self._player_bar is not None:
            player = self._player_bar.player
            if player is not None:
                from PyQt6.QtMultimedia import QMediaPlayer

                if player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                    player.pause()
            self._played_in_dialog = False

    def _play_track_from_menu(self, trk: Track):
        if self._play_track_cb is not None:
            self._played_in_dialog = True
            self._play_track_cb(trk)
            self._sync_preview_bar()

    def _show_tree_menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is None:
            return
        trk = self._item_to_track.get(id(item))
        if trk is None or trk.abs_path in self._trashed_paths:
            return
        menu = QMenu(self)
        if self._play_track_cb is not None:
            play_act = QAction("Play Preview", menu)
            play_act.setIcon(
                ui_icon("media-playback-start", QStyle.StandardPixmap.SP_MediaPlay)
            )
            play_act.triggered.connect(lambda: self._play_track_from_menu(trk))
            menu.addAction(play_act)

        keep_act = QAction("Keep Only This Copy (Check Others in Group)", menu)
        keep_act.triggered.connect(lambda: self.keep_only_item(item))
        menu.addAction(keep_act)

        reveal_act = QAction("Open Containing Folder", menu)
        reveal_act.setIcon(ui_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon))
        reveal_act.triggered.connect(lambda: reveal_file_in_file_manager(Path(trk.abs_path)))
        menu.addAction(reveal_act)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _refresh_group_header(self, parent_item: QTreeWidgetItem):
        base_label = str(parent_item.data(0, Qt.ItemDataRole.UserRole) or "")
        active_tracks: list[Track] = []
        trashed_count = 0
        for j in range(parent_item.childCount()):
            ch = parent_item.child(j)
            p = ch.data(0, Qt.ItemDataRole.UserRole)
            trk = self._item_to_track.get(id(ch))
            if p in self._trashed_paths:
                trashed_count += 1
            elif trk is not None:
                active_tracks.append(trk)
        extra_sz = sum(max(0, t.size) for t in active_tracks[1:])
        parts = [f"{len(active_tracks)} copies"]
        if extra_sz > 0:
            parts.append(f"{format_size(extra_sz)} extra")
        if trashed_count:
            parts.append(f"{trashed_count} trashed")
        parent_item.setText(0, f"{base_label}  ({' · '.join(parts)})")

    def _mark_paths_trashed_in_tree(self, trashed_set: set[str]):
        self._trashed_paths.update(trashed_set)
        self.all_tracks = [t for t in self.all_tracks if t.abs_path not in trashed_set]
        self.filtered_tracks = [t for t in self.filtered_tracks if t.abs_path not in trashed_set]
        is_dark = QApplication.palette().color(QPalette.ColorRole.Base).lightness() < 128
        bg_brush = QBrush(QColor(96, 30, 36) if is_dark else QColor(255, 210, 214))
        fg_brush = QBrush(QColor(255, 168, 168) if is_dark else QColor(155, 18, 30))

        self.tree.blockSignals(True)
        for i in range(self.tree.topLevelItemCount()):
            parent_item = self.tree.topLevelItem(i)
            touched = False
            for j in range(parent_item.childCount()):
                ch = parent_item.child(j)
                p = ch.data(0, Qt.ItemDataRole.UserRole)
                if p in trashed_set:
                    touched = True
                    ch.setCheckState(0, Qt.CheckState.Unchecked)
                    ch.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    cur_txt = ch.text(0)
                    if not cur_txt.startswith("[Moved to Trash] "):
                        ch.setText(0, f"[Moved to Trash] {cur_txt}")
                    for col_i in range(self.tree.columnCount()):
                        ch.setBackground(col_i, bg_brush)
                        ch.setForeground(col_i, fg_brush)
            if touched:
                self._refresh_group_header(parent_item)
        self.tree.blockSignals(False)
        self._update_button_states()

    def unmark_paths_restored_in_tree(self, restored_set: set[str]):
        """Clear [Moved to Trash] styling inside the Duplicate Finder tree after Ctrl+Z Undo."""
        if not restored_set:
            return
        self._trashed_paths.difference_update(restored_set)
        saved_map: dict[str, Track] = getattr(self, "_removed_tracks_by_path", {})
        for rp in restored_set:
            trk = saved_map.pop(rp, None)
            if trk is not None:
                if all(t.abs_path != trk.abs_path for t in self.all_tracks):
                    self.all_tracks.append(trk)
                if all(t.abs_path != trk.abs_path for t in self.filtered_tracks):
                    self.filtered_tracks.append(trk)
        is_dark = QApplication.palette().color(QPalette.ColorRole.Base).lightness() < 128
        best_fg = QBrush(QColor(110, 220, 150) if is_dark else QColor(15, 118, 62))
        clear_brush = QBrush()

        self.tree.blockSignals(True)
        for i in range(self.tree.topLevelItemCount()):
            parent_item = self.tree.topLevelItem(i)
            touched = False
            for j in range(parent_item.childCount()):
                ch = parent_item.child(j)
                p = ch.data(0, Qt.ItemDataRole.UserRole)
                if p in restored_set:
                    touched = True
                    ch.setFlags(
                        Qt.ItemFlag.ItemIsEnabled
                        | Qt.ItemFlag.ItemIsSelectable
                        | Qt.ItemFlag.ItemIsUserCheckable
                    )
                    ch.setCheckState(0, Qt.CheckState.Unchecked)
                    cur_txt = ch.text(0)
                    if cur_txt.startswith("[Moved to Trash] "):
                        ch.setText(0, cur_txt[len("[Moved to Trash] ") :])
                    is_best = bool(ch.data(0, Qt.ItemDataRole.UserRole + 1))
                    for col_i in range(self.tree.columnCount()):
                        ch.setBackground(col_i, clear_brush)
                        ch.setForeground(col_i, best_fg if (col_i == 0 and is_best) else clear_brush)
                    trk = self._item_to_track.get(id(ch))
                    if trk is not None:
                        if all(t.abs_path != trk.abs_path for t in self.all_tracks):
                            self.all_tracks.append(trk)
                        if all(t.abs_path != trk.abs_path for t in self.filtered_tracks):
                            self.filtered_tracks.append(trk)
            if touched:
                self._refresh_group_header(parent_item)
        self.tree.blockSignals(False)
        self.status_lbl.setText(f"Restored {len(restored_set)} file(s) from System Trash.")
        self._update_button_states()

    def _prune_paths_from_tree(self, removed_paths: set[str]):
        if not hasattr(self, "_removed_tracks_by_path"):
            self._removed_tracks_by_path = {}
        for t in self.all_tracks:
            if t.abs_path in removed_paths:
                self._removed_tracks_by_path[t.abs_path] = t
        self.all_tracks = [t for t in self.all_tracks if t.abs_path not in removed_paths]
        self.filtered_tracks = [t for t in self.filtered_tracks if t.abs_path not in removed_paths]
        self.tree.blockSignals(True)
        for i in range(self.tree.topLevelItemCount() - 1, -1, -1):
            parent_item = self.tree.topLevelItem(i)
            for j in range(parent_item.childCount() - 1, -1, -1):
                ch = parent_item.child(j)
                p = ch.data(0, Qt.ItemDataRole.UserRole)
                if p in removed_paths:
                    self._item_to_track.pop(id(ch), None)
                    parent_item.removeChild(ch)
            if parent_item.childCount() < 2:
                for j in range(parent_item.childCount()):
                    self._item_to_track.pop(id(parent_item.child(j)), None)
                self.tree.takeTopLevelItem(i)
            else:
                self._refresh_group_header(parent_item)
        self.tree.blockSignals(False)
        self._update_button_states()

    def remove_checked_from_list(self):
        checked = self.checked_tracks()
        if not checked:
            return
        paths = [t.abs_path for t in checked]
        self.tracks_removed_from_list.emit(paths)
        self._prune_paths_from_tree(set(paths))
        self.status_lbl.setText(
            f"Removed {len(paths)} song(s) from Riffle's list (files untouched on disk)."
        )

    def _groups_fully_checked(self) -> int:
        full_count = 0
        for i in range(self.tree.topLevelItemCount()):
            p = self.tree.topLevelItem(i)
            active = [
                p.child(j)
                for j in range(p.childCount())
                if p.child(j).data(0, Qt.ItemDataRole.UserRole) not in self._trashed_paths
            ]
            if active and all(ch.checkState(0) == Qt.CheckState.Checked for ch in active):
                full_count += 1
        return full_count

    def _on_trash_checked(self):
        checked = self.checked_tracks()
        if not checked or (self.trash_worker and self.trash_worker.isRunning()):
            return
        total_sz = sum(max(0, t.size) for t in checked)
        extra_warn = ""
        full_grps = self._groups_fully_checked()
        if full_grps > 0:
            extra_warn = (
                f"\n\nWARNING: In {full_grps} group(s), ALL copies are checked "
                "(no copy would remain in those groups)!"
            )
        prune_note = (
            "\nEmpty parent folders left behind will also be deleted."
            if self.prune_empty_cb.isChecked()
            else ""
        )
        ans = QMessageBox.question(
            self,
            "Move Duplicates to Trash",
            f"Move {len(checked)} checked duplicate file(s) ({format_size(total_sz)}) "
            f"to System Trash?{extra_warn}{prune_note}\n\n"
            "Files can be restored from your OS Trash.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        if self._release_player_cb is not None:
            self._release_player_cb(checked)

        self.progress_bar.setRange(0, len(checked))
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.status_lbl.setText(f"Moving {len(checked)} file(s) to Trash...")
        self.trash_worker = TrashWorker(checked)
        self.trash_worker.progress.connect(
            lambda cur, tot, fn: (
                self.progress_bar.setRange(0, max(1, tot)),
                self.progress_bar.setValue(cur),
                self.status_lbl.setText(f"Trashing ({cur}/{tot}): {fn}"),
            )
        )
        self.trash_worker.finished_trash.connect(self._on_trash_finished)
        self.trash_worker.start()
        self._update_button_states()

    def _cleanup_trash_worker(self):
        if self.trash_worker is not None:
            self.trash_worker.wait(3000)
            self.trash_worker.deleteLater()
            self.trash_worker = None

    def _on_trash_finished(self, trashed: int, failed: int, errors: list, trashed_paths: list):
        trashed_pairs = (
            list(self.trash_worker.trashed_pairs) if self.trash_worker is not None else []
        )
        self._cleanup_trash_worker()
        self.progress_bar.setVisible(False)
        pruned_dirs: list[Path] = []
        prune_empty = self.prune_empty_cb.isChecked()
        protected = [self.library_root] if self.library_root is not None else []
        if trashed_paths:
            self._mark_paths_trashed_in_tree(set(trashed_paths))
            if prune_empty:
                pruned_dirs = prune_empty_dirs(
                    [Path(p).parent for p in trashed_paths],
                    protected_roots=protected,
                )
            self.tracks_trashed.emit(
                trashed_paths,
                trashed_pairs,
                prune_empty,
                [str(p) for p in protected],
            )
        pruned_txt = f" · Removed {len(pruned_dirs)} empty folder(s)" if pruned_dirs else ""
        if errors or failed:
            self.status_lbl.setText(
                f"Moved {trashed} to Trash{pruned_txt} · {failed} failed"
            )
            QMessageBox.warning(
                self,
                "Trash Warnings",
                f"Trashed: {trashed}  |  Failed: {failed}\n\n"
                + "\n".join(errors[:10]),
            )
        else:
            self.status_lbl.setText(
                f"Moved {trashed} duplicate file(s) to System Trash{pruned_txt}."
            )
        self._update_button_states()

    def _cleanup_on_close(self):
        if getattr(self, "_closed_cleaned", False):
            return
        self._closed_cleaned = True
        self._on_dialog_finished()
        self._save_options()
        if self.scan_worker is not None:
            w = self.scan_worker
            self.scan_worker = None
            cleanup_qthread(
                w,
                signals=(w.progress, w.finished_scan, w.error),
                timeout_ms=3000,
                cancel_fn=w.cancel,
            )
        if self.trash_worker is not None:
            tw = self.trash_worker
            self.trash_worker = None
            cleanup_qthread(
                tw,
                signals=(tw.progress, tw.finished_trash),
                timeout_ms=3000,
                cancel_fn=tw.cancel,
            )

    def done(self, result: int):
        self._cleanup_on_close()
        super().done(result)

    def closeEvent(self, event: QCloseEvent):
        self._cleanup_on_close()
        super().closeEvent(event)


class FolderCleanerDialog(QDialog):
    """Safety-first Junk & Empty Folder Cleaner with OS Trash and full Ctrl+Z/Ctrl+Y Undo."""

    clean_committed = pyqtSignal(list, list, list)  # (trashed_pairs, removed_empty_dirs, protected_roots)

    def __init__(
        self,
        initial_root: str,
        settings: QSettings,
        undo_cb=None,
        redo_cb=None,
        parent=None,
    ):
        super().__init__(parent)
        self.settings = settings
        self._undo_cb = undo_cb
        self._redo_cb = redo_cb
        self.scan_worker: Optional[CleanScanWorker] = None
        self.exec_worker: Optional[CleanExecuteWorker] = None
        self.candidates: list[CleanCandidate] = []
        self._item_to_cand: dict[int, CleanCandidate] = {}

        self.setWindowTitle("Clean Junk & Empty Folders")
        saved_w = int(self.settings.value("cleaner_dialog_width", 900))
        saved_h = int(self.settings.value("cleaner_dialog_height", 560))
        self.resize(max(700, saved_w), max(400, saved_h))
        self.setMinimumSize(700, 400)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # --- Row 1: Target Folder ---
        folder_row = QHBoxLayout()
        folder_row.setSpacing(6)
        folder_row.addWidget(QLabel("Folder:"))
        self.root_edit = QLineEdit(initial_root or "")
        self.root_edit.setPlaceholderText("Choose a music folder to scan for junk & empty folders...")
        folder_row.addWidget(self.root_edit, 1)
        browse_btn = QPushButton()
        browse_btn.setAutoDefault(False)
        browse_btn.setIcon(ui_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon))
        browse_btn.setToolTip("Browse Folder...")
        browse_btn.setFixedWidth(30)
        browse_btn.clicked.connect(self._browse_folder)
        folder_row.addWidget(browse_btn)
        layout.addLayout(folder_row)

        # --- Row 2: Category Checkboxes + Scan ---
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(10)
        self.empty_cb = QCheckBox("Empty Folders")
        self.empty_cb.setToolTip("Folders containing 0 files (checked by default)")
        self.empty_cb.setChecked(self.settings.value("cleaner_inc_empty", True, type=bool))
        self.empty_cb.toggled.connect(lambda _c: self._save_options())
        ctrl_row.addWidget(self.empty_cb)

        self.junk_cb = QCheckBox("OS / Temp Junk Files")
        self.junk_cb.setToolTip(
            ".DS_Store, Thumbs.db, ehthumbs.db, ._* (macOS), *.tmp, *.part, *.crdownload\n"
            "(Never touches folder settings like .directory / desktop.ini / .desktop, album art, or .lrc)"
        )
        self.junk_cb.setChecked(self.settings.value("cleaner_inc_junk", True, type=bool))
        self.junk_cb.toggled.connect(lambda _c: self._save_options())
        ctrl_row.addWidget(self.junk_cb)

        self.orphan_cb = QCheckBox("Orphan (Audio-less) Folders")
        self.orphan_cb.setToolTip(
            "Folders with NO audio files anywhere inside, only leftover non-audio files.\n"
            "Always unchecked by default for safety — inspect before cleaning."
        )
        self.orphan_cb.setChecked(self.settings.value("cleaner_inc_orphan", True, type=bool))
        self.orphan_cb.toggled.connect(lambda _c: self._save_options())
        ctrl_row.addWidget(self.orphan_cb)

        ctrl_row.addStretch(1)

        self.scan_btn = QPushButton("Scan")
        self.scan_btn.setAutoDefault(False)
        self.scan_btn.setIcon(
            ui_icon("system-search", QStyle.StandardPixmap.SP_BrowserReload)
        )
        self.scan_btn.clicked.connect(self._on_scan_or_cancel)
        ctrl_row.addWidget(self.scan_btn)
        layout.addLayout(ctrl_row)

        # --- Inline Progress + Status ---
        prog_row = QHBoxLayout()
        prog_row.setSpacing(8)
        self.status_lbl = ElidedLabel(
            "Safety-first: audio files are never touched, junk/orphan items go to OS Trash, and Ctrl+Z restores everything."
        )
        prog_row.addWidget(self.status_lbl, 1)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedWidth(180)
        self.progress_bar.setVisible(False)
        prog_row.addWidget(self.progress_bar)
        layout.addLayout(prog_row)

        # --- Grouped Preview Tree ---
        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Item / Category", "Contents / Details", "Size", "Path"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_tree_menu)
        self.tree.itemChanged.connect(self._update_button_states)

        hdr = self.tree.header()
        hdr.setMinimumSectionSize(20)
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hdr.setStretchLastSection(False)
        default_widths = {0: 230, 1: 250, 2: 76, 3: 320}
        saved_w_raw = self.settings.value("cleaner_tree_col_widths", "", type=str)
        saved_w_map: dict[int, int] = {}
        for part in saved_w_raw.split(","):
            if ":" in part:
                k_s, v_s = part.split(":", 1)
                if k_s.strip().isdigit() and v_s.strip().isdigit():
                    wv = int(v_s.strip())
                    if wv >= 20:
                        saved_w_map[int(k_s.strip())] = wv
        for c, dw in default_widths.items():
            self.tree.setColumnWidth(c, saved_w_map.get(c, dw))
        hdr.sectionResized.connect(lambda *_: self._save_options())
        layout.addWidget(self.tree, 1)

        # --- Bottom Action Bar ---
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.select_safe_btn = QPushButton("Select Safe (Empty + OS Junk)")
        self.select_safe_btn.setAutoDefault(False)
        self.select_safe_btn.setEnabled(False)
        self.select_safe_btn.clicked.connect(self.select_safe_items)
        btn_row.addWidget(self.select_safe_btn)

        self.uncheck_btn = QPushButton("Uncheck All")
        self.uncheck_btn.setAutoDefault(False)
        self.uncheck_btn.setEnabled(False)
        self.uncheck_btn.clicked.connect(self.uncheck_all)
        btn_row.addWidget(self.uncheck_btn)

        btn_row.addStretch(1)

        self.clean_btn = QPushButton("Clean Checked...")
        self.clean_btn.setAutoDefault(False)
        self.clean_btn.setIcon(ui_icon("user-trash", QStyle.StandardPixmap.SP_TrashIcon))
        self.clean_btn.setEnabled(False)
        self.clean_btn.clicked.connect(self._on_clean_checked)
        btn_row.addWidget(self.clean_btn)

        self.close_btn = QPushButton("Close")
        self.close_btn.setAutoDefault(False)
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.close_btn)
        layout.addLayout(btn_row)

        if self._undo_cb is not None:
            def _safe_clean_undo():
                if self.root_edit.hasFocus():
                    self.root_edit.undo()
                    return
                if (self.scan_worker and self.scan_worker.isRunning()) or (
                    self.exec_worker and self.exec_worker.isRunning()
                ):
                    return
                self._undo_cb()
            QShortcut(QKeySequence("Ctrl+Z"), self).activated.connect(_safe_clean_undo)
        if self._redo_cb is not None:
            def _safe_clean_redo():
                if self.root_edit.hasFocus():
                    self.root_edit.redo()
                    return
                if (self.scan_worker and self.scan_worker.isRunning()) or (
                    self.exec_worker and self.exec_worker.isRunning()
                ):
                    return
                self._redo_cb()
            QShortcut(QKeySequence("Ctrl+Y"), self).activated.connect(_safe_clean_redo)
            QShortcut(QKeySequence("Ctrl+Shift+Z"), self).activated.connect(_safe_clean_redo)

    def _browse_folder(self):
        start = self.root_edit.text().strip() or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "Choose Folder to Clean", start)
        if chosen:
            self.root_edit.setText(chosen)

    def _save_options(self):
        self.settings.setValue("cleaner_inc_empty", self.empty_cb.isChecked())
        self.settings.setValue("cleaner_inc_junk", self.junk_cb.isChecked())
        self.settings.setValue("cleaner_inc_orphan", self.orphan_cb.isChecked())
        widths = ",".join(
            f"{c}:{self.tree.columnWidth(c)}"
            for c in range(self.tree.columnCount())
            if self.tree.columnWidth(c) >= 20
        )
        self.settings.setValue("cleaner_tree_col_widths", widths)
        self.settings.setValue("cleaner_dialog_width", self.width())
        self.settings.setValue("cleaner_dialog_height", self.height())
        self.settings.sync()

    def _on_scan_or_cancel(self):
        if self.scan_worker and self.scan_worker.isRunning():
            self._cancelling_scan = True
            self.scan_btn.setEnabled(False)
            self.status_lbl.setText("Cancelling scan...")
            self.scan_worker.cancel()
            return
        self.start_scan()

    def start_scan(self):
        if (self.scan_worker and self.scan_worker.isRunning()) or (
            self.exec_worker and self.exec_worker.isRunning()
        ):
            return
        raw_root = self.root_edit.text().strip()
        if not raw_root or not Path(raw_root).expanduser().is_dir():
            QMessageBox.information(
                self, "Choose Folder", "Select an existing folder to scan first."
            )
            return
        if not (
            self.empty_cb.isChecked()
            or self.junk_cb.isChecked()
            or self.orphan_cb.isChecked()
        ):
            QMessageBox.information(
                self, "No Categories Selected", "Check at least one category to scan for."
            )
            return
        self._save_options()
        self._cancelling_scan = False
        self._scanned_root = Path(raw_root).expanduser()
        self.tree.clear()
        self._item_to_cand.clear()
        self.candidates = []
        self.scan_btn.setText("Cancel")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(True)
        self.status_lbl.setText("Scanning folders...")

        self.scan_worker = CleanScanWorker(
            root_dir=Path(raw_root).expanduser(),
            include_empty=self.empty_cb.isChecked(),
            include_os_junk=self.junk_cb.isChecked(),
            include_orphan=self.orphan_cb.isChecked(),
        )
        self.scan_worker.progress.connect(
            lambda n, cur_p: self.status_lbl.setText(f"Scanned {n} folders — {Path(cur_p).name}")
        )
        self.scan_worker.finished_scan.connect(self._on_scan_finished)
        self.scan_worker.error.connect(self._on_scan_error)
        self.scan_worker.start()
        self._update_button_states()

    def _cleanup_scan_worker(self):
        if self.scan_worker is not None:
            self.scan_worker.wait(3000)
            self.scan_worker.deleteLater()
            self.scan_worker = None

    def _on_scan_finished(self, items: list[CleanCandidate]):
        was_cancelled = bool(self.scan_worker and self.scan_worker.was_cancelled)
        self._cleanup_scan_worker()
        self.progress_bar.setVisible(False)
        self.scan_btn.setText("Scan")
        self.scan_btn.setEnabled(True)

        self.candidates = list(items)
        self._populate_tree()
        if was_cancelled:
            self.status_lbl.setText("Scan cancelled.")
        elif not self.candidates:
            self.status_lbl.setText("Library is clean — no empty folders, OS junk, or orphan folders found.")
        else:
            n_empty = sum(1 for c in self.candidates if c.category == "empty_dir")
            n_junk = sum(1 for c in self.candidates if c.category == "os_junk")
            n_orphan = sum(1 for c in self.candidates if c.category == "orphan_dir")
            tot_sz = sum(max(0, c.size) for c in self.candidates)
            self.status_lbl.setText(
                f"Found {n_empty} empty folder(s), {n_junk} OS junk file(s), "
                f"{n_orphan} orphan folder(s) · {format_size(tot_sz)} total"
            )
        self._update_button_states()

    def _on_scan_error(self, msg: str):
        self._cleanup_scan_worker()
        self.progress_bar.setVisible(False)
        self.scan_btn.setText("Scan")
        self.scan_btn.setEnabled(True)
        self.status_lbl.setText(f"Scan error: {msg}")
        QMessageBox.warning(self, "Folder Cleaner Error", msg)

    def _populate_tree(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        self._item_to_cand.clear()

        bold_font = QFont()
        bold_font.setBold(True)
        is_dark = QApplication.palette().color(QPalette.ColorRole.Base).lightness() < 128
        grp_bg = QBrush(QColor(48, 56, 70) if is_dark else QColor(235, 241, 250))
        warn_fg = QBrush(QColor(251, 191, 36) if is_dark else QColor(180, 83, 9))

        sections = [
            ("empty_dir", "Empty Folders (0 files — safe to remove)"),
            ("os_junk", "OS / Temporary Junk Files (safe to trash)"),
            ("orphan_dir", "Orphan / Audio-less Folders (unchecked by default — review carefully)"),
        ]
        for cat_key, cat_title in sections:
            cat_items = [c for c in self.candidates if c.category == cat_key]
            if not cat_items:
                continue
            cat_sz = sum(max(0, c.size) for c in cat_items)
            sz_note = f" · {format_size(cat_sz)}" if cat_sz > 0 else ""
            parent_item = QTreeWidgetItem(self.tree)
            parent_item.setText(0, f"{cat_title}  ({len(cat_items)}{sz_note})")
            parent_item.setFirstColumnSpanned(True)
            parent_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            parent_item.setFont(0, bold_font)
            parent_item.setBackground(0, grp_bg)
            if cat_key == "orphan_dir":
                parent_item.setForeground(0, warn_fg)

            for cand in cat_items:
                child = QTreeWidgetItem(parent_item)
                child.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                child.setCheckState(
                    0,
                    Qt.CheckState.Checked if cand.default_checked else Qt.CheckState.Unchecked,
                )
                child.setText(0, cand.path.name)
                child.setText(1, cand.details)
                child.setText(2, format_size(cand.size) if cand.size > 0 else "—")
                child.setText(3, str(cand.path))
                child.setToolTip(3, str(cand.path))
                child.setTextAlignment(
                    2, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                )
                self._item_to_cand[id(child)] = cand

            parent_item.setExpanded(True)
        self.tree.blockSignals(False)

    def _iter_children(self):
        for i in range(self.tree.topLevelItemCount()):
            p = self.tree.topLevelItem(i)
            for j in range(p.childCount()):
                yield p, p.child(j)

    def checked_candidates(self) -> list[CleanCandidate]:
        out: list[CleanCandidate] = []
        for _p, ch in self._iter_children():
            if ch.checkState(0) == Qt.CheckState.Checked:
                cand = self._item_to_cand.get(id(ch))
                if cand is not None:
                    out.append(cand)
        return out

    def select_safe_items(self):
        self.tree.blockSignals(True)
        for _p, ch in self._iter_children():
            cand = self._item_to_cand.get(id(ch))
            if cand is not None:
                ch.setCheckState(
                    0,
                    Qt.CheckState.Checked
                    if cand.category in {"empty_dir", "os_junk"}
                    else Qt.CheckState.Unchecked,
                )
        self.tree.blockSignals(False)
        self._update_button_states()

    def uncheck_all(self):
        self.tree.blockSignals(True)
        for _p, ch in self._iter_children():
            ch.setCheckState(0, Qt.CheckState.Unchecked)
        self.tree.blockSignals(False)
        self._update_button_states()

    def _update_button_states(self, *_args):
        has_items = self.tree.topLevelItemCount() > 0
        checked = self.checked_candidates()
        busy = bool(
            (self.scan_worker and self.scan_worker.isRunning())
            or (self.exec_worker and self.exec_worker.isRunning())
        )
        exec_busy = bool(self.exec_worker and self.exec_worker.isRunning())
        self.scan_btn.setEnabled(not exec_busy and not getattr(self, "_cancelling_scan", False))
        self.root_edit.setEnabled(not busy)
        self.empty_cb.setEnabled(not busy)
        self.junk_cb.setEnabled(not busy)
        self.orphan_cb.setEnabled(not busy)
        self.select_safe_btn.setEnabled(has_items and not busy)
        self.uncheck_btn.setEnabled(bool(checked) and not busy)
        self.clean_btn.setEnabled(bool(checked) and not busy)
        if checked:
            sz = sum(max(0, c.size) for c in checked)
            sz_txt = f" ({format_size(sz)})" if sz > 0 else ""
            self.clean_btn.setText(f"Clean {len(checked)} Item(s){sz_txt}...")
        else:
            self.clean_btn.setText("Clean Checked...")

    def _show_tree_menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is None:
            return
        cand = self._item_to_cand.get(id(item))
        if cand is None:
            return
        menu = QMenu(self)
        open_act = QAction("Open in File Manager", menu)
        open_act.setIcon(ui_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon))
        open_act.triggered.connect(lambda: reveal_file_in_file_manager(cand.path))
        menu.addAction(open_act)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _on_clean_checked(self):
        checked = self.checked_candidates()
        if not checked or (self.exec_worker and self.exec_worker.isRunning()):
            return
        n_empty = sum(1 for c in checked if c.category == "empty_dir")
        n_junk = sum(1 for c in checked if c.category == "os_junk")
        n_orphan = sum(1 for c in checked if c.category == "orphan_dir")
        parts = []
        if n_empty:
            parts.append(f"• {n_empty} strictly empty folder(s) (moved to System Trash)")
        if n_junk:
            parts.append(f"• {n_junk} OS junk file(s) (moved to System Trash)")
        if n_orphan:
            parts.append(f"• {n_orphan} orphan folder(s) (moved to System Trash)")
        ans = QMessageBox.question(
            self,
            "Confirm Clean Folders",
            "Clean the following checked items?\n\n"
            + "\n".join(parts)
            + "\n\nAudio files are never touched. Press Ctrl+Z anytime to undo.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        root_p = getattr(self, "_scanned_root", None) or Path(
            self.root_edit.text().strip()
        ).expanduser()
        self.progress_bar.setRange(0, len(checked))
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.status_lbl.setText(f"Cleaning {len(checked)} item(s)...")
        self._last_protected = [root_p] if root_p.is_dir() else []
        self.exec_worker = CleanExecuteWorker(checked, protected_roots=self._last_protected)
        self.exec_worker.progress.connect(
            lambda cur, tot, name: (
                self.progress_bar.setRange(0, max(1, tot)),
                self.progress_bar.setValue(cur),
                self.status_lbl.setText(f"Cleaning ({cur}/{tot}): {name}"),
            )
        )
        self.exec_worker.finished_clean.connect(self._on_clean_finished)
        self.exec_worker.start()
        self._update_button_states()

    def _cleanup_exec_worker(self):
        if self.exec_worker is not None:
            self.exec_worker.wait(3000)
            self.exec_worker.deleteLater()
            self.exec_worker = None

    def _on_clean_finished(
        self,
        trashed_pairs: list,
        removed_empty_dirs: list,
        errors: list,
    ):
        self._cleanup_exec_worker()
        self.progress_bar.setVisible(False)
        cleaned_paths = {orig for orig, _ in trashed_pairs} | set(removed_empty_dirs)
        if cleaned_paths:
            self.clean_committed.emit(
                trashed_pairs,
                removed_empty_dirs,
                [str(p) for p in getattr(self, "_last_protected", [])],
            )
            self.tree.blockSignals(True)
            for i in range(self.tree.topLevelItemCount() - 1, -1, -1):
                p_item = self.tree.topLevelItem(i)
                for j in range(p_item.childCount() - 1, -1, -1):
                    ch = p_item.child(j)
                    cand = self._item_to_cand.get(id(ch))
                    if cand is not None and (
                        str(cand.path) in cleaned_paths or not cand.path.exists()
                    ):
                        self._item_to_cand.pop(id(ch), None)
                        p_item.removeChild(ch)
                if p_item.childCount() == 0:
                    self.tree.takeTopLevelItem(i)
            self.tree.blockSignals(False)

        if removed_empty_dirs:
            msg = (
                f"Moved {len(trashed_pairs)} item(s) to System Trash and "
                f"removed {len(removed_empty_dirs)} empty folder(s) (Ctrl+Z to undo)."
            )
        else:
            msg = f"Moved {len(trashed_pairs)} item(s) to System Trash (Ctrl+Z to undo)."
        if errors:
            self.status_lbl.setText(f"{msg} · {len(errors)} warning(s)")
            QMessageBox.warning(
                self, "Folder Cleaner Warnings", "\n".join(errors[:10])
            )
        else:
            self.status_lbl.setText(msg)
        self._update_button_states()

    def _cleanup_on_close(self):
        if getattr(self, "_closed_cleaned", False):
            return
        self._closed_cleaned = True
        self._save_options()
        if self.scan_worker is not None:
            w = self.scan_worker
            self.scan_worker = None
            cleanup_qthread(
                w,
                signals=(w.progress, w.finished_scan, w.error),
                timeout_ms=3000,
                cancel_fn=w.cancel,
            )
        if self.exec_worker is not None:
            ew = self.exec_worker
            self.exec_worker = None
            cleanup_qthread(
                ew,
                signals=(ew.progress, ew.finished_clean),
                timeout_ms=3000,
                cancel_fn=ew.cancel,
            )

    def done(self, result: int):
        self._cleanup_on_close()
        super().done(result)

    def closeEvent(self, event: QCloseEvent):
        self._cleanup_on_close()
        super().closeEvent(event)

