"""Song Properties & All Tags, Tag -> File organizer, and Google search dialogs."""

from __future__ import annotations

import datetime
import html

from PyQt6.QtCore import (
    QRectF,
    QSettings,
    QTimer,
    Qt,
)
from PyQt6.QtGui import (
    QBrush,
    QCloseEvent,
    QColor,
    QFont,
    QKeySequence,
    QPalette,
    QPixmap,
    QShortcut,
    QTextDocument,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionViewItem,
    QStyledItemDelegate,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from pathlib import Path
from riffle.organizer import (
    DEFAULT_PATTERNS,
    OrganizePlan,
    OrganizeResult,
    OrganizeWorker,
    TAG_CHIPS,
    _plan_companion_moves,
    _resolve_base_dir,
    build_organize_plan,
    build_path_diff_html,
    check_organize_disk_space,
    format_display_path,
    is_absolute_pattern,
)
from riffle.player import ElidedLabel
from riffle.scanner import Track
from riffle.tag_editor import (
    COMMON_TAG_SUGGESTIONS,
    RawTagEntry,
    atomic_apply_raw_tag_changes,
    extract_track_artwork,
    read_all_track_tags,
    validate_new_tag_key,
)
from riffle.ui.common import (
    DEFAULT_GOOGLE_SEARCH_PRESETS,
    DEFAULT_GOOGLE_SEARCH_TEMPLATE,
    GOOGLE_TAG_CHIPS,
    build_custom_google_query,
    cleanup_qthread,
    format_bit_depth,
    format_duration,
    format_sample_spec,
    format_size,
    ui_icon,
)
from riffle.ui.dialogs.tag_lookup import TagLookupDialog, TagLookupRulesDialog
from riffle.undo import RawTagEditAction
from typing import (
    Callable,
    Optional,
)


_DIFF_HTML_ROLE = Qt.ItemDataRole.UserRole + 20


class _DiffHtmlDelegate(QStyledItemDelegate):
    """Lightweight delegate rendering inline red/green diff HTML inside table cells."""

    def paint(self, painter, option, index):
        diff_html = index.data(_DIFF_HTML_ROLE)
        if not diff_html:
            super().paint(painter, option, index)
            return

        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)

        text_rect = style.subElementRect(
            QStyle.SubElement.SE_ItemViewItemText, opt, opt.widget
        )
        if text_rect.width() <= 0 or text_rect.height() <= 0:
            return

        is_selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        is_active = bool(opt.state & QStyle.StateFlag.State_Active)
        has_focus = bool(opt.widget is not None and opt.widget.hasFocus())
        if is_selected and is_active and has_focus:
            fg = opt.palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.HighlightedText)
        else:
            cg = QPalette.ColorGroup.Active if is_active else QPalette.ColorGroup.Inactive
            fg = opt.palette.color(cg, QPalette.ColorRole.Text)

        doc = QTextDocument()
        doc.setDefaultFont(opt.font)
        doc.setDocumentMargin(1)
        doc.setHtml(
            f'<div style="color:{fg.name()}; white-space:pre;">{diff_html}</div>'
        )

        painter.save()
        painter.setClipRect(text_rect)
        y_off = max(0.0, (text_rect.height() - doc.size().height()) / 2.0)
        painter.translate(text_rect.left() + 3, text_rect.top() + y_off)
        doc.drawContents(painter, QRectF(0, 0, text_rect.width(), text_rect.height()))
        painter.restore()


class TagToFileDialog(QDialog):
    """Puddletag-style Tag -> File organizer dialog with live before/after preview."""

    def __init__(
        self,
        tracks: list[Track],
        settings: QSettings,
        library_root: str = "",
        warning_banner: str = "",
        initial_pattern: Optional[str] = None,
        initial_base_dir: Optional[str] = None,
        before_start_cb: Optional[Callable[[list[Track]], None]] = None,
        on_organized_cb: Optional[
            Callable[[OrganizeResult, str, str, bool, list[str]], None]
        ] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.tracks = list(tracks)
        self.settings = settings
        self.library_root = library_root
        self._initial_pattern = (initial_pattern or "").strip()
        self.before_start_cb = before_start_cb
        self.on_organized_cb = on_organized_cb
        self.worker: Optional[OrganizeWorker] = None
        self.current_plan: Optional[OrganizePlan] = None
        self._updating_table = False

        self.setWindowTitle(f"Tag → File — Organize {len(self.tracks)} Track(s)")
        saved_w = int(self.settings.value("ttf_dialog_width", 940))
        saved_h = int(self.settings.value("ttf_dialog_height", 610))
        self.resize(max(720, saved_w), max(460, saved_h))
        self.setMinimumSize(720, 460)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        # Optional warning banner (when Quick mode paused due to missing tags / conflicts)
        self.banner_frame = QFrame()
        self.banner_frame.setStyleSheet(
            "QFrame { background-color: rgba(217, 119, 6, 0.14); "
            "border: 1px solid rgba(217, 119, 6, 0.48); border-radius: 6px; }"
        )
        banner_lay = QHBoxLayout(self.banner_frame)
        banner_lay.setContentsMargins(10, 6, 10, 6)
        self.banner_label = QLabel(warning_banner)
        self.banner_label.setWordWrap(True)
        banner_lay.addWidget(self.banner_label)
        self.banner_frame.setVisible(bool(warning_banner))
        layout.addWidget(self.banner_frame)

        # --- Row 1: Destination Library Folder ---
        form_grid = QGridLayout()
        form_grid.setHorizontalSpacing(8)
        form_grid.setVerticalSpacing(6)

        dest_lbl = QLabel("Library Folder:")
        dest_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.dest_edit = QLineEdit()
        self.dest_edit.setPlaceholderText("e.g. /home/pavel/Music/Library")
        saved_base = self.settings.value("organize_base_dir", "", type=str)
        if initial_base_dir and initial_base_dir.strip():
            self.dest_edit.setText(initial_base_dir.strip())
        elif saved_base:
            self.dest_edit.setText(saved_base)
        elif library_root:
            self.dest_edit.setText(library_root)
        self.dest_browse_btn = QPushButton("Browse...")
        self.dest_browse_btn.setIcon(
            ui_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon)
        )
        self.dest_browse_btn.clicked.connect(self._browse_dest)

        form_grid.addWidget(dest_lbl, 0, 0)
        form_grid.addWidget(self.dest_edit, 0, 1)
        form_grid.addWidget(self.dest_browse_btn, 0, 2)

        # --- Row 2: Naming Pattern + Presets ---
        pat_lbl = QLabel("Naming Pattern:")
        pat_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.pattern_combo = QComboBox()
        self.pattern_combo.setEditable(True)
        self.pattern_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.pattern_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        if self.pattern_combo.lineEdit() is not None:
            self.pattern_combo.lineEdit().setPlaceholderText(
                "%artist%/%album%/$num(%track%,2) - %title% - %artist%"
            )

        self._load_presets()

        preset_btn_row = QHBoxLayout()
        preset_btn_row.setContentsMargins(0, 0, 0, 0)
        preset_btn_row.setSpacing(4)
        self.save_preset_btn = QPushButton("Save Preset")
        self.save_preset_btn.setToolTip("Save the current pattern into your presets list")
        self.save_preset_btn.clicked.connect(self._save_current_preset)
        self.del_preset_btn = QPushButton("Remove")
        self.del_preset_btn.setToolTip("Remove the current pattern from saved presets")
        self.del_preset_btn.clicked.connect(self._remove_current_preset)
        preset_btn_row.addWidget(self.save_preset_btn)
        preset_btn_row.addWidget(self.del_preset_btn)

        form_grid.addWidget(pat_lbl, 1, 0)
        form_grid.addWidget(self.pattern_combo, 1, 1)
        form_grid.addLayout(preset_btn_row, 1, 2)

        # Absolute pattern note (hidden unless pattern starts with / or ~/)
        self.abs_note_label = QLabel(
            "Pattern starts with an absolute path — Library Folder box is overridden."
        )
        self.abs_note_label.setStyleSheet("color: #6b7280; font-size: 11px;")
        self.abs_note_label.setVisible(False)
        form_grid.addWidget(self.abs_note_label, 2, 1, 1, 2)

        layout.addLayout(form_grid)

        # --- Row 3: Clickable Tag Chips ---
        chips_row = QHBoxLayout()
        chips_row.setSpacing(4)
        chips_lbl = QLabel("Insert:")
        chips_lbl.setStyleSheet("color: #6b7280; font-size: 11px;")
        chips_row.addWidget(chips_lbl)
        for token, tooltip_name in TAG_CHIPS:
            chip = QPushButton(token)
            chip.setFlat(False)
            chip.setToolTip(f"Insert {tooltip_name} ({token})")
            chip.setStyleSheet(
                "QPushButton { padding: 2px 6px; font-size: 11px; border-radius: 4px; }"
            )
            chip.clicked.connect(lambda _chk=False, t=token: self._insert_token(t))
            chips_row.addWidget(chip)
        chips_row.addStretch(1)
        layout.addLayout(chips_row)

        # --- Row 4: Options ---
        opts_row = QHBoxLayout()
        opts_row.setSpacing(12)

        opts_row.addWidget(QLabel("Mode:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Move (Tag → File)", "move")
        self.mode_combo.addItem("Copy (Keep Originals)", "copy")
        saved_mode = self.settings.value("organize_mode", "move", type=str)
        self.mode_combo.setCurrentIndex(1 if saved_mode == "copy" else 0)
        opts_row.addWidget(self.mode_combo)

        self.companions_chk = QCheckBox("Move companion files (cover.jpg, .lrc, .cue, .log)")
        self.companions_chk.setToolTip(
            "When moving the last song out of a folder, also move album art / lyrics / cue / log files if all songs share the same destination"
        )
        self.companions_chk.setChecked(
            self.settings.value("organize_move_companions", True, type=bool)
        )
        opts_row.addWidget(self.companions_chk)

        self.prune_chk = QCheckBox("Delete empty folders")
        self.prune_chk.setToolTip(
            "Remove old parent folders only when they are 100% completely empty"
        )
        self.prune_chk.setChecked(
            self.settings.value("organize_prune_empty", True, type=bool)
        )
        opts_row.addWidget(self.prune_chk)

        opts_row.addWidget(QLabel("Collisions:"))
        self.collision_combo = QComboBox()
        self.collision_combo.addItem("Skip & Warn", "skip")
        self.collision_combo.addItem("Auto-number (1)", "rename")
        saved_col = self.settings.value("organize_collision_policy", "skip", type=str)
        self.collision_combo.setCurrentIndex(1 if saved_col == "rename" else 0)
        opts_row.addWidget(self.collision_combo)
        opts_row.addStretch(1)
        layout.addLayout(opts_row)

        # --- Preview Table ---
        self.preview_table = QTableWidget(0, 5)
        self.preview_table.setHorizontalHeaderLabels(
            ["", "Status", "Current Path", "→ New Path", "Note"]
        )
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.preview_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.preview_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.preview_table.verticalHeader().setVisible(False)
        hdr = self.preview_table.horizontalHeader()
        hdr.setMinimumSectionSize(20)
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hdr.setStretchLastSection(False)
        default_widths = {0: 28, 1: 86, 2: 310, 3: 340, 4: 150}
        saved_widths_raw = self.settings.value("ttf_preview_col_widths", "", type=str)
        saved_widths: dict[int, int] = {}
        for part in saved_widths_raw.split(","):
            if ":" in part:
                k_s, v_s = part.split(":", 1)
                if k_s.strip().isdigit() and v_s.strip().isdigit():
                    w_val = int(v_s.strip())
                    if w_val >= 20:
                        saved_widths[int(k_s.strip())] = w_val
        for c, def_w in default_widths.items():
            self.preview_table.setColumnWidth(c, saved_widths.get(c, def_w))
        hdr.sectionResized.connect(lambda *_: self._save_preview_layout())
        self.preview_table.itemChanged.connect(self._on_preview_item_changed)
        self._diff_delegate = _DiffHtmlDelegate(self.preview_table)
        self.preview_table.setItemDelegateForColumn(2, self._diff_delegate)
        self.preview_table.setItemDelegateForColumn(3, self._diff_delegate)
        self.preview_table.currentCellChanged.connect(self._on_preview_row_changed)
        layout.addWidget(self.preview_table, 1)

        # --- Selected-Row Wrapped Diff Strip ---
        self.diff_box = QFrame()
        self.diff_box.setStyleSheet(
            "QFrame { background-color: rgba(128, 128, 128, 0.08); "
            "border: 1px solid rgba(128, 128, 128, 0.25); border-radius: 5px; }"
        )
        diff_grid = QGridLayout(self.diff_box)
        diff_grid.setContentsMargins(8, 5, 8, 5)
        diff_grid.setHorizontalSpacing(8)
        diff_grid.setVerticalSpacing(3)

        cur_tag = QLabel("Current:")
        cur_tag.setStyleSheet("border: none; background: transparent; color: #888; font-weight: 600;")
        cur_tag.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        new_tag = QLabel("New:")
        new_tag.setStyleSheet("border: none; background: transparent; color: #888; font-weight: 600;")
        new_tag.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)

        self.diff_before_lbl = QLabel("")
        self.diff_before_lbl.setWordWrap(True)
        self.diff_before_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.diff_before_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.diff_before_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.diff_before_lbl.setStyleSheet("border: none; background: transparent;")

        self.diff_after_lbl = QLabel("")
        self.diff_after_lbl.setWordWrap(True)
        self.diff_after_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.diff_after_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.diff_after_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.diff_after_lbl.setStyleSheet("border: none; background: transparent;")

        diff_grid.addWidget(cur_tag, 0, 0)
        diff_grid.addWidget(self.diff_before_lbl, 0, 1)
        diff_grid.addWidget(new_tag, 1, 0)
        diff_grid.addWidget(self.diff_after_lbl, 1, 1)
        diff_grid.setColumnStretch(1, 1)
        self.diff_box.setVisible(False)
        layout.addWidget(self.diff_box)

        # --- Summary + Progress ---
        self.summary_label = QLabel("")
        layout.addWidget(self.summary_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        self.status_label = ElidedLabel("")
        self.status_label.setVisible(False)
        layout.addWidget(self.status_label)

        # --- Action Buttons ---
        btn_row = QHBoxLayout()
        self.show_full_paths_chk = QCheckBox("Show full paths")
        self.show_full_paths_chk.setToolTip(
            "Display full absolute paths instead of paths relative to the Library Folder"
        )
        self.show_full_paths_chk.setChecked(
            self.settings.value("organize_show_full_paths", False, type=bool)
        )
        self.show_full_paths_chk.toggled.connect(self._on_show_full_paths_toggled)
        btn_row.addWidget(self.show_full_paths_chk)
        btn_row.addStretch(1)
        self.apply_btn = QPushButton("Apply Tag → File")
        self.apply_btn.setDefault(True)
        self.apply_btn.clicked.connect(self._start_organize)
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self._cancel_or_close)
        btn_row.addWidget(self.apply_btn)
        btn_row.addWidget(self.close_btn)
        layout.addLayout(btn_row)

        # Debounced live preview timer
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(120)
        self._preview_timer.timeout.connect(self.refresh_preview)

        self.dest_edit.textChanged.connect(self._schedule_preview)
        self.pattern_combo.editTextChanged.connect(self._schedule_preview)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self.companions_chk.toggled.connect(self._schedule_preview)
        self.collision_combo.currentIndexChanged.connect(self._schedule_preview)

        self._on_mode_changed()
        self.refresh_preview()

    def _load_presets(self):
        raw_presets = self.settings.value("organize_presets", None)
        presets: list[str] = []
        if isinstance(raw_presets, list):
            presets = [str(p).strip() for p in raw_presets if str(p).strip()]
        elif isinstance(raw_presets, str) and raw_presets.strip():
            presets = [raw_presets.strip()]

        for dp in DEFAULT_PATTERNS:
            if dp not in presets:
                presets.append(dp)

        saved_pattern = self.settings.value("organize_pattern", "", type=str).strip()
        effective_pattern = saved_pattern or self._initial_pattern
        if effective_pattern and effective_pattern not in presets:
            presets.insert(0, effective_pattern)

        self.pattern_combo.blockSignals(True)
        self.pattern_combo.clear()
        for p in presets:
            self.pattern_combo.addItem(p)
        if effective_pattern:
            self.pattern_combo.setCurrentText(effective_pattern)
        elif presets:
            self.pattern_combo.setCurrentIndex(0)
        self.pattern_combo.blockSignals(False)

    def _save_current_preset(self):
        pat = self.pattern_combo.currentText().strip()
        if not pat:
            return
        items = [self.pattern_combo.itemText(i) for i in range(self.pattern_combo.count())]
        if pat not in items:
            self.pattern_combo.insertItem(0, pat)
            self.pattern_combo.setCurrentIndex(0)
        else:
            self.pattern_combo.setCurrentIndex(items.index(pat))
        self._persist_presets()
        self.status_label.setText("Saved pattern preset.")
        self.status_label.setVisible(True)

    def _remove_current_preset(self):
        pat = self.pattern_combo.currentText().strip()
        idx = self.pattern_combo.findText(pat)
        if idx >= 0 and self.pattern_combo.count() > 1:
            self.pattern_combo.removeItem(idx)
            self._persist_presets()

    def _persist_presets(self):
        items = [self.pattern_combo.itemText(i) for i in range(self.pattern_combo.count())]
        self.settings.setValue("organize_presets", items)

    def _persist_settings(self):
        self.settings.setValue("organize_base_dir", self.dest_edit.text().strip())
        self.settings.setValue("organize_pattern", self.pattern_combo.currentText().strip())
        self.settings.setValue("organize_mode", str(self.mode_combo.currentData()))
        self.settings.setValue("organize_move_companions", self.companions_chk.isChecked())
        self.settings.setValue("organize_prune_empty", self.prune_chk.isChecked())
        self.settings.setValue(
            "organize_collision_policy", str(self.collision_combo.currentData())
        )
        self._persist_presets()

    def _browse_dest(self):
        start = self.dest_edit.text().strip() or self.library_root or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "Choose Library Destination Folder", start)
        if chosen:
            self.dest_edit.setText(chosen)

    def _insert_token(self, token: str):
        le = self.pattern_combo.lineEdit()
        if le is not None:
            le.insert(token)
            le.setFocus()

    def _on_mode_changed(self):
        is_move = str(self.mode_combo.currentData()) == "move"
        self.companions_chk.setEnabled(is_move)
        self.prune_chk.setEnabled(is_move)
        self.apply_btn.setText("Apply Tag → File" if is_move else "Copy with Pattern")
        self._schedule_preview()

    def _on_show_full_paths_toggled(self, checked: bool):
        self.settings.setValue("organize_show_full_paths", bool(checked))
        if self.worker is not None or self.current_plan is None:
            return
        # Update path display in place so manually unchecked rows stay preserved
        pattern = self.pattern_combo.currentText().strip()
        base_dir = self.dest_edit.text().strip()
        abs_pat = is_absolute_pattern(pattern)
        resolved_base = "" if (checked or abs_pat) else _resolve_base_dir(base_dir)
        self._updating_table = True
        for row, item in enumerate(self.current_plan.items):
            src_disp = format_display_path(item.src, resolved_base)
            dst_disp = (
                format_display_path(item.dst, resolved_base)
                if item.dst is not None
                else "—"
            )
            if item.status in {"move", "rename", "copy"} and item.dst is not None:
                src_html, dst_html = build_path_diff_html(src_disp, dst_disp)
            else:
                src_html, dst_html = html.escape(src_disp), html.escape(dst_disp)
            src_item = self.preview_table.item(row, 2)
            dst_item = self.preview_table.item(row, 3)
            if src_item is not None:
                src_item.setText(src_disp)
                src_item.setData(_DIFF_HTML_ROLE, src_html)
            if dst_item is not None:
                dst_item.setText(dst_disp)
                dst_item.setData(_DIFF_HTML_ROLE, dst_html)
        self._updating_table = False
        self._update_diff_strip(self.preview_table.currentRow())

    def _schedule_preview(self):
        self._preview_timer.start()

    def refresh_preview(self):
        pattern = self.pattern_combo.currentText().strip()
        base_dir = self.dest_edit.text().strip()
        mode = str(self.mode_combo.currentData())
        collision = str(self.collision_combo.currentData())
        move_comp = self.companions_chk.isChecked() and mode == "move"

        abs_pat = is_absolute_pattern(pattern)
        self.abs_note_label.setVisible(abs_pat)
        self.dest_edit.setEnabled(not abs_pat)
        self.dest_browse_btn.setEnabled(not abs_pat)

        plan = build_organize_plan(
            tracks=self.tracks,
            base_dir=base_dir,
            pattern=pattern,
            mode=mode,
            collision_policy=collision,
            move_companions=move_comp,
        )
        self.current_plan = plan

        self._updating_table = True
        self.preview_table.setRowCount(len(plan.items))

        status_styles = {
            "move": ("Move", QColor(37, 99, 235)),
            "rename": ("Rename", QColor(22, 163, 74)),
            "copy": ("Copy", QColor(13, 148, 136)),
            "unchanged": ("Unchanged", QColor(107, 114, 128)),
            "missing_tag": ("Missing Tag", QColor(217, 119, 6)),
            "conflict": ("Conflict", QColor(220, 38, 38)),
            "error": ("Error", QColor(220, 38, 38)),
        }

        show_full = self.show_full_paths_chk.isChecked()
        resolved_base = "" if (show_full or abs_pat) else _resolve_base_dir(base_dir)

        for row, item in enumerate(plan.items):
            chk_item = QTableWidgetItem()
            can_check = item.status in {"move", "rename", "copy"}
            flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            if can_check:
                flags |= Qt.ItemFlag.ItemIsUserCheckable
                chk_item.setCheckState(
                    Qt.CheckState.Checked if item.enabled else Qt.CheckState.Unchecked
                )
            else:
                chk_item.setCheckState(Qt.CheckState.Unchecked)
            chk_item.setFlags(flags)
            self.preview_table.setItem(row, 0, chk_item)

            st_label, st_color = status_styles.get(
                item.status, (item.status.title(), QColor(107, 114, 128))
            )
            st_item = QTableWidgetItem(st_label)
            st_item.setForeground(QBrush(st_color))
            if item.status in {"missing_tag", "conflict", "error"}:
                f = st_item.font()
                f.setBold(True)
                st_item.setFont(f)
            self.preview_table.setItem(row, 1, st_item)

            src_disp = format_display_path(item.src, resolved_base)
            dst_disp = (
                format_display_path(item.dst, resolved_base)
                if item.dst is not None
                else "—"
            )
            if item.status in {"move", "rename", "copy"} and item.dst is not None:
                src_html, dst_html = build_path_diff_html(src_disp, dst_disp)
            else:
                src_html, dst_html = html.escape(src_disp), html.escape(dst_disp)

            src_item = QTableWidgetItem(src_disp)
            src_item.setData(_DIFF_HTML_ROLE, src_html)
            src_item.setToolTip(str(item.src))
            self.preview_table.setItem(row, 2, src_item)

            dst_full = str(item.dst) if item.dst is not None else "—"
            dst_item = QTableWidgetItem(dst_disp)
            dst_item.setData(_DIFF_HTML_ROLE, dst_html)
            dst_item.setToolTip(dst_full)
            self.preview_table.setItem(row, 3, dst_item)

            note_item = QTableWidgetItem(item.detail)
            note_item.setToolTip(item.detail)
            self.preview_table.setItem(row, 4, note_item)

        self._updating_table = False
        if plan.items:
            cur_r = self.preview_table.currentRow()
            if cur_r < 0 or cur_r >= len(plan.items):
                cur_r = 0
                self.preview_table.setCurrentCell(0, 2)
            self._update_diff_strip(cur_r)
        else:
            self.diff_box.setVisible(False)
        self._update_summary()

    def _on_preview_row_changed(self, current_row: int, _cur_col: int, _prev_row: int, _prev_col: int):
        self._update_diff_strip(current_row)

    def _update_diff_strip(self, row: int):
        if row < 0 or row >= self.preview_table.rowCount():
            self.diff_box.setVisible(False)
            return
        src_item = self.preview_table.item(row, 2)
        dst_item = self.preview_table.item(row, 3)
        if src_item is None or dst_item is None:
            self.diff_box.setVisible(False)
            return
        src_html = src_item.data(_DIFF_HTML_ROLE) or html.escape(src_item.text())
        dst_html = dst_item.data(_DIFF_HTML_ROLE) or html.escape(dst_item.text())
        self.diff_before_lbl.setText(f'<span style="white-space:pre-wrap;">{src_html}</span>')
        self.diff_after_lbl.setText(f'<span style="white-space:pre-wrap;">{dst_html}</span>')
        self.diff_box.setVisible(True)

    def _on_preview_item_changed(self, item: QTableWidgetItem):
        if self._updating_table or self.worker is not None or item.column() != 0 or self.current_plan is None:
            return
        row = item.row()
        if 0 <= row < len(self.current_plan.items):
            plan_item = self.current_plan.items[row]
            if plan_item.status in {"move", "rename", "copy"}:
                plan_item.enabled = item.checkState() == Qt.CheckState.Checked
                mode = str(self.mode_combo.currentData())
                if mode == "move" and self.companions_chk.isChecked():
                    self.current_plan.companions = _plan_companion_moves(
                        self.current_plan.items
                    )
                else:
                    self.current_plan.companions = []
                self._update_summary()

    def _update_summary(self):
        if self.current_plan is None:
            self.summary_label.setText("")
            self.apply_btn.setEnabled(False)
            return
        items = self.current_plan.items
        n_action = sum(
            1 for it in items if it.enabled and it.status in {"move", "rename", "copy"}
        )
        n_unchanged = sum(1 for it in items if it.status == "unchanged")
        n_missing = sum(1 for it in items if it.status == "missing_tag")
        n_conflict = sum(1 for it in items if it.status == "conflict")
        n_error = sum(1 for it in items if it.status == "error")
        n_comp = len(self.current_plan.companions)

        parts: list[str] = [f"{n_action} ready"]
        if n_unchanged:
            parts.append(f"{n_unchanged} unchanged")
        if n_missing:
            parts.append(f"⚠ {n_missing} missing tag")
        if n_conflict:
            parts.append(f"⚠ {n_conflict} conflict")
        if n_error:
            parts.append(f"⚠ {n_error} error")
        if n_comp:
            parts.append(f"+{n_comp} companion file(s)")
        self.summary_label.setText("  •  ".join(parts))
        self.apply_btn.setEnabled(n_action > 0 and self.worker is None)

    def _start_organize(self, _checked: bool = False, *, confirm: bool = True):
        if self._preview_timer.isActive():
            self._preview_timer.stop()
            self.refresh_preview()
        if self.current_plan is None or self.current_plan.actionable_count == 0:
            return
        self._persist_settings()

        mode = str(self.mode_combo.currentData())
        has_space, req_b, free_b = check_organize_disk_space(self.current_plan, mode)
        if not has_space:
            QMessageBox.warning(
                self,
                "Insufficient Disk Space",
                f"Not enough free disk space at destination.\n\n"
                f"Required: {format_size(req_b)}\nAvailable: {format_size(free_b)}",
            )
            return

        prune_empty = self.prune_chk.isChecked() and mode == "move"
        move_comp = self.companions_chk.isChecked() and mode == "move"
        base_dir = self.dest_edit.text().strip()
        pattern = self.pattern_combo.currentText().strip()

        if confirm:
            n_move = sum(1 for it in self.current_plan.items if it.enabled and it.status == "move")
            n_rename = sum(1 for it in self.current_plan.items if it.enabled and it.status == "rename")
            n_copy = sum(1 for it in self.current_plan.items if it.enabled and it.status == "copy")
            action_parts: list[str] = []
            if n_move:
                action_parts.append(f"Move <b>{n_move}</b>")
            if n_rename:
                action_parts.append(f"Rename <b>{n_rename}</b>")
            if n_copy:
                action_parts.append(f"Copy <b>{n_copy}</b>")
            action_summary = " &amp; ".join(action_parts) + " track(s)"
            dest_display = base_dir if not is_absolute_pattern(pattern) else pattern

            extras: list[str] = []
            if move_comp:
                extras.append("Move companion files")
            if prune_empty:
                extras.append("Remove emptied source folders")
            extras_html = "<br>Options: " + " · ".join(extras) if extras else ""

            confirm_box = QMessageBox(self)
            confirm_box.setIcon(QMessageBox.Icon.Information)
            confirm_box.setWindowTitle("Confirm Tag → File")
            confirm_box.setTextFormat(Qt.TextFormat.RichText)
            confirm_box.setText(
                f"{action_summary} into:<br>"
                f"<b style='color:#935dc9; font-size:13px;'>{html.escape(dest_display)}</b>"
                f"<br><br>Pattern: <code>{html.escape(pattern)}</code>"
                f"{extras_html}"
            )
            proceed_btn = confirm_box.addButton("Proceed", QMessageBox.ButtonRole.AcceptRole)
            cancel_btn = confirm_box.addButton(QMessageBox.StandardButton.Cancel)
            confirm_box.setDefaultButton(proceed_btn)
            confirm_box.exec()
            if confirm_box.clickedButton() != proceed_btn:
                return

        active_tracks = [
            it.track
            for it in self.current_plan.items
            if it.enabled and it.status in {"move", "rename", "copy"}
        ]
        if self.before_start_cb is not None and active_tracks:
            self.before_start_cb(active_tracks)
        protected: list[Path] = []
        if self.library_root:
            protected.append(Path(self.library_root))
        if base_dir:
            protected.append(Path(base_dir))

        self.apply_btn.setEnabled(False)
        self.preview_table.setEnabled(False)
        self.dest_edit.setEnabled(False)
        self.dest_browse_btn.setEnabled(False)
        self.pattern_combo.setEnabled(False)
        self.mode_combo.setEnabled(False)
        self.companions_chk.setEnabled(False)
        self.prune_chk.setEnabled(False)
        self.collision_combo.setEnabled(False)
        self.show_full_paths_chk.setEnabled(False)
        self.close_btn.setText("Cancel")
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.status_label.setVisible(True)
        self.status_label.setText("Starting...")

        self._run_mode = mode
        self._run_base_dir = base_dir
        self._run_prune = prune_empty
        self._run_protected = [str(p) for p in protected]

        self.worker = OrganizeWorker(
            plan=self.current_plan,
            mode=mode,
            prune_empty=prune_empty,
            protected_roots=protected,
        )
        self.worker.progress.connect(self._on_progress)
        self.worker.finished_organize.connect(self._on_finished)
        self.worker.start()

    def _on_progress(self, current: int, total: int, stage: str, filename: str):
        pct = int(round((current / max(1, total)) * 100))
        self.progress_bar.setValue(pct)
        self.status_label.setText(f"[{current}/{total}] {stage}: {filename}")

    def _on_finished(self, result: OrganizeResult):
        worker = self.worker
        self.worker = None
        if worker is not None:
            worker.wait(3000)
            worker.deleteLater()
        self.progress_bar.setValue(100)
        self.close_btn.setText("Close")

        if self.on_organized_cb is not None:
            self.on_organized_cb(
                result,
                self._run_mode,
                self._run_base_dir,
                self._run_prune,
                self._run_protected,
            )

        msg = f"Done: {result.succeeded} organized"
        if result.companion_moves:
            msg += f", {len(result.companion_moves)} companion(s) moved"
        if result.pruned_dirs:
            msg += f", {len(result.pruned_dirs)} empty folder(s) removed"
        if result.failed:
            msg += f", {result.failed} failed"
        self.status_label.setText(msg)

        if result.moved_pairs:
            import dataclasses as _dc

            moved_map = {str(old_p): Path(new_p) for old_p, new_p in result.moved_pairs}
            lib_root_p = Path(self.library_root).resolve() if self.library_root else None
            updated_tracks: list[Track] = []
            for tr in self.tracks:
                new_p = moved_map.get(tr.abs_path)
                if new_p is not None:
                    new_abs = str(new_p.resolve())
                    new_rel = tr.rel_path
                    if lib_root_p is not None:
                        try:
                            new_rel = new_p.resolve().relative_to(lib_root_p).as_posix()
                        except ValueError:
                            new_rel = new_p.name
                    updated_tracks.append(
                        _dc.replace(
                            tr,
                            abs_path=new_abs,
                            rel_path=new_rel,
                        )
                    )
                else:
                    updated_tracks.append(tr)
            self.tracks = updated_tracks

        if result.errors:
            self._restore_controls_after_run()
            QMessageBox.warning(
                self,
                "Tag → File Completed with Warnings",
                msg + "\n\n" + "\n".join(result.errors[:10]),
            )
        elif result.cancelled:
            self._restore_controls_after_run()
        else:
            self.accept()

    def _restore_controls_after_run(self):
        self.preview_table.setEnabled(True)
        self.pattern_combo.setEnabled(True)
        self.mode_combo.setEnabled(True)
        self.collision_combo.setEnabled(True)
        self.show_full_paths_chk.setEnabled(True)
        self._on_mode_changed()
        self.refresh_preview()

    def _stop_worker_safely(self):
        if self.worker is not None:
            w = self.worker
            self.worker = None
            cleanup_qthread(
                w,
                signals=(w.progress, w.finished_organize),
                timeout_ms=5000,
                cancel_fn=w.cancel,
            )

    def _cancel_or_close(self):
        if self.worker and self.worker.isRunning():
            self._cancelling = True
            self.worker.cancel()
            self.status_label.setText("Cancelling...")
        else:
            self.reject()

    def _save_preview_layout(self):
        widths = ",".join(
            f"{c}:{self.preview_table.columnWidth(c)}"
            for c in range(self.preview_table.columnCount())
            if self.preview_table.columnWidth(c) >= 20
        )
        self.settings.setValue("ttf_preview_col_widths", widths)
        self.settings.setValue("ttf_dialog_width", self.width())
        self.settings.setValue("ttf_dialog_height", self.height())
        self.settings.sync()

    def accept(self):
        self._cancelling = False
        self._save_preview_layout()
        super().accept()

    def reject(self):
        if self.worker and self.worker.isRunning() and not getattr(self, "_cancelling", False):
            self._cancelling = True
            self.worker.cancel()
            self.status_label.setText("Cancelling... (press Esc/close again to force)")
            return
        self._cancelling = False
        self._save_preview_layout()
        self._stop_worker_safely()
        super().reject()

    def closeEvent(self, event: QCloseEvent):
        if self.worker and self.worker.isRunning() and not getattr(self, "_cancelling", False):
            self._cancelling = True
            self.worker.cancel()
            self.status_label.setText("Cancelling... (close again to force)")
            event.ignore()
            return
        self._cancelling = False
        self._save_preview_layout()
        self._stop_worker_safely()
        super().closeEvent(event)


class GoogleSearchDialog(QDialog):
    """Customize Google Search query template with %tag% chips, live preview, and saved presets."""

    def __init__(
        self,
        settings: QSettings,
        sample_track: Optional[Track] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.settings = settings
        self.sample_track = sample_track
        self.chosen_action: str = ""  # "search_and_save", "search_once", "save_only"
        self.chosen_template: str = ""

        self.setWindowTitle("Customize Google Search")
        self.resize(620, 290)
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        hint = QLabel(
            "Combine any song tag (%artist%, %album%, %title%, %year%, etc.) with any text you want to search on Google."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # Aligned Preset & Template rows
        form_grid = QGridLayout()
        form_grid.setHorizontalSpacing(8)
        form_grid.setVerticalSpacing(6)
        form_grid.setColumnStretch(1, 1)

        preset_lbl = QLabel("Saved Presets:")
        preset_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.preset_combo = QComboBox()
        self.preset_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        preset_btns = QHBoxLayout()
        preset_btns.setContentsMargins(0, 0, 0, 0)
        preset_btns.setSpacing(4)
        self.save_preset_btn = QPushButton("Save Preset")
        self.save_preset_btn.clicked.connect(self._save_preset)
        self.remove_preset_btn = QPushButton("Remove")
        self.remove_preset_btn.clicked.connect(self._remove_preset)
        preset_btns.addWidget(self.save_preset_btn)
        preset_btns.addWidget(self.remove_preset_btn)

        form_grid.addWidget(preset_lbl, 0, 0)
        form_grid.addWidget(self.preset_combo, 0, 1)
        form_grid.addLayout(preset_btns, 0, 2)

        tpl_lbl = QLabel("Search Template:")
        tpl_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.template_edit = QLineEdit()
        self.template_edit.setClearButtonEnabled(True)
        self.template_edit.setPlaceholderText(DEFAULT_GOOGLE_SEARCH_TEMPLATE)

        form_grid.addWidget(tpl_lbl, 1, 0)
        form_grid.addWidget(self.template_edit, 1, 1, 1, 2)
        layout.addLayout(form_grid)

        # Clickable tag chips (2 rows or wrapping horizontal strip)
        chips_grid = QGridLayout()
        chips_grid.setHorizontalSpacing(4)
        chips_grid.setVerticalSpacing(4)
        for i, (token, label_name) in enumerate(GOOGLE_TAG_CHIPS):
            chip = QPushButton(token)
            chip.setToolTip(f"Insert {label_name} ({token})")
            chip.setStyleSheet(
                "QPushButton { padding: 2px 6px; font-size: 11px; border-radius: 4px; }"
            )
            chip.clicked.connect(lambda _chk=False, t=token: self._insert_token(t))
            chips_grid.addWidget(chip, i // 5, i % 5)
        layout.addLayout(chips_grid)

        # Live preview
        self.preview_label = QLabel("")
        self.preview_label.setWordWrap(True)
        self.preview_label.setStyleSheet(
            "QLabel { padding: 6px 8px; border-radius: 6px; "
            "background-color: rgba(128, 128, 128, 0.12); }"
        )
        layout.addWidget(self.preview_label)

        # Action buttons
        btn_row = QHBoxLayout()
        reset_btn = QPushButton("Reset Default")
        reset_btn.clicked.connect(self._reset_default)
        btn_row.addWidget(reset_btn)
        btn_row.addStretch(1)

        self.save_only_btn = QPushButton("Save Default")
        self.save_only_btn.clicked.connect(lambda: self._finish("save_only"))

        self.search_once_btn = QPushButton("Search Once")
        self.search_once_btn.setEnabled(sample_track is not None)
        self.search_once_btn.clicked.connect(lambda: self._finish("search_once"))

        self.search_save_btn = QPushButton("Search && Set Default")
        self.search_save_btn.setDefault(True)
        self.search_save_btn.setEnabled(sample_track is not None)
        self.search_save_btn.clicked.connect(lambda: self._finish("search_and_save"))

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)

        btn_row.addWidget(self.save_only_btn)
        btn_row.addWidget(self.search_once_btn)
        btn_row.addWidget(self.search_save_btn)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

        self._load_presets()
        self.preset_combo.activated.connect(self._on_preset_selected)
        self.template_edit.textChanged.connect(self._update_preview)
        self._update_preview()

    def _load_presets(self):
        raw = self.settings.value("google_search_presets", None)
        presets: list[str] = []
        if isinstance(raw, list):
            presets = [str(p).strip() for p in raw if str(p).strip()]
        elif isinstance(raw, str) and raw.strip():
            presets = [raw.strip()]
        if not presets:
            presets = list(DEFAULT_GOOGLE_SEARCH_PRESETS)

        active = self.settings.value(
            "google_search_template", DEFAULT_GOOGLE_SEARCH_TEMPLATE, type=str
        ).strip()
        if not active:
            active = DEFAULT_GOOGLE_SEARCH_TEMPLATE
        if active not in presets:
            presets.insert(0, active)

        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        for p in presets:
            self.preset_combo.addItem(p)
        idx = self.preset_combo.findText(active)
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        self.preset_combo.blockSignals(False)
        self.template_edit.setText(active)

    def _persist_presets(self):
        items = [self.preset_combo.itemText(i) for i in range(self.preset_combo.count())]
        self.settings.setValue("google_search_presets", items)

    def _on_preset_selected(self, idx: int):
        if idx >= 0:
            self.template_edit.setText(self.preset_combo.itemText(idx))

    def _save_preset(self):
        tpl = self.template_edit.text().strip()
        if not tpl:
            return
        idx = self.preset_combo.findText(tpl)
        if idx < 0:
            self.preset_combo.insertItem(0, tpl)
            self.preset_combo.setCurrentIndex(0)
        else:
            self.preset_combo.setCurrentIndex(idx)
        self._persist_presets()

    def _remove_preset(self):
        idx = self.preset_combo.currentIndex()
        if idx >= 0 and self.preset_combo.count() > 1:
            self.preset_combo.removeItem(idx)
            self._persist_presets()

    def _reset_default(self):
        self.template_edit.setText(DEFAULT_GOOGLE_SEARCH_TEMPLATE)

    def _insert_token(self, token: str):
        self.template_edit.insert(token)
        self.template_edit.setFocus()

    def _update_preview(self):
        tpl = self.template_edit.text().strip()
        if self.sample_track is not None:
            q = build_custom_google_query(self.sample_track, tpl)
            self.preview_label.setText(f'<b>Google Preview:</b> "{html.escape(q)}"')
        else:
            self.preview_label.setText(
                f"<b>Template:</b> {html.escape(tpl or DEFAULT_GOOGLE_SEARCH_TEMPLATE)}"
            )
        has_tpl = bool(tpl)
        self.save_only_btn.setEnabled(has_tpl)
        if self.sample_track is not None:
            self.search_once_btn.setEnabled(has_tpl)
            self.search_save_btn.setEnabled(has_tpl)

    def _finish(self, action: str):
        tpl = self.template_edit.text().strip() or DEFAULT_GOOGLE_SEARCH_TEMPLATE
        self.chosen_template = tpl
        self.chosen_action = action
        if action in {"search_and_save", "save_only"}:
            self.settings.setValue("google_search_template", tpl)
            if self.preset_combo.findText(tpl) < 0:
                self.preset_combo.insertItem(0, tpl)
            self._persist_presets()
        self.accept()


class _AddTagDialog(QDialog):
    """Small validated dialog to add a new tag key + value to an audio file."""

    def __init__(
        self,
        container_kind: str,
        existing_keys: set[str],
        parent=None,
    ):
        super().__init__(parent)
        self.container_kind = container_kind
        self.existing_keys = {k.lower() for k in existing_keys}
        self.canonical_key: str = ""
        self.tag_value: str = ""

        self.setWindowTitle("Add Tag")
        self.resize(460, 200)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        form = QGridLayout()
        form.addWidget(QLabel("Tag Name:"), 0, 0)
        self.key_combo = QComboBox()
        self.key_combo.setEditable(True)
        self.key_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        for sug in COMMON_TAG_SUGGESTIONS:
            ok, canon, _err = validate_new_tag_key(sug, container_kind)
            if ok and canon.lower() not in self.existing_keys:
                self.key_combo.addItem(sug)
        self.key_combo.setCurrentText("")
        if self.key_combo.lineEdit() is not None:
            self.key_combo.lineEdit().setPlaceholderText(
                "Pick a standard tag or type a custom tag name (e.g. PUBLISHER, ISRC, MOOD)..."
            )
        form.addWidget(self.key_combo, 0, 1)

        form.addWidget(QLabel("Value:"), 1, 0)
        self.val_edit = QLineEdit()
        self.val_edit.setPlaceholderText("Enter tag value...")
        form.addWidget(self.val_edit, 1, 1)
        layout.addLayout(form)

        self.validation_label = QLabel("")
        self.validation_label.setWordWrap(True)
        layout.addWidget(self.validation_label)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.add_btn = QPushButton("Add Tag")
        self.add_btn.setDefault(True)
        self.add_btn.setEnabled(False)
        self.add_btn.clicked.connect(self._on_add)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.add_btn)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

        self.key_combo.editTextChanged.connect(self._validate)
        self.val_edit.textChanged.connect(self._validate)
        self._validate()

    def _validate(self):
        raw_k = self.key_combo.currentText().strip()
        val = self.val_edit.text().strip()
        if not raw_k:
            self.validation_label.setText("")
            self.add_btn.setEnabled(False)
            return
        ok, canon, err = validate_new_tag_key(raw_k, self.container_kind)
        if not ok:
            self.validation_label.setStyleSheet("color: #dc2626; font-size: 11px;")
            self.validation_label.setText(err)
            self.add_btn.setEnabled(False)
            return
        if canon.lower() in self.existing_keys:
            self.validation_label.setStyleSheet("color: #d97706; font-size: 11px;")
            self.validation_label.setText(
                f"Tag '{canon}' already exists in this song — edit it directly in the table."
            )
            self.add_btn.setEnabled(False)
            return
        self.validation_label.setStyleSheet("color: #16a34a; font-size: 11px;")
        if canon != raw_k:
            self.validation_label.setText(f"Valid tag — will be saved as: {canon}")
        else:
            self.validation_label.setText(f"Valid tag: {canon}")
        self.canonical_key = canon
        self.add_btn.setEnabled(bool(val))

    def _on_add(self):
        self._validate()
        if not self.add_btn.isEnabled():
            return
        self.tag_value = self.val_edit.text().strip()
        self.accept()


class AllTagsDialog(QDialog):
    """Unified Song Properties (read-only) & All Tags editor (Alt+Enter / Ctrl+E), with Prev/Next navigation."""

    def __init__(
        self,
        track: Track,
        library_root: Optional[Path] = None,
        before_start_cb: Optional[Callable[[list[Track]], None]] = None,
        on_saved_cb: Optional[Callable[[Track, Track, RawTagEditAction], None]] = None,
        track_list: Optional[list[Track]] = None,
        current_index: int = 0,
        initial_tab: str = "tags",  # "properties" or "tags"
        on_open_folder_cb: Optional[Callable[[Track], None]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.track_list: list[Track] = list(track_list) if track_list else [track]
        self.current_index: int = max(0, min(current_index, len(self.track_list) - 1))
        self.track: Track = self.track_list[self.current_index]
        self.library_root = library_root
        self.before_start_cb = before_start_cb
        self.on_saved_cb = on_saved_cb
        self._on_open_folder_cb = on_open_folder_cb
        self._updating_table = False
        self.container_label: str = ""
        self.container_kind: str = "unknown"
        self._orig_entries: list[RawTagEntry] = []
        self._orig_by_key: dict[str, RawTagEntry] = {}
        self._rows: list[dict] = []
        self._plain_report: str = ""

        self.resize(780, 580)
        self.setMinimumSize(600, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # --- Zone 1: Shared Track Header Card (Cover + Track Info on left, Counter + Prev/Next on right) ---
        hdr_card = QFrame()
        hdr_card.setObjectName("all_tags_hdr")
        hdr_card.setStyleSheet(
            "QFrame#all_tags_hdr {"
            "  border: 1px solid rgba(128, 128, 128, 0.35);"
            "  border-radius: 7px;"
            "}"
        )
        hdr_row = QHBoxLayout(hdr_card)
        hdr_row.setContentsMargins(10, 8, 10, 8)
        hdr_row.setSpacing(10)

        self.cover_lbl = QLabel()
        self.cover_lbl.setFixedSize(72, 72)
        self.cover_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover_lbl.setStyleSheet(
            "QLabel { border: 1px solid rgba(128,128,128,0.35); border-radius: 5px; "
            "background: rgba(128,128,128,0.08); color: #888; font-size: 10px; }"
        )
        hdr_row.addWidget(self.cover_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        info_col = QVBoxLayout()
        info_col.setContentsMargins(0, 0, 0, 0)
        info_col.setSpacing(2)
        self.hdr_lbl = QLabel("")
        self.hdr_lbl.setWordWrap(False)
        self.hdr_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.hdr_lbl.setMinimumWidth(80)
        self.spec_lbl = ElidedLabel("")
        self.spec_lbl.setStyleSheet("color: #6b7280; font-size: 11px;")
        self.path_lbl = ElidedLabel("")
        self.path_lbl.setStyleSheet("color: #6b7280; font-size: 11px;")
        info_col.addWidget(self.hdr_lbl)
        info_col.addWidget(self.spec_lbl)
        info_col.addWidget(self.path_lbl)
        hdr_row.addLayout(info_col, 1)

        nav_row = QHBoxLayout()
        nav_row.setContentsMargins(0, 0, 0, 0)
        nav_row.setSpacing(4)
        self.pos_lbl = QLabel("")
        self.pos_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.pos_lbl.setStyleSheet("color: #6b7280; font-size: 11px;")

        self.prev_btn = QPushButton("Prev")
        self.prev_btn.setIcon(ui_icon("go-previous", QStyle.StandardPixmap.SP_ArrowBack))
        self.prev_btn.setToolTip("Previous song (Alt+Left)")
        self.prev_btn.clicked.connect(lambda: self.step_track(-1))

        self.next_btn = QPushButton("Next")
        self.next_btn.setIcon(ui_icon("go-next", QStyle.StandardPixmap.SP_ArrowForward))
        self.next_btn.setToolTip("Next song (Alt+Right)")
        self.next_btn.clicked.connect(lambda: self.step_track(1))

        nav_row.addWidget(self.pos_lbl)
        nav_row.addSpacing(4)
        nav_row.addWidget(self.prev_btn)
        nav_row.addWidget(self.next_btn)
        hdr_row.addLayout(nav_row)
        layout.addWidget(hdr_card)

        # --- Zone 2: Unified 2-Tab Widget (Tab 0: Properties, Tab 1: All Tags Editor) ---
        self.tabs = QTabWidget()

        # Tab 0: Properties (read-only technical, file, ReplayGain & core metadata)
        props_tab = QWidget()
        props_lay = QVBoxLayout(props_tab)
        props_lay.setContentsMargins(6, 6, 6, 6)
        props_lay.setSpacing(6)

        self.props_tree = QTreeWidget()
        self.props_tree.setColumnCount(2)
        self.props_tree.setHeaderLabels(["Property", "Value"])
        self.props_tree.setAlternatingRowColors(True)
        self.props_tree.setRootIsDecorated(True)
        self.props_tree.setUniformRowHeights(False)
        self.props_tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.props_tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        phdr = self.props_tree.header()
        phdr.setStretchLastSection(True)
        phdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        phdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.props_tree.setColumnWidth(0, 190)
        props_lay.addWidget(self.props_tree, 1)

        props_btn_row = QHBoxLayout()
        props_btn_row.setSpacing(6)
        self.copy_all_btn = QPushButton("Copy All Info")
        self.copy_all_btn.setIcon(ui_icon("edit-copy", QStyle.StandardPixmap.SP_DirLinkIcon))
        self.copy_all_btn.clicked.connect(self._copy_all_info)
        props_btn_row.addWidget(self.copy_all_btn)

        self.open_dir_btn = QPushButton("Open Folder")
        self.open_dir_btn.setIcon(ui_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon))
        self.open_dir_btn.clicked.connect(self._open_folder)
        self.open_dir_btn.setVisible(self._on_open_folder_cb is not None)
        props_btn_row.addWidget(self.open_dir_btn)
        props_btn_row.addStretch()
        props_lay.addLayout(props_btn_row)
        self.tabs.addTab(props_tab, "Properties")

        # Tab 1: All Tags (editable tag inspector with live tag filter)
        tags_tab = QWidget()
        tags_lay = QVBoxLayout(tags_tab)
        tags_lay.setContentsMargins(6, 6, 6, 6)
        tags_lay.setSpacing(6)

        toolbar_row = QHBoxLayout()
        toolbar_row.setSpacing(6)
        self.filter_edit = QLineEdit()
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setPlaceholderText("Filter tags by name or value...")
        self.filter_edit.textChanged.connect(self._apply_row_filter)
        toolbar_row.addWidget(self.filter_edit, 1)

        self.add_tag_btn = QPushButton("Add Tag...")
        self.add_tag_btn.setIcon(
            ui_icon("list-add", QStyle.StandardPixmap.SP_FileDialogNewFolder)
        )
        self.add_tag_btn.clicked.connect(self._add_tag)

        self.del_tag_btn = QPushButton("Delete")
        self.del_tag_btn.setIcon(
            ui_icon("list-remove", QStyle.StandardPixmap.SP_DialogDiscardButton)
        )
        self.del_tag_btn.setEnabled(False)
        self.del_tag_btn.clicked.connect(self._toggle_delete_selected)

        self.revert_btn = QPushButton("Revert")
        self.revert_btn.setToolTip("Discard all unsaved edits for this song")
        self.revert_btn.setEnabled(False)
        self.revert_btn.clicked.connect(self._reset_from_original)

        toolbar_row.addWidget(self.add_tag_btn)
        toolbar_row.addWidget(self.del_tag_btn)
        toolbar_row.addWidget(self.revert_btn)
        tags_lay.addLayout(toolbar_row)

        self.tags_table = QTableWidget(0, 3)
        self.tags_table.setHorizontalHeaderLabels(["Tag", "Value", "Status"])
        self.tags_table.setAlternatingRowColors(True)
        self.tags_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tags_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tags_table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.tags_table.verticalHeader().setVisible(False)
        hdr = self.tags_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tags_table.itemChanged.connect(self._on_cell_edited)
        self.tags_table.itemSelectionChanged.connect(self._update_row_buttons)
        tags_lay.addWidget(self.tags_table, 1)

        self.tabs.addTab(tags_tab, "All Tags")
        self.tabs.setCurrentIndex(0 if initial_tab == "properties" else 1)
        layout.addWidget(self.tabs, 1)

        # --- Zone 3: Footer (Summary on left, Save / Close on right) ---
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(6)
        self.summary_label = QLabel("")
        self.summary_label.setStyleSheet("color: #6b7280; font-size: 12px;")
        bottom_row.addWidget(self.summary_label, 1)

        self.save_btn = QPushButton("Save Changes")
        self.save_btn.setDefault(True)
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._save_changes)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.reject)

        bottom_row.addWidget(self.save_btn)
        bottom_row.addWidget(close_btn)
        layout.addLayout(bottom_row)

        QShortcut(QKeySequence("Alt+Left"), self).activated.connect(lambda: self.step_track(-1))
        QShortcut(QKeySequence("Alt+Right"), self).activated.connect(lambda: self.step_track(1))
        copy_prop_sc = QShortcut(QKeySequence.StandardKey.Copy, self.props_tree)
        copy_prop_sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        copy_prop_sc.activated.connect(self._copy_selected_prop)

        self._load_track_at(self.current_index)

    def _has_unsaved_changes(self) -> bool:
        after_set, after_delete, _, _ = self._compute_diff()
        return bool(after_set or after_delete)

    def _load_track_at(self, idx: int):
        self.current_index = max(0, min(idx, len(self.track_list) - 1))
        self.track = self.track_list[self.current_index]
        self.container_label, self.container_kind, self._orig_entries = read_all_track_tags(
            self.track.abs_path
        )
        self._orig_by_key = {e.key: e for e in self._orig_entries}
        fname = Path(self.track.abs_path).name
        self.setWindowTitle(f"Properties & All Tags — {fname}")
        self.hdr_lbl.setText(
            f"<b>{html.escape(fname)}</b>  •  {html.escape(self.container_label)}"
        )
        tier = "Hi-Res" if self.track.is_hires else ("Lossless" if self.track.is_lossless else "Lossy")
        spec_parts = [
            self.track.fmt,
            tier,
            format_sample_spec(self.track),
            f"{self.track.bitrate} kbps" if self.track.bitrate > 0 else "",
            format_duration(self.track.duration),
            format_size(self.track.size),
        ]
        self.spec_lbl.setText(" · ".join(p for p in spec_parts if p))
        self.path_lbl.setText(self.track.abs_path)
        self.path_lbl.setToolTip(self.track.abs_path)
        can_add = self.container_kind != "unknown"
        self.add_tag_btn.setEnabled(can_add)
        self.add_tag_btn.setToolTip(
            "Add a new tag to this song"
            if can_add
            else "This audio format is read-only and cannot store embedded tags"
        )

        total = len(self.track_list)
        has_multi = total > 1
        self.prev_btn.setVisible(has_multi)
        self.next_btn.setVisible(has_multi)
        self.pos_lbl.setVisible(has_multi)
        self.prev_btn.setEnabled(self.current_index > 0)
        self.next_btn.setEnabled(self.current_index < total - 1)
        self.pos_lbl.setText(f"{self.current_index + 1} / {total}")
        self.tabs.setTabText(1, f"All Tags ({len(self._orig_entries)})")
        self._populate_properties_tab()
        self._reset_from_original()

    @staticmethod
    def _probe_extra_audio_info(path: Path) -> tuple[str, str, str]:
        """Return (channels_str, exact_duration_str, md5_str) via read-only Mutagen probe."""
        ch_str = ""
        dur_exact = ""
        md5_str = ""
        try:
            import mutagen

            audio = mutagen.File(str(path), easy=False)
            info = getattr(audio, "info", None) if audio is not None else None
            if info is not None:
                ch = getattr(info, "channels", 0) or 0
                if ch == 1:
                    ch_str = "1 (Mono)"
                elif ch == 2:
                    ch_str = "2 (Stereo)"
                elif ch == 6:
                    ch_str = "6 (5.1 Surround)"
                elif ch == 8:
                    ch_str = "8 (7.1 Surround)"
                elif ch > 0:
                    ch_str = str(ch)
                length = getattr(info, "length", 0.0) or 0.0
                if length > 0:
                    dur_exact = f"{format_duration(int(round(length)))} ({length:.2f} s)"
                md5_val = getattr(info, "md5_signature", 0) or 0
                if isinstance(md5_val, int) and md5_val > 0:
                    md5_str = f"{md5_val:032x}"
        except Exception:
            pass
        return ch_str, dur_exact, md5_str

    def _populate_properties_tab(self):
        trk = self.track
        path = Path(trk.abs_path)
        tier = "Hi-Res" if trk.is_hires else ("Lossless" if trk.is_lossless else "Lossy")

        art_info = "None"
        payload = extract_track_artwork(path) if path.is_file() else None
        if payload is not None and payload.data:
            pm = QPixmap()
            if pm.loadFromData(payload.data):
                scaled = pm.scaled(
                    68,
                    68,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self.cover_lbl.setPixmap(scaled)
                self.cover_lbl.setText("")
                kb = len(payload.data) / 1024.0
                fmt_label = payload.mime.split("/")[-1].upper() if payload.mime else "IMAGE"
                art_info = f"Yes — {pm.width()} × {pm.height()} px · {fmt_label} · {kb:.1f} KB"
            else:
                self.cover_lbl.setPixmap(QPixmap())
                self.cover_lbl.setText("No Cover")
        else:
            self.cover_lbl.setPixmap(QPixmap())
            self.cover_lbl.setText("No Cover")

        mtime_str = ""
        size_bytes = trk.size
        try:
            st = path.stat()
            size_bytes = st.st_size
            mtime_str = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        except OSError:
            pass
        ch_str, dur_exact, md5_str = self._probe_extra_audio_info(path)
        if not dur_exact and trk.duration > 0:
            dur_exact = f"{format_duration(trk.duration)} ({trk.duration} s)"

        yr_str = trk.raw_date or (str(trk.year) if trk.year is not None else "")
        track_disp = ""
        if trk.track_num is not None:
            track_disp = (
                f"{trk.track_num}/{trk.track_total}" if trk.track_total else str(trk.track_num)
            )
        disc_disp = ""
        if trk.disc_num is not None:
            disc_disp = (
                f"{trk.disc_num}/{trk.disc_total}" if trk.disc_total else str(trk.disc_num)
            )
        sr_str = ""
        if trk.sample_rate > 0:
            khz = trk.sample_rate / 1000.0
            khz_s = f"{khz:.1f}".rstrip("0").rstrip(".")
            sr_str = f"{trk.sample_rate:,} Hz ({khz_s} kHz)"
        bd_str = format_bit_depth(trk) or "N/A (lossy)"
        br_str = f"{trk.bitrate:,} kbps" if trk.bitrate > 0 else ""

        sections: list[tuple[str, list[tuple[str, str]]]] = [
            (
                "File Information",
                [
                    ("File Name", path.name),
                    ("Folder", str(path.parent)),
                    ("Full Path", str(path)),
                    ("File Size", f"{format_size(size_bytes)} ({size_bytes:,} bytes)"),
                    ("Last Modified", mtime_str or "—"),
                ],
            ),
            (
                "Audio & Technical",
                [
                    ("Format / Codec", trk.fmt or "—"),
                    ("Tag Container", self.container_label or "—"),
                    ("Quality Tier", tier),
                    ("Duration", dur_exact or "—"),
                    ("Sample Rate", sr_str or "—"),
                    ("Bit Depth", bd_str),
                    ("Bitrate", br_str or "—"),
                    ("Channels", ch_str or "—"),
                    *([] if not md5_str else [("Audio MD5", md5_str)]),
                    ("Embedded Cover Art", art_info),
                ],
            ),
            (
                "ReplayGain",
                [
                    ("Track Gain", trk.rg_track_gain or "—"),
                    ("Track Peak", trk.rg_track_peak or "—"),
                    ("Album Gain", trk.rg_album_gain or "—"),
                    ("Album Peak", trk.rg_album_peak or "—"),
                ],
            ),
            (
                "Core Metadata",
                [
                    ("Title", trk.title or "—"),
                    ("Artist", trk.artist or "—"),
                    ("Album Artist", trk.album_artist or "—"),
                    ("Album", trk.album or "—"),
                    ("Track #", track_disp or "—"),
                    ("Disc #", disc_disp or "—"),
                    ("Year / Date", yr_str or "—"),
                    ("Genre", trk.genre or "—"),
                    ("Language", trk.language or "—"),
                    ("Composer", trk.composer or "—"),
                    ("Comment", trk.comment or "—"),
                ],
            ),
        ]

        self.props_tree.clear()
        cat_font = QFont()
        cat_font.setBold(True)
        report_lines: list[str] = []
        for sec_name, rows in sections:
            cat_item = QTreeWidgetItem([sec_name, ""])
            cat_item.setFont(0, cat_font)
            cat_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.props_tree.addTopLevelItem(cat_item)
            cat_item.setFirstColumnSpanned(True)
            cat_item.setExpanded(True)
            report_lines.append(f"[{sec_name}]")
            for k, v in rows:
                child = QTreeWidgetItem([k, v])
                child.setToolTip(1, v)
                cat_item.addChild(child)
                report_lines.append(f"{k}: {v}")
            report_lines.append("")
        self._plain_report = "\n".join(report_lines).strip()

    def _copy_selected_prop(self):
        item = self.props_tree.currentItem()
        if item is not None and item.parent() is not None:
            QApplication.clipboard().setText(item.text(1))

    def _copy_all_info(self):
        if self._plain_report:
            QApplication.clipboard().setText(self._plain_report)

    def _open_folder(self):
        if self._on_open_folder_cb is not None:
            self._on_open_folder_cb(self.track)

    def step_track(self, delta: int) -> bool:
        target_idx = self.current_index + delta
        if not (0 <= target_idx < len(self.track_list)):
            return False
        if self._has_unsaved_changes():
            fname = Path(self.track.abs_path).name
            ans = QMessageBox.question(
                self,
                "Unsaved Tag Changes",
                f"You have unsaved changes for:\n{fname}\n\nSave changes before switching songs?",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save,
            )
            if ans == QMessageBox.StandardButton.Cancel:
                return False
            if ans == QMessageBox.StandardButton.Save:
                if not self._save_changes():
                    return False
        try:
            self._load_track_at(target_idx)
            return True
        except Exception as exc:
            QMessageBox.critical(self, "Could Not Read Tags", str(exc))
            return False

    def _reset_from_original(self):
        self._rows = [
            {
                "key": e.key,
                "label": e.label,
                "value": e.value,
                "orig_value": e.value,
                "editable": e.editable,
                "is_new": False,
                "deleted": False,
            }
            for e in self._orig_entries
        ]
        self._rebuild_table()

    def _rebuild_table(self):
        self._updating_table = True
        self.tags_table.setRowCount(len(self._rows))
        dark = QApplication.palette().color(QPalette.ColorRole.Base).lightness() < 128

        for r, row_data in enumerate(self._rows):
            tag_item = QTableWidgetItem(row_data["label"])
            tag_item.setToolTip(f"Key: {row_data['key']}")
            tag_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)

            val_item = QTableWidgetItem(row_data["value"])
            val_item.setToolTip(row_data["value"])
            if row_data["editable"] and not row_data["deleted"]:
                val_item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsEditable
                )
            else:
                val_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)

            status_txt = "Read-Only" if not row_data["editable"] else ""
            bg: Optional[QColor] = None
            fg: Optional[QColor] = None
            strike = False

            if not row_data["editable"]:
                fg = QColor(148, 163, 184) if dark else QColor(107, 114, 128)
            elif row_data["deleted"]:
                status_txt = "Delete"
                bg = QColor(127, 29, 29, 75) if dark else QColor(254, 202, 202, 160)
                fg = QColor(248, 113, 113) if dark else QColor(185, 28, 28)
                strike = True
            elif row_data["is_new"]:
                status_txt = "Added"
                bg = QColor(20, 83, 45, 75) if dark else QColor(187, 247, 208, 160)
            elif row_data["value"] != row_data["orig_value"]:
                status_txt = "Edited"
                bg = QColor(217, 119, 6, 55) if dark else QColor(254, 240, 138, 140)

            st_item = QTableWidgetItem(status_txt)
            st_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)

            for cell in (tag_item, val_item, st_item):
                if bg is not None:
                    cell.setBackground(QBrush(bg))
                if fg is not None:
                    cell.setForeground(QBrush(fg))
                if strike:
                    f = cell.font()
                    f.setStrikeOut(True)
                    cell.setFont(f)

            self.tags_table.setItem(r, 0, tag_item)
            self.tags_table.setItem(r, 1, val_item)
            self.tags_table.setItem(r, 2, st_item)

        self._updating_table = False
        self._apply_row_filter()
        self._update_summary()
        self._update_row_buttons()

    def _apply_row_filter(self):
        q = self.filter_edit.text().strip().lower()
        for r, row_data in enumerate(self._rows):
            if not q:
                self.tags_table.setRowHidden(r, False)
            else:
                match = (
                    q in row_data["label"].lower()
                    or q in row_data["key"].lower()
                    or q in row_data["value"].lower()
                )
                self.tags_table.setRowHidden(r, not match)

    def _on_cell_edited(self, item: QTableWidgetItem):
        if self._updating_table or item.column() != 1:
            return
        r = item.row()
        if not (0 <= r < len(self._rows) and self._rows[r]["editable"]):
            return
        row_data = self._rows[r]
        row_data["value"] = item.text()
        dark = self.palette().color(self.backgroundRole()).lightness() < 128
        status_txt = ""
        bg: Optional[QColor] = None
        if row_data["is_new"]:
            status_txt = "Added" if row_data["value"] != "" else ""
            if row_data["value"] != "":
                bg = QColor(20, 83, 45, 75) if dark else QColor(187, 247, 208, 160)
        elif row_data["value"] != row_data["orig_value"]:
            status_txt = "Edited"
            bg = QColor(217, 119, 6, 55) if dark else QColor(254, 240, 138, 140)
        brush = QBrush(bg) if bg is not None else QBrush()
        self._updating_table = True
        try:
            item.setToolTip(row_data["value"])
            st_item = self.tags_table.item(r, 2)
            if st_item is not None:
                st_item.setText(status_txt)
            for c_i in (0, 1, 2):
                cell = self.tags_table.item(r, c_i)
                if cell is not None:
                    cell.setBackground(brush)
        finally:
            self._updating_table = False
        self._update_summary()

    def _selected_row_idx(self) -> int:
        rows = self.tags_table.selectionModel().selectedRows()
        if not rows:
            return -1
        return rows[0].row()

    def _update_row_buttons(self):
        r = self._selected_row_idx()
        if 0 <= r < len(self._rows) and self._rows[r]["editable"]:
            self.del_tag_btn.setEnabled(True)
            self.del_tag_btn.setText("Restore" if self._rows[r]["deleted"] else "Delete")
        else:
            self.del_tag_btn.setEnabled(False)
            self.del_tag_btn.setText("Delete")

    def _add_tag(self):
        existing = {r["key"] for r in self._rows if not r["deleted"]}
        dlg = _AddTagDialog(self.container_kind, existing, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.canonical_key:
            self.add_tag_entry(dlg.canonical_key, dlg.tag_value)

    def add_tag_entry(self, key: str, value: str):
        """Programmatically adds a validated tag entry (used by Add Tag dialog and tests)."""
        for idx, row in enumerate(self._rows):
            if row["key"] == key and row["editable"]:
                row["deleted"] = False
                row["value"] = value
                self._rebuild_table()
                self.tags_table.selectRow(idx)
                return
        self._rows.append(
            {
                "key": key,
                "label": key,
                "value": value,
                "orig_value": "",
                "editable": True,
                "is_new": True,
                "deleted": False,
            }
        )
        self._rebuild_table()
        self.tags_table.selectRow(len(self._rows) - 1)

    def _toggle_delete_selected(self):
        r = self._selected_row_idx()
        if not (0 <= r < len(self._rows)) or not self._rows[r]["editable"]:
            return
        if self._rows[r]["is_new"]:
            del self._rows[r]
        else:
            self._rows[r]["deleted"] = not self._rows[r]["deleted"]
        self._rebuild_table()

    def _compute_diff(self) -> tuple[dict[str, str], list[str], dict[str, str], list[str]]:
        """Returns (after_set, after_delete, before_set, before_delete)."""
        after_set: dict[str, str] = {}
        after_delete: list[str] = []
        before_set: dict[str, str] = {}
        before_delete: list[str] = []

        for row in self._rows:
            if not row["editable"]:
                continue
            k = row["key"]
            if row["is_new"]:
                if not row["deleted"] and row["value"] != "":
                    after_set[k] = row["value"]
                    before_delete.append(k)
            elif row["deleted"]:
                after_delete.append(k)
                before_set[k] = row["orig_value"]
            elif row["value"] != row["orig_value"]:
                after_set[k] = row["value"]
                before_set[k] = row["orig_value"]

        return after_set, after_delete, before_set, before_delete

    def _update_summary(self):
        n_edit = sum(
            1
            for r in self._rows
            if r["editable"]
            and not r["is_new"]
            and not r["deleted"]
            and r["value"] != r["orig_value"]
        )
        n_add = sum(
            1
            for r in self._rows
            if r["editable"] and r["is_new"] and not r["deleted"] and r["value"] != ""
        )
        n_del = sum(1 for r in self._rows if r["editable"] and not r["is_new"] and r["deleted"])
        has_changes = bool(n_edit or n_add or n_del)

        parts: list[str] = [f"{len(self._rows)} tag(s)"]
        if n_edit:
            parts.append(f"{n_edit} edited")
        if n_add:
            parts.append(f"{n_add} added")
        if n_del:
            parts.append(f"{n_del} to delete")
        if not has_changes:
            parts.append("No unsaved changes")
        self.summary_label.setText("  •  ".join(parts))
        self.save_btn.setEnabled(has_changes)
        self.revert_btn.setEnabled(has_changes)

    def _confirm_unsaved_before_close(self) -> bool:
        if not self._has_unsaved_changes() or not self.isVisible():
            return True
        fname = Path(self.track.abs_path).name
        ans = QMessageBox.question(
            self,
            "Unsaved Tag Changes",
            f"You have unsaved changes for:\n{fname}\n\nSave changes before closing?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if ans == QMessageBox.StandardButton.Cancel:
            return False
        if ans == QMessageBox.StandardButton.Save:
            return self._save_changes()
        return True

    def reject(self):
        if not self._confirm_unsaved_before_close():
            return
        super().reject()

    def closeEvent(self, event: QCloseEvent):
        if not self._confirm_unsaved_before_close():
            event.ignore()
            return
        super().closeEvent(event)

    def _save_changes(self) -> bool:
        after_set, after_delete, before_set, before_delete = self._compute_diff()
        if not after_set and not after_delete:
            return True
        if self.before_start_cb is not None:
            self.before_start_cb([self.track])

        try:
            updated_track = atomic_apply_raw_tag_changes(
                self.track,
                set_tags=after_set,
                delete_keys=after_delete,
                library_root=self.library_root,
            )
        except Exception as exc:
            QMessageBox.critical(self, "Tag Save Error", f"Could not save tags:\n{exc}")
            return False

        action = RawTagEditAction(
            label=f"Edit All Tags ({Path(self.track.abs_path).name})",
            abs_path=self.track.abs_path,
            before_set=before_set,
            before_delete=before_delete,
            after_set=after_set,
            after_delete=after_delete,
        )
        old_track = self.track
        self.track = updated_track
        self.track_list[self.current_index] = updated_track
        if self.on_saved_cb is not None:
            self.on_saved_cb(old_track, updated_track, action)

        # Reload from disk so dialog stays open & clean for Prev/Next stepping
        self._load_track_at(self.current_index)
        self.summary_label.setText(f"{len(self._rows)} tag(s)  •  Saved!")
        return True

