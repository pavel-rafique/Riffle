"""Online Auto-Tagger & Tagging Rules dialogs for Riffle (Ctrl+Shift+L)."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Callable, Optional, Sequence

from PyQt6.QtCore import QEventLoop, QSettings, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QCloseEvent, QColor, QImage, QKeySequence, QMouseEvent, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStyle,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from riffle.player import ElidedLabel
from riffle.scanner import Track
from riffle.tag_editor import ArtworkPayload, extract_track_artwork
from riffle.tag_lookup import (
    DEFAULT_GEMINI_MODEL,
    GEMINI_MODEL_SUGGESTIONS,
    LookupCandidate,
    SOURCE_MODES,
    TAG_LOOKUP_FIELDS,
    TAG_LOOKUP_FIELD_LABELS,
    TagLookupRules,
    TagLookupWorker,
    TrackLookupResult,
    delete_custom_rule_preset,
    fetch_cover_art_payload,
    list_gemini_models,
    load_custom_rule_presets,
    normalize_candidate_for_riffle,
    save_custom_rule_preset,
    test_gemini_connection,
)
from riffle.ui.common import cleanup_qthread, ui_icon
from riffle.ui.models import TrackTableModel
from riffle.ui.widgets.artwork import ArtworkZoomDialog


class _ClickableThumbLabel(QLabel):
    """Fixed-size thumbnail label that emits clicked on left-click."""

    clicked = pyqtSignal()

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


def _centered_checkbox_widget(checked: bool, on_toggled) -> tuple[QWidget, QCheckBox]:
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
    chk = QCheckBox()
    chk.setChecked(checked)
    chk.toggled.connect(on_toggled)
    lay.addWidget(chk)
    return box, chk


def _set_combo_by_data(combo: QComboBox, value: str) -> None:
    for i in range(combo.count()):
        if combo.itemData(i) == value:
            combo.setCurrentIndex(i)
            return


# ---------------------------------------------------------------------------
# Tagging Rules Configuration Dialog
# ---------------------------------------------------------------------------


class TagLookupRulesDialog(QDialog):
    """Configures Riffle's Online Auto-Tagger rules, presets, and optional Gemini API settings."""

    def __init__(
        self,
        rules: TagLookupRules,
        settings: Optional[QSettings] = None,
        initial_tab: int = 0,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Auto-Tagger Rules & Gemini Settings")
        self.resize(720, 620)
        self._settings = settings
        self._rules = TagLookupRules(**rules.__dict__)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # ---- Tab 1: Tagging Rules ----
        tab_rules = QWidget()
        rules_lay = QVBoxLayout(tab_rules)
        rules_lay.setContentsMargins(10, 10, 10, 10)
        rules_lay.setSpacing(8)

        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("<b>Rule Preset:</b>"))
        self.preset_combo = QComboBox()
        self.preset_combo.setToolTip("Select a built-in or saved custom preset to load it immediately.")
        preset_row.addWidget(self.preset_combo, 1)
        self.save_preset_btn = QPushButton("Save Preset...")
        self.save_preset_btn.setToolTip("Save current Tagging Rules (and Custom Gemini Rules) as a reusable preset.")
        self.save_preset_btn.clicked.connect(self._on_save_custom_preset)
        preset_row.addWidget(self.save_preset_btn)
        self.del_preset_btn = QPushButton("Delete")
        self.del_preset_btn.setToolTip("Delete the selected custom preset.")
        self.del_preset_btn.setEnabled(False)
        self.del_preset_btn.clicked.connect(self._on_delete_custom_preset)
        preset_row.addWidget(self.del_preset_btn)
        self.preset_combo.activated.connect(self._on_preset_activated)
        rules_lay.addLayout(preset_row)

        # Group 1: Artist & Album Artist
        grp_artist = QGroupBox("Artist && Album Artist")
        ga_grid = QGridLayout(grp_artist)
        ga_grid.setContentsMargins(10, 8, 10, 8)
        ga_grid.setHorizontalSpacing(10)
        ga_grid.setVerticalSpacing(6)
        ga_grid.setColumnStretch(1, 1)

        ga_grid.addWidget(QLabel("Featured Artists:"), 0, 0)
        self.feat_style_combo = QComboBox()
        self.feat_style_combo.addItem("Style 1: Move into Artist (; separated), clean Title", "artist")
        self.feat_style_combo.addItem("Style 2: Keep (feat. ...) in Title, main Artist only", "title")
        self.feat_style_combo.setToolTip(
            "Style 1: Title='Get Lucky', Artist='Daft Punk; Pharrell Williams'\n"
            "Style 2: Title='Get Lucky (feat. Pharrell Williams)', Artist='Daft Punk'"
        )
        ga_grid.addWidget(self.feat_style_combo, 0, 1)

        ga_grid.addWidget(QLabel("Composer in Artist:"), 1, 0)
        self.composer_in_artist_combo = QComboBox()
        self.composer_in_artist_combo.addItem("Never (Singers / Performers only)", "never")
        self.composer_in_artist_combo.addItem("Instrumental & Classical tracks only", "instrumental")
        self.composer_in_artist_combo.addItem("Always append Composer if missing", "always")
        ga_grid.addWidget(self.composer_in_artist_combo, 1, 1)

        ga_grid.addWidget(QLabel("Single-Composer OST:"), 2, 0)
        self.ost_single_combo = QComboBox()
        self.ost_single_combo.addItem("Composer / Music Director", "composer")
        self.ost_single_combo.addItem("Various Artists", "various_artists")
        self.ost_single_combo.addItem("Lead / Primary Artist", "lead_artist")
        self.ost_single_combo.addItem("Keep Source Value", "keep_source")
        self.ost_single_combo.setToolTip(
            "Film, drama, or game soundtracks by one composer (e.g. Rockstar → Album Artist = 'A. R. Rahman')."
        )
        ga_grid.addWidget(self.ost_single_combo, 2, 1)

        ga_grid.addWidget(QLabel("Multi-Composer OST:"), 3, 0)
        self.ost_multi_combo = QComboBox()
        self.ost_multi_combo.addItem("Various Artists", "various_artists")
        self.ost_multi_combo.addItem('Joint 2-3 Composers ("A & B" / "A, B & C"), VA for 4+', "joint_3")
        self.ost_multi_combo.addItem('Semicolon Multi-Value ("A; B; C")', "semicolon")
        self.ost_multi_combo.addItem("Primary / First Composer", "primary_composer")
        self.ost_multi_combo.addItem("Keep Source Value", "keep_source")
        ga_grid.addWidget(self.ost_multi_combo, 3, 1)

        ga_grid.addWidget(QLabel("2-3 Artist Joint Album:"), 4, 0)
        self.joint_aa_combo = QComboBox()
        self.joint_aa_combo.addItem('Natural Join ("A & B" / "A, B & C")', "natural")
        self.joint_aa_combo.addItem('Semicolon Multi-Value ("A; B; C")', "semicolon")
        self.joint_aa_combo.addItem("Various Artists", "various_artists")
        ga_grid.addWidget(self.joint_aa_combo, 4, 1)
        rules_lay.addWidget(grp_artist)

        # Group 2: Date, Track/Disc, Language & Cover Art (2-column pairs)
        grp_meta = QGroupBox("Date, Track / Disc, Language && Cover Art")
        gm_grid = QGridLayout(grp_meta)
        gm_grid.setContentsMargins(10, 8, 10, 8)
        gm_grid.setHorizontalSpacing(10)
        gm_grid.setVerticalSpacing(6)
        gm_grid.setColumnStretch(1, 1)
        gm_grid.setColumnStretch(3, 1)

        gm_grid.addWidget(QLabel("Release Date:"), 0, 0)
        self.date_source_combo = QComboBox()
        self.date_source_combo.addItem("Original Release Date", "original")
        self.date_source_combo.addItem("Remaster / Reissue Date", "remaster")
        self.date_source_combo.addItem("Keep Existing if Valid", "keep_existing")
        self.date_source_combo.setToolTip(
            "Original (e.g. 1973-03-01) keeps decade filters accurate; Remaster uses edition date (e.g. 2011-09-26)."
        )
        gm_grid.addWidget(self.date_source_combo, 0, 1)

        gm_grid.addWidget(QLabel("Date Format:"), 0, 2)
        self.date_format_combo = QComboBox()
        self.date_format_combo.addItem("Full Date (YYYY-MM-DD)", "full")
        self.date_format_combo.addItem("Year Only (YYYY)", "year_only")
        gm_grid.addWidget(self.date_format_combo, 0, 3)

        gm_grid.addWidget(QLabel("Track / Disc #:"), 1, 0)
        self.track_disc_fmt_combo = QComboBox()
        self.track_disc_fmt_combo.addItem("Number/Total (3/10, 1/2)", "with_total")
        self.track_disc_fmt_combo.addItem("Number Only (3, 1)", "number_only")
        self.track_disc_fmt_combo.addItem("Keep Existing", "keep_existing")
        self.track_disc_fmt_combo.setToolTip(
            "Preserves existing totals if a provider omits them (never downgrades 3/10 to 3)."
        )
        gm_grid.addWidget(self.track_disc_fmt_combo, 1, 1)

        gm_grid.addWidget(QLabel("Single-Disc:"), 1, 2)
        self.single_disc_combo = QComboBox()
        self.single_disc_combo.addItem("Multi-disc only (blank)", "multi_only")
        self.single_disc_combo.addItem("Always set (1/1 or 1)", "always")
        gm_grid.addWidget(self.single_disc_combo, 1, 3)

        gm_grid.addWidget(QLabel("Bengali Label:"), 2, 0)
        self.bengali_combo = QComboBox()
        self.bengali_combo.addItem("Bangla", "Bangla")
        self.bengali_combo.addItem("Bengali", "Bengali")
        gm_grid.addWidget(self.bengali_combo, 2, 1)

        gm_grid.addWidget(QLabel("Cover Art:"), 2, 2)
        self.cover_policy_combo = QComboBox()
        self.cover_policy_combo.addItem("Auto-check if missing", "missing_only")
        self.cover_policy_combo.addItem("Never auto-check", "never")
        self.cover_policy_combo.addItem("Always check", "always")
        gm_grid.addWidget(self.cover_policy_combo, 2, 3)
        rules_lay.addWidget(grp_meta)

        # Group 3: Compact Cleanup & Formatting Checkboxes (side by side)
        chk_box = QGroupBox("Formatting && Cleanup Options")
        chk_row = QHBoxLayout(chk_box)
        chk_row.setContentsMargins(10, 6, 10, 6)
        chk_row.setSpacing(16)

        self.clean_title_chk = QCheckBox("Clean Title Noise")
        self.clean_title_chk.setToolTip(
            "Strip noisy title suffixes like [320kbps], (Official Audio), website tags, and leading track numbers\n"
            "(e.g. '01 - Phir Se Ud Chala (Official Audio) [320kbps]' → 'Phir Se Ud Chala')."
        )
        chk_row.addWidget(self.clean_title_chk)

        self.ost_subgenre_chk = QCheckBox("Soundtrack Sub-Genre")
        self.ost_subgenre_chk.setToolTip(
            "Add a concise regional or category second genre for soundtracks\n"
            "(e.g. 'Soundtrack; Bollywood', 'Soundtrack; Bangla', 'Soundtrack; Anime', 'Soundtrack; Game')."
        )
        chk_row.addWidget(self.ost_subgenre_chk)

        self.clean_album_suffix_chk = QCheckBox("Clean Album Suffixes")
        self.clean_album_suffix_chk.setToolTip(
            "Remove verbose streaming suffixes from album titles\n"
            "(e.g. 'Rockstar (Original Motion Picture Soundtrack)' → 'Rockstar')."
        )
        chk_row.addWidget(self.clean_album_suffix_chk)
        chk_row.addStretch(1)
        rules_lay.addWidget(chk_box)

        # Live Example Preview
        preview_box = QGroupBox("Live Rule Preview (updates instantly)")
        pv_lay = QVBoxLayout(preview_box)
        pv_lay.setContentsMargins(8, 6, 8, 6)
        self.preview_label = QLabel()
        self.preview_label.setWordWrap(True)
        self.preview_label.setTextFormat(Qt.TextFormat.RichText)
        pv_lay.addWidget(self.preview_label)
        rules_lay.addWidget(preview_box)
        rules_lay.addStretch(1)

        self.tabs.addTab(tab_rules, "Tagging Rules")

        # ---- Tab 2: Gemini & Custom Rules ----
        tab_gem = QWidget()
        gem_lay = QVBoxLayout(tab_gem)
        gem_lay.setContentsMargins(10, 10, 10, 10)
        gem_lay.setSpacing(8)

        info_lbl = QLabel(
            "Configure your optional <b>Gemini API key</b> for Google Search Grounding "
            "(ideal for Bangla/Hindi OSTs, composers, languages, messy filenames, and album batching). "
            "Stored locally in Riffle settings and sent only to <code>generativelanguage.googleapis.com</code>."
        )
        info_lbl.setWordWrap(True)
        gem_lay.addWidget(info_lbl)

        ggrid = QGridLayout()
        ggrid.setHorizontalSpacing(10)
        ggrid.setVerticalSpacing(6)

        ggrid.addWidget(QLabel("Gemini API Key:"), 0, 0)
        key_row = QHBoxLayout()
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("AIza... (leave empty to use Free DBs only)")
        key_row.addWidget(self.api_key_edit, 1)
        self.show_key_btn = QPushButton("Show")
        self.show_key_btn.setCheckable(True)
        self.show_key_btn.toggled.connect(
            lambda ch: (
                self.api_key_edit.setEchoMode(
                    QLineEdit.EchoMode.Normal if ch else QLineEdit.EchoMode.Password
                ),
                self.show_key_btn.setText("Hide" if ch else "Show"),
            )
        )
        key_row.addWidget(self.show_key_btn)
        self.test_conn_btn = QPushButton("Test Connection")
        self.test_conn_btn.clicked.connect(self._on_test_gemini)
        key_row.addWidget(self.test_conn_btn)
        ggrid.addLayout(key_row, 0, 1)

        ggrid.addWidget(QLabel("Gemini Model:"), 1, 0)
        mdl_row = QHBoxLayout()
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        for m in GEMINI_MODEL_SUGGESTIONS:
            self.model_combo.addItem(m)
        mdl_row.addWidget(self.model_combo, 1)
        self.fetch_models_btn = QPushButton("Fetch Live Models")
        self.fetch_models_btn.setToolTip(
            "Query the Gemini API for the latest models available to your API key."
        )
        self.fetch_models_btn.clicked.connect(self._on_fetch_gemini_models)
        mdl_row.addWidget(self.fetch_models_btn)
        ggrid.addLayout(mdl_row, 1, 1)

        self.use_search_chk = QCheckBox(
            "Enable Google Search Grounding (recommended for verified dates, composers && OSTs)"
        )
        ggrid.addWidget(self.use_search_chk, 2, 0, 1, 2)

        ggrid.addWidget(QLabel("Hybrid Enhance Threshold (%):"), 3, 0)
        self.hybrid_thresh_spin = QSpinBox()
        self.hybrid_thresh_spin.setRange(0, 100)
        self.hybrid_thresh_spin.setSuffix("%")
        self.hybrid_thresh_spin.setToolTip(
            "In Hybrid mode, automatically ask Gemini when Free DB confidence is below this score (or composer/language is missing)."
        )
        ggrid.addWidget(self.hybrid_thresh_spin, 3, 1)

        gem_lay.addLayout(ggrid)

        self.test_status_lbl = QLabel("")
        self.test_status_lbl.setWordWrap(True)
        self.test_status_lbl.setVisible(False)
        gem_lay.addWidget(self.test_status_lbl)

        self.api_key_edit.textChanged.connect(self._clear_test_status)
        self.model_combo.currentTextChanged.connect(self._clear_test_status)
        self.use_search_chk.toggled.connect(self._clear_test_status)

        gem_lay.addWidget(QLabel("<b>Custom Rule Instructions for Gemini (Optional):</b>"))
        self.custom_rules_edit = QPlainTextEdit()
        self.custom_rules_edit.setPlaceholderText(
            "Example:\n"
            "- For Bangla Natok OSTs, put the drama name in Album and use Genre: Soundtrack; Bangla\n"
            "- Never add '(Remastered)' to Track Title"
        )
        self.custom_rules_edit.setMinimumHeight(120)
        gem_lay.addWidget(self.custom_rules_edit, 1)

        self.tabs.addTab(tab_gem, "Gemini && Custom Rules")
        self.tabs.setCurrentIndex(initial_tab)

        # ---- Footer ----
        foot = QHBoxLayout()
        reset_btn = QPushButton("Reset to Universal Standard")
        reset_btn.clicked.connect(self._reset_defaults)
        foot.addWidget(reset_btn)
        foot.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        foot.addWidget(cancel_btn)
        save_btn = QPushButton("Save Rules")
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._on_save)
        foot.addWidget(save_btn)
        root.addLayout(foot)

        self._loading_widgets = False
        self._load_into_widgets(self._rules)
        self._refresh_preset_combo()

        # Connect live preview & preset-match sync
        for w in (
            self.clean_title_chk,
            self.ost_subgenre_chk,
            self.clean_album_suffix_chk,
        ):
            w.toggled.connect(self._on_rule_widget_changed)
        for c in (
            self.feat_style_combo,
            self.composer_in_artist_combo,
            self.ost_single_combo,
            self.ost_multi_combo,
            self.joint_aa_combo,
            self.date_source_combo,
            self.date_format_combo,
            self.bengali_combo,
            self.track_disc_fmt_combo,
            self.single_disc_combo,
            self.cover_policy_combo,
        ):
            c.currentIndexChanged.connect(self._on_rule_widget_changed)
        self.custom_rules_edit.textChanged.connect(self._on_rule_widget_changed)
        self._update_preview()

    def _on_rule_widget_changed(self, *_args):
        if self._loading_widgets:
            return
        self._update_preview()
        self._sync_preset_selection_to_current_rules()

    def _load_into_widgets(self, r: TagLookupRules):
        self._loading_widgets = True
        try:
            self.clean_title_chk.setChecked(r.clean_title_noise)
            _set_combo_by_data(self.feat_style_combo, r.feat_style)
            _set_combo_by_data(self.composer_in_artist_combo, r.composer_in_artist)
            _set_combo_by_data(self.ost_single_combo, r.ost_single_album_artist)
            _set_combo_by_data(self.ost_multi_combo, r.ost_multi_album_artist)
            _set_combo_by_data(self.joint_aa_combo, r.joint_album_artist)
            _set_combo_by_data(self.date_source_combo, r.date_source)
            _set_combo_by_data(self.date_format_combo, r.date_format)
            _set_combo_by_data(self.bengali_combo, r.bengali_name)
            self.ost_subgenre_chk.setChecked(r.soundtrack_subgenre)
            self.clean_album_suffix_chk.setChecked(r.clean_verbose_album_suffixes)
            _set_combo_by_data(self.track_disc_fmt_combo, r.track_disc_format)
            _set_combo_by_data(self.single_disc_combo, r.single_disc_mode)
            _set_combo_by_data(self.cover_policy_combo, r.cover_art_policy)

            self.api_key_edit.setText(r.gemini_api_key)
            self.model_combo.setCurrentText(r.gemini_model or DEFAULT_GEMINI_MODEL)
            self.use_search_chk.setChecked(r.gemini_use_search)
            self.hybrid_thresh_spin.setValue(int(r.hybrid_fallback_threshold))
            self.custom_rules_edit.setPlainText(r.custom_gemini_rules)
        finally:
            self._loading_widgets = False

    def rules(self) -> TagLookupRules:
        return TagLookupRules(
            clean_title_noise=self.clean_title_chk.isChecked(),
            feat_style=str(self.feat_style_combo.currentData() or "artist"),
            composer_in_artist=str(self.composer_in_artist_combo.currentData() or "never"),
            ost_single_album_artist=str(self.ost_single_combo.currentData() or "composer"),
            ost_multi_album_artist=str(self.ost_multi_combo.currentData() or "various_artists"),
            joint_album_artist=str(self.joint_aa_combo.currentData() or "natural"),
            date_source=str(self.date_source_combo.currentData() or "original"),
            date_format=str(self.date_format_combo.currentData() or "full"),
            bengali_name=str(self.bengali_combo.currentData() or "Bangla"),
            soundtrack_subgenre=self.ost_subgenre_chk.isChecked(),
            clean_verbose_album_suffixes=self.clean_album_suffix_chk.isChecked(),
            track_disc_format=str(self.track_disc_fmt_combo.currentData() or "with_total"),
            single_disc_mode=str(self.single_disc_combo.currentData() or "multi_only"),
            cover_art_policy=str(self.cover_policy_combo.currentData() or "missing_only"),
            custom_gemini_rules=self.custom_rules_edit.toPlainText().strip(),
            gemini_api_key=self.api_key_edit.text().strip(),
            gemini_model=self.model_combo.currentText().strip() or DEFAULT_GEMINI_MODEL,
            gemini_use_search=self.use_search_chk.isChecked(),
            hybrid_fallback_threshold=int(self.hybrid_thresh_spin.value()),
        )

    def _detect_matching_preset_key(self, cur_rules: TagLookupRules) -> str:
        """Returns matching preset key ('custom:<name>' or 'builtin:<key>'), or 'unsaved'."""
        cur_dict = cur_rules.to_preset_dict()
        # Check custom presets first so user-named presets take precedence
        for name in sorted(self._custom_presets.keys(), key=str.lower):
            p_rules = TagLookupRules.from_preset_dict(self._custom_presets[name], base=cur_rules)
            if p_rules.to_preset_dict() == cur_dict:
                return f"custom:{name}"
        for bkey in ("universal", "soundtrack", "minimal"):
            if TagLookupRules.preset(bkey, base=cur_rules).to_preset_dict() == cur_dict:
                return f"builtin:{bkey}"
        return "unsaved"

    def _refresh_preset_combo(self, select_key: Optional[str] = None):
        self._custom_presets = load_custom_rule_presets(self._settings)
        target_key = select_key or self._detect_matching_preset_key(self.rules())
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        self.preset_combo.addItem("Universal Standard (Default)", "builtin:universal")
        self.preset_combo.addItem("Soundtrack / Film Library", "builtin:soundtrack")
        self.preset_combo.addItem("Minimal (Year Only, No Cover Art)", "builtin:minimal")
        for name in sorted(self._custom_presets.keys(), key=str.lower):
            self.preset_combo.addItem(f"★ {name}", f"custom:{name}")
        if target_key == "unsaved":
            self.preset_combo.addItem("Custom (Unsaved)", "unsaved")
        _set_combo_by_data(self.preset_combo, target_key)
        self.preset_combo.blockSignals(False)
        self._sync_preset_buttons()

    def _sync_preset_selection_to_current_rules(self):
        target_key = self._detect_matching_preset_key(self.rules())
        self.preset_combo.blockSignals(True)
        # Ensure "Custom (Unsaved)" entry exists only when needed
        unsaved_idx = -1
        for i in range(self.preset_combo.count()):
            if self.preset_combo.itemData(i) == "unsaved":
                unsaved_idx = i
                break
        if target_key == "unsaved":
            if unsaved_idx < 0:
                self.preset_combo.addItem("Custom (Unsaved)", "unsaved")
        elif unsaved_idx >= 0:
            self.preset_combo.removeItem(unsaved_idx)
        _set_combo_by_data(self.preset_combo, target_key)
        self.preset_combo.blockSignals(False)
        self._sync_preset_buttons()

    def _sync_preset_buttons(self):
        key = str(self.preset_combo.currentData() or "")
        self.del_preset_btn.setEnabled(key.startswith("custom:"))

    def _on_preset_activated(self, _index: int):
        self._apply_selected_preset()

    def _apply_selected_preset(self):
        key = str(self.preset_combo.currentData() or "builtin:universal")
        if key == "unsaved":
            self._sync_preset_buttons()
            return
        if key.startswith("custom:"):
            name = key[len("custom:") :]
            if name in self._custom_presets:
                new_r = TagLookupRules.from_preset_dict(self._custom_presets[name], base=self.rules())
                self._load_into_widgets(new_r)
        elif key.startswith("builtin:"):
            bkey = key[len("builtin:") :]
            new_r = TagLookupRules.preset(bkey, base=self.rules())
            self._load_into_widgets(new_r)
        self._update_preview()
        self._sync_preset_selection_to_current_rules()

    def _on_save_custom_preset(self):
        cur_key = str(self.preset_combo.currentData() or "")
        default_name = cur_key[len("custom:") :] if cur_key.startswith("custom:") else ""
        name, ok = QInputDialog.getText(
            self,
            "Save Rule Preset",
            "Preset name (saves all Tagging Rules & Custom Gemini Rules):",
            text=default_name,
        )
        clean_name = (name or "").strip()
        if not ok or not clean_name:
            return
        if clean_name in self._custom_presets and clean_name != default_name:
            ans = QMessageBox.question(
                self,
                "Overwrite Preset",
                f'A preset named "{clean_name}" already exists. Overwrite it?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        save_custom_rule_preset(self._settings, clean_name, self.rules())
        self._refresh_preset_combo(select_key=f"custom:{clean_name}")

    def _on_delete_custom_preset(self):
        cur_key = str(self.preset_combo.currentData() or "")
        if not cur_key.startswith("custom:"):
            return
        name = cur_key[len("custom:") :]
        ans = QMessageBox.question(
            self,
            "Delete Preset",
            f'Delete custom rule preset "{name}"?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        delete_custom_rule_preset(self._settings, name)
        self._refresh_preset_combo()

    def _reset_defaults(self):
        new_r = TagLookupRules.preset("universal", base=self.rules())
        self._load_into_widgets(new_r)
        self._update_preview()
        self._sync_preset_selection_to_current_rules()

    def _update_preview(self):
        r = self.rules()
        ost_sample = LookupCandidate(
            source="Sample",
            title="Phir Se Ud Chala (Official Audio)",
            artists=["Mohit Chauhan"],
            album_artist="Various Artists",
            album="Rockstar (Original Motion Picture Soundtrack)",
            composers=["A. R. Rahman"],
            genres=["Original Motion Picture Soundtrack"],
            languages=["Hindi"],
            original_date="2011-09-30",
            release_date="2011-09-30",
            is_soundtrack=True,
            soundtrack_kind="film",
        )
        collab_sample = LookupCandidate(
            source="Sample",
            title="Get Lucky (feat. Pharrell Williams)",
            artists=["Daft Punk"],
            album_artist="Daft Punk",
            album="Random Access Memories",
            composers=["Thomas Bangalter", "Guy-Manuel de Homem-Christo"],
            genres=["Electronic", "Funk"],
            languages=["English"],
            original_date="2013-04-19",
            release_date="2023-05-12",
            is_remaster=True,
        )
        o = normalize_candidate_for_riffle(ost_sample, r)
        c = normalize_candidate_for_riffle(collab_sample, r)
        self.preview_label.setText(
            f"<b>OST Example:</b> Title=<i>{o['title']}</i> · Artist=<i>{o['artist']}</i> · "
            f"Album Artist=<i>{o['album_artist']}</i> · Album=<i>{o['album']}</i> · "
            f"Genre=<i>{o['genre']}</i> · Date=<i>{o['date']}</i><br>"
            f"<b>Collab / Remaster:</b> Title=<i>{c['title']}</i> · Artist=<i>{c['artist']}</i> · "
            f"Album Artist=<i>{c['album_artist']}</i> · Date=<i>{c['date']}</i>"
        )

    def _clear_test_status(self, *_args):
        self.test_status_lbl.clear()
        self.test_status_lbl.setVisible(False)

    def _set_test_status(self, text: str, color: Optional[str] = None):
        safe = html.escape(text)
        if color:
            self.test_status_lbl.setText(f"<span style='color:{color};'>{safe}</span>")
        else:
            self.test_status_lbl.setText(safe)
        self.test_status_lbl.setVisible(bool(text))

    def _on_fetch_gemini_models(self):
        key = self.api_key_edit.text().strip()
        if not key:
            self._set_test_status("Enter an API key first to fetch live models.", "#c0392b")
            return
        self.fetch_models_btn.setEnabled(False)
        self._set_test_status("Fetching available Gemini models...")
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        try:
            models = list_gemini_models(key)
            if not models:
                self._set_test_status("No generateContent Gemini models returned.", "#c0392b")
            else:
                cur = self.model_combo.currentText().strip()
                self.model_combo.blockSignals(True)
                self.model_combo.clear()
                for m in models:
                    self.model_combo.addItem(m)
                if cur in models:
                    self.model_combo.setCurrentText(cur)
                else:
                    self.model_combo.setCurrentIndex(0)
                self.model_combo.blockSignals(False)
                self._set_test_status(f"Loaded {len(models)} live Gemini model(s).", "#1e8449")
        except Exception as exc:
            self._set_test_status(str(exc), "#c0392b")
        finally:
            self.fetch_models_btn.setEnabled(True)

    def _on_test_gemini(self):
        key = self.api_key_edit.text().strip()
        model = self.model_combo.currentText().strip() or DEFAULT_GEMINI_MODEL
        use_search = self.use_search_chk.isChecked()
        if not key:
            self._set_test_status("Enter an API key first.", "#c0392b")
            return
        self.test_conn_btn.setEnabled(False)
        self._set_test_status(f"Testing {model}...")
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        ok, msg = test_gemini_connection(key, model, use_search=use_search)
        self.test_conn_btn.setEnabled(True)
        self._set_test_status(msg, "#1e8449" if ok else "#c0392b")

    def _on_save(self):
        self._rules = self.rules()
        if self._settings is not None:
            self._rules.to_settings(self._settings)
        self.accept()


# ---------------------------------------------------------------------------
# Main Tag Lookup & Before -> After Preview Dialog
# ---------------------------------------------------------------------------


class TagLookupDialog(QDialog):
    """Interactive Online Auto-Tagger with Before -> After diff, rules, and Cover Art preview."""

    def __init__(
        self,
        tracks: Sequence[Track],
        settings: Optional[QSettings] = None,
        focus_field: Optional[str] = None,
        auto_start: bool = True,
        play_track_cb: Optional[Callable[[Track], None]] = None,
        player_bar=None,
        apply_single_cb: Optional[
            Callable[
                [Track, dict[str, str], Optional[ArtworkPayload]],
                tuple[Optional[Track], Optional[str]],
            ]
        ] = None,
        apply_batch_cb: Optional[
            Callable[
                [list[Track], dict[str, dict[str, str]], dict[str, ArtworkPayload]],
                tuple[dict[str, Track], list[str]],
            ]
        ] = None,
        parent=None,
    ):
        super().__init__(parent)
        self._tracks: list[Track] = list(tracks)
        self._settings = settings
        self._rules = TagLookupRules.from_settings(settings)
        self._focus_field: Optional[str] = focus_field  # e.g. "date", "composer", "cover_art", or None
        self._play_track_cb = play_track_cb
        self._player_bar = player_bar
        self._apply_single_cb = apply_single_cb
        self._apply_batch_cb = apply_batch_cb
        self._applied_rows: set[int] = set()
        self._lookup_active: bool = False
        self._worker: Optional[TagLookupWorker] = None

        # Per-track lookup state
        self._results: list[TrackLookupResult] = [
            TrackLookupResult(track=t, query="") for t in self._tracks
        ]
        self._track_enabled: list[bool] = [True for _ in self._tracks]
        self._track_check_boxes: list[QCheckBox] = []
        # Per-track proposed tag values & checked flags (track_idx -> {field: val/bool})
        self._proposed_values: dict[int, dict[str, str]] = {}
        self._field_checked: dict[int, dict[str, bool]] = {}
        self._user_edited_fields: dict[int, set[str]] = {}
        # Per-track cover art state
        self._cover_checked: dict[int, bool] = {}
        self._cover_payloads: dict[int, Optional[ArtworkPayload]] = {}
        self._current_cover_cache: dict[str, Optional[ArtworkPayload]] = {}
        self._active_row: int = 0
        self._rebuilding_diff: bool = False

        title_suffix = (
            f" — {TAG_LOOKUP_FIELD_LABELS.get(focus_field, 'Cover Art')}"
            if focus_field
            else ""
        )
        self.setWindowTitle(
            f"Online Auto-Tagger ({len(self._tracks)} song{'s' if len(self._tracks) != 1 else ''}){title_suffix}"
        )
        self.resize(980, 680)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # ---- Row 1: Mode, Source, Rules, Run ----
        top1 = QHBoxLayout()
        top1.setSpacing(6)

        top1.addWidget(QLabel("Mode:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Track-by-Track", "track")
        self.mode_combo.addItem("Match as Album", "album")
        self._saved_mode_idx: Optional[int] = None
        if len(self._tracks) <= 1:
            self.mode_combo.setCurrentIndex(0)
            self.mode_combo.setEnabled(False)
        else:
            same_dir = len({Path(t.abs_path).parent for t in self._tracks}) == 1
            same_alb = len({(t.album or "").strip().lower() for t in self._tracks if (t.album or "").strip()}) == 1
            self.mode_combo.setCurrentIndex(1 if (same_dir or same_alb) else 0)
        top1.addWidget(self.mode_combo)

        top1.addWidget(QLabel("Source:"))
        self.source_combo = QComboBox()
        for key, label in SOURCE_MODES:
            self.source_combo.addItem(label, key)
        saved_src = (
            str(settings.value("tag_lookup_source", "", type=str) or "")
            if settings is not None
            else ""
        )
        if not saved_src:
            saved_src = "hybrid" if self._rules.gemini_api_key.strip() else "free_all"
        _set_combo_by_data(self.source_combo, saved_src)
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        top1.addWidget(self.source_combo, 1)

        self.rules_btn = QPushButton("Tagging Rules...")
        self.rules_btn.setIcon(ui_icon("configure", QStyle.StandardPixmap.SP_FileDialogDetailedView))
        self.rules_btn.clicked.connect(self._open_rules_dialog)
        top1.addWidget(self.rules_btn)

        self.auto_start_chk = QCheckBox("Auto-start")
        self.auto_start_chk.setToolTip(
            "Automatically start searching as soon as this window opens (uncheck to review Mode, Source & Rules first)."
        )
        saved_auto = (
            bool(settings.value("tag_lookup_auto_start", False, type=bool))
            if settings is not None
            else False
        )
        self.auto_start_chk.setChecked(saved_auto)
        self.auto_start_chk.toggled.connect(
            lambda ch: settings.setValue("tag_lookup_auto_start", ch) if settings is not None else None
        )
        top1.addWidget(self.auto_start_chk)

        self.run_btn = QPushButton("Start Lookup")
        self.run_btn.setIcon(ui_icon("edit-find", QStyle.StandardPixmap.SP_BrowserReload))
        self.run_btn.setAutoDefault(False)
        self.run_btn.setDefault(False)
        self.run_btn.clicked.connect(lambda: self._start_lookup(force_deep=False))
        top1.addWidget(self.run_btn)
        root.addLayout(top1)

        # ---- Row 2: Only Fill Empty & Custom Query ----
        top2 = QHBoxLayout()
        top2.setSpacing(6)

        self.only_empty_chk = QCheckBox("Only fill empty")
        saved_empty = (
            bool(settings.value("tag_lookup_only_empty", False, type=bool))
            if settings is not None
            else False
        )
        # In single-field focus mode, default Only Fill Empty to OFF so updating an existing field is immediate
        self.only_empty_chk.setChecked(False if focus_field else saved_empty)
        self.only_empty_chk.toggled.connect(self._on_only_empty_toggled)
        top2.addWidget(self.only_empty_chk)

        self.query_edit = QLineEdit()
        self.query_edit.setPlaceholderText("Custom search query for active song (e.g. Artist - Title)...")
        self.query_edit.returnPressed.connect(self._re_search_active_track)
        top2.addWidget(self.query_edit, 1)

        self.re_search_btn = QPushButton("Search")
        self.re_search_btn.clicked.connect(self._re_search_active_track)
        top2.addWidget(self.re_search_btn)

        self.deep_btn = QPushButton("Deep Search")
        self.deep_btn.setToolTip(
            "Re-search active song using deep filename/folder parsing and Gemini (if API key is configured)."
        )
        self.deep_btn.clicked.connect(self._deep_search_active_track)
        top2.addWidget(self.deep_btn)
        root.addLayout(top2)

        self._sync_mode_combo_for_source()

        # ---- Main Vertical Splitter ----
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter, 1)

        # Top pane: either Multi-Track Table OR Single-Track Candidate List
        top_pane = QWidget()
        tp_lay = QVBoxLayout(top_pane)
        tp_lay.setContentsMargins(0, 0, 0, 0)
        tp_lay.setSpacing(4)

        if len(self._tracks) > 1:
            self.tracks_table = QTableWidget(len(self._tracks), 5)
            self.tracks_table.setHorizontalHeaderLabels(
                ["", "File / Current Track", "Matched Result", "Status", "Candidate"]
            )
            self.tracks_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.tracks_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.tracks_table.verticalHeader().setVisible(False)
            self.tracks_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.tracks_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            self.tracks_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            self.tracks_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.tracks_table.customContextMenuRequested.connect(self._show_tracks_context_menu)
            hdr = self.tracks_table.horizontalHeader()
            hdr.setStretchLastSection(False)
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
            self.tracks_table.setColumnWidth(0, 32)
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
            self.tracks_table.setColumnWidth(1, 240)
            hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
            self.tracks_table.setColumnWidth(2, 280)
            hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
            self.tracks_table.setColumnWidth(3, 95)
            hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
            self.tracks_table.setColumnWidth(4, 210)
            self.tracks_table.currentCellChanged.connect(self._on_track_row_changed)
            tp_lay.addWidget(self.tracks_table, 1)
            self.candidates_table = None
        else:
            self.tracks_table = None
            self.candidates_table = QTableWidget(0, 5)
            self.candidates_table.setHorizontalHeaderLabels(
                ["Source", "Title", "Artist", "Album / Dates", "Score"]
            )
            self.candidates_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.candidates_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.candidates_table.verticalHeader().setVisible(False)
            self.candidates_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.candidates_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            self.candidates_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            hdr = self.candidates_table.horizontalHeader()
            hdr.setStretchLastSection(False)
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
            self.candidates_table.setColumnWidth(0, 170)
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
            self.candidates_table.setColumnWidth(1, 220)
            hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
            self.candidates_table.setColumnWidth(2, 200)
            hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
            self.candidates_table.setColumnWidth(3, 250)
            hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
            self.candidates_table.setColumnWidth(4, 65)
            self.candidates_table.currentCellChanged.connect(self._on_single_candidate_selected)
            tp_lay.addWidget(self.candidates_table, 1)

        splitter.addWidget(top_pane)

        # Bottom pane: Diff Table (left) + Compact Cover Art Card (right)
        bot_pane = QWidget()
        bp_lay = QVBoxLayout(bot_pane)
        bp_lay.setContentsMargins(0, 2, 0, 0)
        bp_lay.setSpacing(4)

        diff_bar = QHBoxLayout()
        diff_bar.setSpacing(6)
        self.diff_header_lbl = QLabel("<b>Before → After Tag Preview</b>")
        self.diff_header_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        diff_bar.addWidget(self.diff_header_lbl, 1)

        diff_bar.addWidget(QLabel("Field:"))
        self.focus_field_combo = QComboBox()
        self.focus_field_combo.setToolTip(
            "Focus on a single tag field (or All Fields) across all loaded songs without re-running lookup."
        )
        self.focus_field_combo.addItem("All Fields", "")
        for fk, flabel in TAG_LOOKUP_FIELDS:
            self.focus_field_combo.addItem(flabel, fk)
        self.focus_field_combo.addItem("Cover Art", "cover_art")
        _set_combo_by_data(self.focus_field_combo, self._focus_field or "")
        self.focus_field_combo.currentIndexChanged.connect(self._on_focus_field_changed)
        diff_bar.addWidget(self.focus_field_combo)

        chk_changed_btn = QPushButton("Check Changed")
        chk_changed_btn.clicked.connect(lambda: self._bulk_check_active("changed"))
        diff_bar.addWidget(chk_changed_btn)

        chk_empty_btn = QPushButton("Empty Only")
        chk_empty_btn.clicked.connect(lambda: self._bulk_check_active("empty"))
        diff_bar.addWidget(chk_empty_btn)

        unchk_btn = QPushButton("Uncheck All")
        unchk_btn.clicked.connect(lambda: self._bulk_check_active("none"))
        diff_bar.addWidget(unchk_btn)
        bp_lay.addLayout(diff_bar)

        bot_content = QHBoxLayout()
        bot_content.setContentsMargins(0, 0, 0, 0)
        bot_content.setSpacing(8)

        # Left: Diff Table + slim notes/error line
        left_diff = QVBoxLayout()
        left_diff.setContentsMargins(0, 0, 0, 0)
        left_diff.setSpacing(4)

        self.diff_table = QTableWidget(len(TAG_LOOKUP_FIELDS), 4)
        self.diff_table.setHorizontalHeaderLabels(
            ["Apply", "Tag Field", "Current Value", "Proposed (Editable)"]
        )
        self.diff_table.verticalHeader().setVisible(False)
        self.diff_table.verticalHeader().setDefaultSectionSize(24)
        self.diff_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.diff_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.diff_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.diff_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.diff_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.diff_table.customContextMenuRequested.connect(self._show_diff_context_menu)
        dhdr = self.diff_table.horizontalHeader()
        dhdr.setStretchLastSection(False)
        dhdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.diff_table.setColumnWidth(0, 44)
        dhdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.diff_table.setColumnWidth(1, 105)
        dhdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self.diff_table.setColumnWidth(2, 255)
        dhdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        self.diff_table.setColumnWidth(3, 255)
        self._diff_check_boxes: dict[str, QCheckBox] = {}
        for r_idx, (field_key, _label) in enumerate(TAG_LOOKUP_FIELDS):
            chk_w, chk = _centered_checkbox_widget(
                False,
                lambda ch, fk=field_key: self._on_field_check_toggled(fk, ch),
            )
            self.diff_table.setCellWidget(r_idx, 0, chk_w)
            self._diff_check_boxes[field_key] = chk
        self.diff_table.itemChanged.connect(self._on_diff_item_edited)
        left_diff.addWidget(self.diff_table, 1)

        self.notes_lbl = QLabel("")
        self.notes_lbl.setWordWrap(True)
        self.notes_lbl.setVisible(False)
        left_diff.addWidget(self.notes_lbl)
        bot_content.addLayout(left_diff, 1)

        # Right: Compact Cover Art Card (side-by-side with diff table so lists stay tall)
        art_frame = QFrame()
        art_frame.setFrameShape(QFrame.Shape.StyledPanel)
        art_frame.setFixedWidth(188)
        art_lay = QVBoxLayout(art_frame)
        art_lay.setContentsMargins(8, 8, 8, 8)
        art_lay.setSpacing(6)

        art_title = QLabel("<b>Cover Art</b>")
        art_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        art_lay.addWidget(art_title)

        thumbs_row = QHBoxLayout()
        thumbs_row.setSpacing(4)
        thumbs_row.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.cur_art_thumb = _ClickableThumbLabel("No\nCover")
        self.cur_art_thumb.setFixedSize(68, 68)
        self.cur_art_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cur_art_thumb.setFrameShape(QFrame.Shape.Box)
        self.cur_art_thumb.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.cur_art_thumb.clicked.connect(self._zoom_current_cover)
        thumbs_row.addWidget(self.cur_art_thumb)

        arrow_lbl = QLabel("→")
        arrow_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumbs_row.addWidget(arrow_lbl)

        self.new_art_thumb = _ClickableThumbLabel("No\nCover")
        self.new_art_thumb.setFixedSize(68, 68)
        self.new_art_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.new_art_thumb.setFrameShape(QFrame.Shape.Box)
        self.new_art_thumb.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.new_art_thumb.clicked.connect(self._zoom_online_cover)
        thumbs_row.addWidget(self.new_art_thumb)
        art_lay.addLayout(thumbs_row)

        self.cur_art_info = QLabel("Current: None")
        self.cur_art_info.setWordWrap(True)
        self.cur_art_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        art_lay.addWidget(self.cur_art_info)

        self.new_art_info = QLabel("Online: None")
        self.new_art_info.setWordWrap(True)
        self.new_art_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        art_lay.addWidget(self.new_art_info)

        self.fetch_art_btn = QPushButton("Fetch Preview")
        self.fetch_art_btn.clicked.connect(self._fetch_active_cover_preview)
        art_lay.addWidget(self.fetch_art_btn)

        self.embed_cover_chk = QCheckBox("Embed Cover Art")
        self.embed_cover_chk.toggled.connect(self._on_embed_cover_toggled)
        art_lay.addWidget(self.embed_cover_chk)
        art_lay.addStretch(1)

        bot_content.addWidget(art_frame)
        bp_lay.addLayout(bot_content, 1)

        splitter.addWidget(bot_pane)
        splitter.setSizes([260, 320] if len(self._tracks) > 1 else [210, 350])

        # ---- Footer ----
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.summary_lbl = ElidedLabel("Ready — adjust Mode, Source, or Tagging Rules, then click Start Lookup.")
        foot.addWidget(self.summary_lbl, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(180)
        self.progress_bar.setVisible(False)
        foot.addWidget(self.progress_bar)

        self.cancel_lookup_btn = QPushButton("Cancel Lookup")
        self.cancel_lookup_btn.setVisible(False)
        self.cancel_lookup_btn.clicked.connect(self._cancel_lookup)
        foot.addWidget(self.cancel_lookup_btn)

        self.apply_current_btn = QPushButton("Apply Current")
        self.apply_current_btn.setToolTip(
            "Apply only the currently selected song's checked changes immediately without closing this window."
        )
        self.apply_current_btn.setAutoDefault(False)
        self.apply_current_btn.setDefault(False)
        self.apply_current_btn.setEnabled(False)
        self.apply_current_btn.setVisible(len(self._tracks) > 1)
        self.apply_current_btn.clicked.connect(self._on_apply_current)
        foot.addWidget(self.apply_current_btn)

        self.apply_btn = QPushButton("Apply Checked")
        self.apply_btn.setAutoDefault(False)
        self.apply_btn.setDefault(False)
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self._on_apply)
        foot.addWidget(self.apply_btn)

        close_btn = QPushButton("Close")
        close_btn.setAutoDefault(False)
        close_btn.clicked.connect(self.reject)
        foot.addWidget(close_btn)
        root.addLayout(foot)

        self._populate_initial_tracks_table()
        self._render_diff_for_active()
        self._bind_dialog_shortcuts()

        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(False)
            btn.setDefault(False)
        if self.tracks_table is not None:
            self.tracks_table.setFocus()
        elif self.candidates_table is not None:
            self.candidates_table.setFocus()

        if auto_start and self.auto_start_chk.isChecked() and self._tracks:
            self._start_lookup(force_deep=False)

    def _bind_dialog_shortcuts(self):
        """Binds diff-table copy/paste/edit and media transport shortcuts without clobbering text inputs."""
        ctx = Qt.ShortcutContext.WidgetShortcut

        QShortcut(QKeySequence("Ctrl+C"), self.diff_table, context=ctx).activated.connect(
            self._copy_active_diff_cell
        )
        QShortcut(QKeySequence("Ctrl+V"), self.diff_table, context=ctx).activated.connect(
            self._paste_into_active_diff_proposed
        )
        QShortcut(QKeySequence(Qt.Key.Key_F2), self.diff_table, context=ctx).activated.connect(
            self._edit_active_diff_proposed
        )

        # Media transport shortcuts scoped to tables so typing in search/cell editors is never hijacked
        for tbl in (self.tracks_table, self.candidates_table, self.diff_table):
            if tbl is None:
                continue
            QShortcut(QKeySequence(Qt.Key.Key_Space), tbl, context=ctx).activated.connect(
                self._toggle_or_preview_active_track
            )
            QShortcut(QKeySequence("Shift+Space"), tbl, context=ctx).activated.connect(
                self._stop_preview
            )
            QShortcut(QKeySequence("Ctrl+Left"), tbl, context=ctx).activated.connect(
                lambda: self._seek_preview(-2000)
            )
            QShortcut(QKeySequence("Ctrl+Right"), tbl, context=ctx).activated.connect(
                lambda: self._seek_preview(2000)
            )
            QShortcut(QKeySequence("Ctrl+Shift+Left"), tbl, context=ctx).activated.connect(
                lambda: self._seek_preview(-5000)
            )
            QShortcut(QKeySequence("Ctrl+Shift+Right"), tbl, context=ctx).activated.connect(
                lambda: self._seek_preview(5000)
            )
            QShortcut(QKeySequence("Ctrl+Up"), tbl, context=ctx).activated.connect(
                lambda: self._adjust_preview_volume(5)
            )
            QShortcut(QKeySequence("Ctrl+Down"), tbl, context=ctx).activated.connect(
                lambda: self._adjust_preview_volume(-5)
            )
            QShortcut(QKeySequence("Alt+Left"), tbl, context=ctx).activated.connect(
                lambda: self._step_active_track(-1)
            )
            QShortcut(QKeySequence("Alt+Right"), tbl, context=ctx).activated.connect(
                lambda: self._step_active_track(1)
            )

    def _copy_active_diff_cell(self):
        r_idx = self.diff_table.currentRow()
        c_idx = self.diff_table.currentColumn()
        if r_idx < 0:
            return
        if c_idx in (2, 3):
            it = self.diff_table.item(r_idx, c_idx)
            txt = it.text() if it is not None else ""
        else:
            prop_it = self.diff_table.item(r_idx, 3)
            cur_it = self.diff_table.item(r_idx, 2)
            txt = (prop_it.text() if prop_it and prop_it.text() else (cur_it.text() if cur_it else ""))
        if txt:
            QApplication.clipboard().setText(txt)

    def _paste_into_active_diff_proposed(self):
        r_idx = self.diff_table.currentRow()
        if r_idx < 0:
            return
        clip = (QApplication.clipboard().text() or "").strip()
        if not clip:
            return
        prop_it = self.diff_table.item(r_idx, 3)
        if prop_it is not None:
            prop_it.setText(clip)

    def _edit_active_diff_proposed(self):
        r_idx = self.diff_table.currentRow()
        if r_idx < 0:
            return
        prop_it = self.diff_table.item(r_idx, 3)
        if prop_it is not None:
            self.diff_table.setCurrentCell(r_idx, 3)
            self.diff_table.editItem(prop_it)

    def _copy_current_to_proposed(self, r_idx: int):
        if r_idx < 0:
            return
        cur_it = self.diff_table.item(r_idx, 2)
        prop_it = self.diff_table.item(r_idx, 3)
        if cur_it is not None and prop_it is not None:
            prop_it.setText(cur_it.text())

    def _bulk_set_tracks_checked(self, mode: str):
        """Bulk-updates upper track-list checkboxes: 'all', 'none', 'pending', 'unapplied', 'unscanned', or 'invert'."""
        for row in range(len(self._tracks)):
            res = self._results[row]
            is_scanned = bool(res.query or res.candidates or res.error)
            if mode == "all":
                val = True
            elif mode == "none":
                val = False
            elif mode == "pending":
                row_diff, row_cover = self._compute_row_pending_changes(row)
                val = bool(row_diff or row_cover)
            elif mode == "unapplied":
                val = row not in self._applied_rows and is_scanned
            elif mode == "unscanned":
                val = row not in self._applied_rows and not is_scanned
            elif mode == "invert":
                val = not self._track_enabled[row]
            else:
                continue
            self._set_track_enabled_ui(row, val)
        self._update_summary()

    def _show_tracks_context_menu(self, pos):
        if self.tracks_table is None or not self._tracks:
            return
        menu = QMenu(self)
        menu.addAction("Check All", lambda: self._bulk_set_tracks_checked("all"))
        menu.addAction("Uncheck All", lambda: self._bulk_set_tracks_checked("none"))
        menu.addSeparator()
        menu.addAction("Check Pending", lambda: self._bulk_set_tracks_checked("pending"))
        menu.addAction("Check Unapplied", lambda: self._bulk_set_tracks_checked("unapplied"))
        menu.addAction("Check Unscanned", lambda: self._bulk_set_tracks_checked("unscanned"))
        menu.addSeparator()
        menu.addAction("Invert Checks", lambda: self._bulk_set_tracks_checked("invert"))
        menu.exec(self.tracks_table.viewport().mapToGlobal(pos))

    def _show_diff_context_menu(self, pos):
        idx = self.diff_table.indexAt(pos)
        if not idx.isValid():
            return
        r_idx = idx.row()
        self.diff_table.setCurrentCell(r_idx, idx.column())
        cur_it = self.diff_table.item(r_idx, 2)
        prop_it = self.diff_table.item(r_idx, 3)
        cur_txt = cur_it.text() if cur_it is not None else ""
        prop_txt = prop_it.text() if prop_it is not None else ""

        menu = QMenu(self)
        copy_cur_act = menu.addAction("Copy Current Value")
        copy_cur_act.setEnabled(bool(cur_txt))
        copy_cur_act.triggered.connect(lambda: QApplication.clipboard().setText(cur_txt))

        copy_prop_act = menu.addAction("Copy Proposed Value")
        copy_prop_act.setEnabled(bool(prop_txt))
        copy_prop_act.triggered.connect(lambda: QApplication.clipboard().setText(prop_txt))

        menu.addSeparator()
        use_cur_act = menu.addAction("Copy Current → Proposed")
        use_cur_act.triggered.connect(lambda: self._copy_current_to_proposed(r_idx))

        paste_act = menu.addAction("Paste into Proposed (Ctrl+V)")
        paste_act.setEnabled(bool((QApplication.clipboard().text() or "").strip()))
        paste_act.triggered.connect(self._paste_into_active_diff_proposed)

        edit_act = menu.addAction("Edit Proposed Value (F2)")
        edit_act.triggered.connect(self._edit_active_diff_proposed)

        menu.exec(self.diff_table.viewport().mapToGlobal(pos))

    def _toggle_or_preview_active_track(self):
        if not (0 <= self._active_row < len(self._tracks)):
            return
        trk = self._tracks[self._active_row]
        pb = self._player_bar
        if pb is not None and pb.current_track is not None:
            if pb.current_track.abs_path == trk.abs_path:
                pb.toggle_play_pause()
                return
        if self._play_track_cb is not None:
            self._play_track_cb(trk)

    def _stop_preview(self):
        if self._player_bar is not None:
            self._player_bar.stop_and_hide()

    def _seek_preview(self, delta_ms: int):
        if self._player_bar is not None:
            self._player_bar.seek_relative(delta_ms)

    def _adjust_preview_volume(self, delta: int):
        if self._player_bar is not None:
            self._player_bar.adjust_volume(delta)

    def _step_active_track(self, delta: int):
        if self.tracks_table is None or len(self._tracks) <= 1:
            return
        new_row = max(0, min(len(self._tracks) - 1, self._active_row + delta))
        if new_row == self._active_row:
            return
        was_playing = bool(self._player_bar is not None and self._player_bar.is_playing())
        self.tracks_table.selectRow(new_row)
        self.tracks_table.setCurrentCell(new_row, 1)
        if was_playing and self._play_track_cb is not None:
            self._play_track_cb(self._tracks[new_row])

    # ---- Initialization & Tables ----

    def _set_track_enabled_ui(self, row: int, enabled: bool):
        if 0 <= row < len(self._track_enabled):
            self._track_enabled[row] = enabled
        if 0 <= row < len(self._track_check_boxes):
            chk = self._track_check_boxes[row]
            chk.blockSignals(True)
            chk.setChecked(enabled)
            chk.blockSignals(False)

    def _populate_initial_tracks_table(self):
        if self.tracks_table is None:
            return
        self._track_check_boxes = []
        self.tracks_table.setUpdatesEnabled(False)
        try:
            for row, trk in enumerate(self._tracks):
                chk_w, chk = _centered_checkbox_widget(
                    True, lambda ch, r=row: self._on_track_enabled_toggled(r, ch)
                )
                self._track_check_boxes.append(chk)
                self.tracks_table.setCellWidget(row, 0, chk_w)
                disp = f"{trk.artist} — {trk.title}" if trk.artist and trk.title else Path(trk.abs_path).name
                self.tracks_table.setItem(row, 1, QTableWidgetItem(disp))
                self.tracks_table.setItem(row, 2, QTableWidgetItem("Ready"))
                self.tracks_table.setItem(row, 3, QTableWidgetItem("—"))
                combo = QComboBox()
                combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                combo.setMinimumContentsLength(14)
                combo.activated.connect(lambda idx, r=row: self._on_track_candidate_changed(r, idx))
                self.tracks_table.setCellWidget(row, 4, combo)
        finally:
            self.tracks_table.setUpdatesEnabled(True)
        if self._tracks:
            self.tracks_table.selectRow(0)

    # ---- Lookup Execution ----

    def _reset_lookup_state(self, target_rows: Sequence[int]):
        """Clears previous scan results, proposed diffs, cover previews, and upper-list UI for target rows."""
        self._clear_notes()
        row_set = set(target_rows)
        for row in target_rows:
            if not (0 <= row < len(self._tracks)):
                continue
            self._results[row] = TrackLookupResult(track=self._tracks[row], query="")
            self._proposed_values.pop(row, None)
            self._field_checked.pop(row, None)
            self._user_edited_fields.pop(row, None)
            self._cover_checked.pop(row, None)
            self._cover_payloads.pop(row, None)
            self._applied_rows.discard(row)

        if self._active_row in row_set:
            self.query_edit.setPlaceholderText("Custom search query for active song (e.g. Artist - Title)...")

        if self.tracks_table is not None:
            self.tracks_table.setUpdatesEnabled(False)
            try:
                for row in target_rows:
                    if not (0 <= row < len(self._tracks)):
                        continue
                    self.tracks_table.setItem(row, 2, QTableWidgetItem("Pending..."))
                    self.tracks_table.setItem(row, 3, QTableWidgetItem("—"))
                    combo = self.tracks_table.cellWidget(row, 4)
                    if isinstance(combo, QComboBox):
                        combo.blockSignals(True)
                        combo.clear()
                        combo.blockSignals(False)
            finally:
                self.tracks_table.setUpdatesEnabled(True)
        elif self.candidates_table is not None and 0 in row_set:
            self.candidates_table.blockSignals(True)
            self.candidates_table.setRowCount(0)
            self.candidates_table.blockSignals(False)

        self._render_diff_for_active()

    def _start_lookup(self, force_deep: bool = False):
        if self._worker and self._worker.isRunning():
            return
        source = str(self.source_combo.currentData() or "free_all")
        mode = str(self.mode_combo.currentData() or "track")
        if self._settings is not None:
            self._settings.setValue("tag_lookup_source", source)

        if source in {"gemini", "deep_gemini"} and not self._rules.gemini_api_key.strip():
            ans = QMessageBox.question(
                self,
                "Gemini API Key Required",
                "Gemini mode requires an API key. Open Tagging Rules → Gemini to configure it now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if ans == QMessageBox.StandardButton.Yes:
                self._open_rules_dialog(initial_tab=1)
            return

        if self.tracks_table is not None:
            target_rows = [r for r, enabled in enumerate(self._track_enabled) if enabled]
        else:
            target_rows = [0] if self._tracks else []

        if not target_rows:
            self.summary_lbl.setText("No songs checked — check at least one song to look up.")
            return

        self._lookup_target_rows = list(target_rows)
        target_tracks = [self._tracks[r] for r in target_rows]

        self._reset_lookup_state(target_rows)
        self.run_btn.setText("Re-Run Lookup")
        self._lookup_active = True
        self.run_btn.setEnabled(False)
        self.re_search_btn.setEnabled(False)
        self.deep_btn.setEnabled(False)
        self.apply_current_btn.setEnabled(False)
        self.apply_btn.setEnabled(False)
        self.cancel_lookup_btn.setVisible(True)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, max(1, len(target_tracks)))
        self.progress_bar.setValue(0)
        self.summary_lbl.setText("Looking up metadata online...")

        self._worker = TagLookupWorker(
            target_tracks,
            source=source,
            rules=self._rules,
            mode=mode,
            query_override=self.query_edit.text().strip() if len(self._tracks) == 1 else "",
            force_deep=force_deep,
            parent=self,
        )
        self._worker.progress.connect(self._on_worker_progress)
        self._worker.track_done.connect(self._on_worker_track_done)
        self._worker.finished_all.connect(self._on_worker_finished)
        self._worker.start()

    def _re_search_active_track(self):
        if self._worker and self._worker.isRunning():
            return
        if not (0 <= self._active_row < len(self._tracks)):
            return
        self._run_single_row_lookup(self._active_row, force_deep=False)

    def _deep_search_active_track(self):
        if self._worker and self._worker.isRunning():
            return
        if not (0 <= self._active_row < len(self._tracks)):
            return
        self._run_single_row_lookup(self._active_row, force_deep=True)

    def _run_single_row_lookup(self, row: int, force_deep: bool = False):
        source = str(self.source_combo.currentData() or "free_all")
        if force_deep and self._rules.gemini_api_key.strip() and source == "free_all":
            source = "hybrid"
        trk = self._tracks[row]
        self._results[row].error = ""
        self._clear_notes()
        self._lookup_active = True
        self.run_btn.setEnabled(False)
        self.re_search_btn.setEnabled(False)
        self.deep_btn.setEnabled(False)
        self.apply_current_btn.setEnabled(False)
        self.apply_btn.setEnabled(False)
        self.cancel_lookup_btn.setVisible(True)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.summary_lbl.setText(f"Searching: {Path(trk.abs_path).name}...")

        self._single_target_row = row
        self._worker = TagLookupWorker(
            [trk],
            source=source,
            rules=self._rules,
            mode="track",
            query_override=self.query_edit.text().strip(),
            force_deep=force_deep,
            parent=self,
        )
        self._worker.finished_all.connect(self._on_single_row_finished)
        self._worker.start()

    def _on_single_row_finished(self, results: list[TrackLookupResult], fatal_err: str):
        self._finish_worker_ui()
        if fatal_err:
            self._update_summary()
            QMessageBox.warning(self, "Lookup Error", fatal_err)
            return
        if results:
            row = getattr(self, "_single_target_row", self._active_row)
            was_applied = row in self._applied_rows
            self._results[row] = results[0]
            self._user_edited_fields.pop(row, None)
            self._cover_payloads.pop(row, None)
            self._applied_rows.discard(row)
            if was_applied:
                self._set_track_enabled_ui(row, True)
            self._recompute_row_from_candidate(row)
            self._update_top_row_ui(row)
            if row == self._active_row:
                self._render_diff_for_active()
        self._update_summary()

    def _cancel_lookup(self):
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self.summary_lbl.setText("Cancelling lookup...")

    def _on_worker_progress(self, done: int, total: int, status_text: str):
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(done)
        self.summary_lbl.setText(f"Lookup {done}/{total}: {status_text}")

    def _on_worker_track_done(self, idx: int, res: TrackLookupResult):
        target_rows = getattr(self, "_lookup_target_rows", None)
        if target_rows is not None:
            if not (0 <= idx < len(target_rows)):
                return
            row = target_rows[idx]
        else:
            row = idx
        if 0 <= row < len(self._results):
            was_applied = row in self._applied_rows
            self._results[row] = res
            self._user_edited_fields.pop(row, None)
            self._cover_payloads.pop(row, None)
            self._applied_rows.discard(row)
            if was_applied:
                self._set_track_enabled_ui(row, True)
            self._recompute_row_from_candidate(row)
            self._update_top_row_ui(row)
            if row == self._active_row:
                self._render_diff_for_active()
            self._update_summary()

    def _on_worker_finished(self, _results: list[TrackLookupResult], fatal_err: str):
        self._finish_worker_ui()
        if fatal_err:
            QMessageBox.warning(self, "Lookup Error", fatal_err)
        for row in getattr(self, "_lookup_target_rows", []):
            if 0 <= row < len(self._results):
                res = self._results[row]
                if not res.query and not res.candidates and not res.error:
                    self._update_top_row_ui(row)
        self._render_diff_for_active()
        self._update_summary()

    def _finish_worker_ui(self):
        self._lookup_active = False
        if self._worker is not None:
            w = self._worker
            self._worker = None
            if not w.isRunning():
                w.deleteLater()
            else:
                cleanup_qthread(
                    w,
                    signals=(w.progress, w.track_done, w.finished_all),
                    timeout_ms=1000,
                    cancel_fn=w.cancel,
                )
        self.run_btn.setEnabled(True)
        self.re_search_btn.setEnabled(True)
        self.deep_btn.setEnabled(True)
        self.cancel_lookup_btn.setVisible(False)
        self.progress_bar.setVisible(False)

    # ---- Programmatic Result Injection & Rule Re-Application ----

    def apply_lookup_results(self, results: list[TrackLookupResult]) -> None:
        """Applies pre-fetched TrackLookupResults directly (used by tests and programmatic callers)."""
        for idx, res in enumerate(results[: len(self._results)]):
            was_applied = idx in self._applied_rows
            self._results[idx] = res
            self._user_edited_fields.pop(idx, None)
            self._cover_payloads.pop(idx, None)
            self._applied_rows.discard(idx)
            if was_applied:
                self._set_track_enabled_ui(idx, True)
            self._recompute_row_from_candidate(idx)
            self._update_top_row_ui(idx)
        self._render_diff_for_active()
        self._update_summary()

    def reapply_rules(self) -> None:
        """Instantly re-normalizes all loaded candidates under the active TagLookupRules (no network)."""
        for idx in range(len(self._results)):
            self._recompute_row_from_candidate(idx, preserve_manual_edits=True)
            self._update_top_row_ui(idx)
        self._render_diff_for_active()
        self._update_summary()

    def _recompute_row_from_candidate(self, row: int, preserve_manual_edits: bool = False):
        res = self._results[row]
        trk = self._tracks[row]
        cand = res.active_candidate()
        if cand is None:
            self._proposed_values[row] = {}
            self._field_checked[row] = {}
            self._cover_checked[row] = False
            return

        norm = normalize_candidate_for_riffle(cand, self._rules, current_track=trk)
        prev_vals = self._proposed_values.get(row, {})
        edited = self._user_edited_fields.get(row, set())
        if preserve_manual_edits and edited:
            for f in edited:
                if f in prev_vals:
                    norm[f] = prev_vals[f]

        self._proposed_values[row] = norm
        only_empty = self.only_empty_chk.isChecked()
        checks: dict[str, bool] = {}
        for field_key, _label in TAG_LOOKUP_FIELDS:
            cur_val = TrackTableModel._field_value_for_track(trk, field_key)
            prop_val = norm.get(field_key, "")
            if self._focus_field is not None:
                if self._focus_field == field_key:
                    should_check = bool(prop_val) and (prop_val != cur_val) and (not only_empty or not cur_val)
                else:
                    should_check = False
            else:
                if not prop_val or prop_val == cur_val:
                    should_check = False
                elif only_empty and cur_val:
                    should_check = False
                else:
                    should_check = True
            checks[field_key] = should_check
        self._field_checked[row] = checks

        # Cover art auto-check policy
        has_online_cover = bool(cand.cover_url)
        if self._focus_field == "cover_art":
            self._cover_checked[row] = has_online_cover
        elif self._focus_field is not None:
            self._cover_checked[row] = False
        elif not has_online_cover:
            self._cover_checked[row] = False
        elif self._rules.cover_art_policy == "always":
            self._cover_checked[row] = True
        elif self._rules.cover_art_policy == "missing_only":
            self._cover_checked[row] = not trk.has_cover
        else:
            self._cover_checked[row] = False

    def _update_top_row_ui(self, row: int):
        res = self._results[row]
        if self.tracks_table is not None:
            trk = self._tracks[row]
            disp = f"{trk.artist} — {trk.title}" if trk.artist and trk.title else Path(trk.abs_path).name
            self.tracks_table.setItem(row, 1, QTableWidgetItem(disp))
            cand = res.active_candidate()
            norm = self._proposed_values.get(row, {})
            row_diff, row_has_cover = self._compute_row_pending_changes(row)
            if cand is not None:
                summary = f"{norm.get('artist') or '?'} — {norm.get('title') or '?'}"
                if norm.get("date"):
                    summary += f" ({norm['date']})"
                if row in self._applied_rows and not row_diff and not row_has_cover:
                    status = "✓ Applied"
                else:
                    status = f"✓ {cand.score:.0f}%" if cand.score >= 75 else f"⚠ {cand.score:.0f}%"
            elif row in self._applied_rows and not row_diff and not row_has_cover:
                summary = disp
                status = "✓ Applied"
            elif res.error:
                summary = f"Error: {res.error[:60]}"
                status = "✗ Error"
            elif not res.query and not res.candidates:
                summary = "Ready"
                status = "—"
            else:
                summary = "No match found"
                status = "✗ No match"

            self.tracks_table.setItem(row, 2, QTableWidgetItem(summary))
            self.tracks_table.setItem(row, 3, QTableWidgetItem(status))

            combo = self.tracks_table.cellWidget(row, 4)
            if isinstance(combo, QComboBox):
                combo.blockSignals(True)
                combo.clear()
                for c in res.candidates:
                    combo.addItem(f"[{c.source}] {c.title} ({c.score:.0f}%)")
                if 0 <= res.selected_idx < combo.count():
                    combo.setCurrentIndex(res.selected_idx)
                combo.blockSignals(False)
        elif self.candidates_table is not None and row == 0:
            self.candidates_table.blockSignals(True)
            self.candidates_table.setUpdatesEnabled(False)
            try:
                self.candidates_table.setRowCount(len(res.candidates))
                for i, c in enumerate(res.candidates):
                    self.candidates_table.setItem(i, 0, QTableWidgetItem(c.source))
                    self.candidates_table.setItem(i, 1, QTableWidgetItem(c.title))
                    self.candidates_table.setItem(i, 2, QTableWidgetItem("; ".join(c.artists)))
                    date_str = c.original_date or c.release_date
                    if c.release_date and c.original_date and c.release_date[:4] != c.original_date[:4]:
                        date_str = f"Orig {c.original_date} / Ed {c.release_date}"
                    alb_disp = f"{c.album} [{date_str}]" if date_str else c.album
                    self.candidates_table.setItem(i, 3, QTableWidgetItem(alb_disp))
                    self.candidates_table.setItem(i, 4, QTableWidgetItem(f"{c.score:.0f}%"))
                if res.candidates:
                    self.candidates_table.selectRow(min(res.selected_idx, len(res.candidates) - 1))
            finally:
                self.candidates_table.setUpdatesEnabled(True)
                self.candidates_table.blockSignals(False)

    # ---- Diff & Cover Art Rendering ----

    def _clear_notes(self):
        self.notes_lbl.clear()
        self.notes_lbl.setVisible(False)

    def _render_diff_for_active(self):
        if not (0 <= self._active_row < len(self._tracks)):
            return
        row = self._active_row
        trk = self._tracks[row]
        res = self._results[row]
        cand = res.active_candidate()
        norm = self._proposed_values.get(row, {})
        checks = self._field_checked.get(row, {})

        self.diff_header_lbl.setText(
            f"<b>Before → After Preview:</b> {html.escape(Path(trk.abs_path).name)}"
        )
        if not self.query_edit.text().strip():
            if res.query:
                self.query_edit.setPlaceholderText(f"Custom query (auto: {res.query})")
            else:
                self.query_edit.setPlaceholderText(
                    "Custom search query for active song (e.g. Artist - Title)..."
                )

        if cand is not None and cand.notes:
            self.notes_lbl.setText(
                f"<small><i>{html.escape(cand.source)}: {html.escape(cand.notes)}</i></small>"
            )
            self.notes_lbl.setVisible(True)
        elif res.error:
            self.notes_lbl.setText(
                f"<small style='color:#c0392b;'>{html.escape(res.error)}</small>"
            )
            self.notes_lbl.setVisible(True)
        else:
            self._clear_notes()

        self._rebuilding_diff = True
        self.diff_table.setUpdatesEnabled(False)
        try:
            changed_bg = QBrush(QColor(255, 215, 110, 48))
            for r_idx, (field_key, label) in enumerate(TAG_LOOKUP_FIELDS):
                cur_val = TrackTableModel._field_value_for_track(trk, field_key)
                prop_val = norm.get(field_key, "")
                is_checked = bool(checks.get(field_key, False))
                will_change = bool(prop_val) and prop_val != cur_val

                chk = self._diff_check_boxes.get(field_key)
                if chk is not None:
                    chk.blockSignals(True)
                    chk.setChecked(is_checked)
                    chk.blockSignals(False)

                lbl_item = QTableWidgetItem(label)
                lbl_item.setFlags(lbl_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                cur_item = QTableWidgetItem(cur_val)
                cur_item.setFlags(cur_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if cur_val:
                    cur_item.setToolTip(cur_val)
                prop_item = QTableWidgetItem(prop_val)
                prop_item.setData(Qt.ItemDataRole.UserRole, field_key)
                if prop_val:
                    prop_item.setToolTip(prop_val)

                if will_change:
                    lbl_item.setBackground(changed_bg)
                    cur_item.setBackground(changed_bg)
                    prop_item.setBackground(changed_bg)

                self.diff_table.setItem(r_idx, 1, lbl_item)
                self.diff_table.setItem(r_idx, 2, cur_item)
                self.diff_table.setItem(r_idx, 3, prop_item)

                # In single-field focus mode, hide non-focused rows for clarity
                if self._focus_field and self._focus_field != "cover_art":
                    self.diff_table.setRowHidden(r_idx, field_key != self._focus_field)
                else:
                    self.diff_table.setRowHidden(r_idx, False)
        finally:
            self.diff_table.setUpdatesEnabled(True)
            self._rebuilding_diff = False

        self._render_cover_strip(row)

    def _render_cover_strip(self, row: int):
        trk = self._tracks[row]
        cand = self._results[row].active_candidate()

        # Current cover
        if trk.abs_path not in self._current_cover_cache:
            self._current_cover_cache[trk.abs_path] = (
                extract_track_artwork(trk.abs_path) if trk.has_cover and Path(trk.abs_path).is_file() else None
            )
        cur_art = self._current_cover_cache[trk.abs_path]
        if cur_art is not None:
            pix = QPixmap.fromImage(QImage.fromData(cur_art.data))
            self.cur_art_thumb.setPixmap(
                pix.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
            self.cur_art_thumb.setCursor(Qt.CursorShape.PointingHandCursor)
            self.cur_art_thumb.setToolTip("Click to view full-size current artwork")
            self.cur_art_info.setText(f"Current: {cur_art.width}×{cur_art.height}")
        else:
            self.cur_art_thumb.setPixmap(QPixmap())
            self.cur_art_thumb.setText("No\nCover")
            self.cur_art_thumb.setCursor(Qt.CursorShape.ArrowCursor)
            self.cur_art_thumb.setToolTip("")
            self.cur_art_info.setText("Current: None")

        # Online cover
        has_url = bool(cand and cand.cover_url)
        fetched = self._cover_payloads.get(row)
        self.fetch_art_btn.setEnabled(has_url)
        self.embed_cover_chk.blockSignals(True)
        self.embed_cover_chk.setEnabled(has_url)
        self.embed_cover_chk.setChecked(bool(self._cover_checked.get(row, False)) and has_url)
        self.embed_cover_chk.blockSignals(False)

        if fetched is not None:
            pix = QPixmap.fromImage(QImage.fromData(fetched.data))
            self.new_art_thumb.setPixmap(
                pix.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
            self.new_art_thumb.setCursor(Qt.CursorShape.PointingHandCursor)
            self.new_art_thumb.setToolTip("Click to view full-size online artwork")
            self.new_art_info.setText(
                f"Online: {fetched.width}×{fetched.height} ({len(fetched.data) // 1024} KB)"
            )
        elif has_url:
            self.new_art_thumb.setPixmap(QPixmap())
            self.new_art_thumb.setText("Online\nReady")
            self.new_art_thumb.setCursor(Qt.CursorShape.PointingHandCursor)
            self.new_art_thumb.setToolTip("Click to fetch and view full-size online artwork")
            self.new_art_info.setText("Online: Ready")
        else:
            self.new_art_thumb.setPixmap(QPixmap())
            self.new_art_thumb.setText("No\nCover")
            self.new_art_thumb.setCursor(Qt.CursorShape.ArrowCursor)
            self.new_art_thumb.setToolTip("")
            self.new_art_info.setText("Online: None")

    def _zoom_current_cover(self):
        if not (0 <= self._active_row < len(self._tracks)):
            return
        trk = self._tracks[self._active_row]
        cur_art = self._current_cover_cache.get(trk.abs_path)
        if cur_art is None:
            return
        title = trk.title or Path(trk.abs_path).name
        ArtworkZoomDialog(cur_art, f"{title} (Current)", parent=self).exec()

    def _zoom_online_cover(self):
        if not (0 <= self._active_row < len(self._tracks)):
            return
        row = self._active_row
        trk = self._tracks[row]
        payload = self._cover_payloads.get(row)
        if payload is None:
            cand = self._results[row].active_candidate()
            if not cand or not cand.cover_url:
                return
            self._fetch_active_cover_preview()
            payload = self._cover_payloads.get(row)
            if payload is None:
                return
        title = trk.title or Path(trk.abs_path).name
        ArtworkZoomDialog(payload, f"{title} (Online)", parent=self).exec()

    def _fetch_active_cover_preview(self):
        row = self._active_row
        cand = self._results[row].active_candidate()
        if not cand or not cand.cover_url:
            return
        self.fetch_art_btn.setEnabled(False)
        self.new_art_info.setText("Downloading cover preview...")
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        try:
            payload = fetch_cover_art_payload(cand.cover_url)
            self._cover_payloads[row] = payload
        except Exception as exc:
            QMessageBox.warning(self, "Cover Download Failed", str(exc))
        if row == self._active_row:
            self._render_cover_strip(row)

    # ---- Signal Handlers ----

    def _on_track_row_changed(self, current_row: int, *_args):
        if 0 <= current_row < len(self._tracks):
            self._active_row = current_row
            self._render_diff_for_active()
            self._update_summary()

    def _on_single_candidate_selected(self, current_row: int, *_args):
        res = self._results[0]
        if 0 <= current_row < len(res.candidates):
            res.selected_idx = current_row
            self._user_edited_fields.pop(0, None)
            self._cover_payloads.pop(0, None)
            self._recompute_row_from_candidate(0)
            self._render_diff_for_active()
            self._update_summary()

    def _on_track_enabled_toggled(self, row: int, checked: bool):
        if 0 <= row < len(self._track_enabled):
            self._track_enabled[row] = checked
            self._update_summary()

    def _on_track_candidate_changed(self, row: int, cand_idx: int):
        res = self._results[row]
        if 0 <= cand_idx < len(res.candidates):
            was_applied = row in self._applied_rows
            res.selected_idx = cand_idx
            self._user_edited_fields.pop(row, None)
            self._cover_payloads.pop(row, None)
            self._applied_rows.discard(row)
            if was_applied:
                self._set_track_enabled_ui(row, True)
            self._recompute_row_from_candidate(row)
            self._update_top_row_ui(row)
            if row == self._active_row:
                self._render_diff_for_active()
            self._update_summary()

    def _on_field_check_toggled(self, field_key: str, checked: bool):
        self._field_checked.setdefault(self._active_row, {})[field_key] = checked
        self._update_summary()

    def _on_embed_cover_toggled(self, checked: bool):
        self._cover_checked[self._active_row] = checked
        self._update_summary()

    def _on_diff_item_edited(self, item: QTableWidgetItem):
        if self._rebuilding_diff or item.column() != 3:
            return
        field_key = item.data(Qt.ItemDataRole.UserRole)
        if not field_key:
            return
        row = self._active_row
        r_idx = item.row()
        new_val = item.text().strip()
        self._proposed_values.setdefault(row, {})[field_key] = new_val
        self._user_edited_fields.setdefault(row, set()).add(field_key)
        cur_val = TrackTableModel._field_value_for_track(self._tracks[row], field_key)
        will_change = new_val != cur_val
        self._field_checked.setdefault(row, {})[field_key] = will_change
        # Update checkbox and row highlight in-place (never recreate items inside itemChanged)
        cell_w = self.diff_table.cellWidget(r_idx, 0)
        if cell_w is not None:
            chk = cell_w.findChild(QCheckBox)
            if chk is not None:
                chk.blockSignals(True)
                chk.setChecked(will_change)
                chk.blockSignals(False)
        bg = QBrush(QColor(255, 215, 110, 48)) if will_change else QBrush()
        self._rebuilding_diff = True
        try:
            item.setToolTip(new_val)
            for c_i in (1, 2, 3):
                it = self.diff_table.item(r_idx, c_i)
                if it is not None:
                    it.setBackground(bg)
        finally:
            self._rebuilding_diff = False
        self._update_summary()

    def _bulk_check_active(self, mode: str):
        row = self._active_row
        trk = self._tracks[row]
        norm = self._proposed_values.get(row, {})
        checks = self._field_checked.setdefault(row, {})
        for field_key, _label in TAG_LOOKUP_FIELDS:
            if self._focus_field and self._focus_field != "cover_art" and field_key != self._focus_field:
                checks[field_key] = False
                continue
            cur_val = TrackTableModel._field_value_for_track(trk, field_key)
            prop_val = norm.get(field_key, "")
            if mode == "none":
                checks[field_key] = False
            elif mode == "empty":
                checks[field_key] = bool(prop_val) and not cur_val
            else:
                checks[field_key] = bool(prop_val) and prop_val != cur_val
        self._render_diff_for_active()
        self._update_summary()

    def _on_only_empty_toggled(self, checked: bool):
        if self._settings is not None and not self._focus_field:
            self._settings.setValue("tag_lookup_only_empty", checked)
        self.reapply_rules()

    def _on_source_changed(self, *_args):
        self._clear_notes()
        self._sync_mode_combo_for_source()

    def _sync_mode_combo_for_source(self):
        if len(self._tracks) <= 1:
            self.mode_combo.setCurrentIndex(0)
            self.mode_combo.setEnabled(False)
            self.mode_combo.setToolTip("")
            return
        src = str(self.source_combo.currentData() or "")
        if src in {"deep", "deep_gemini"}:
            if self.mode_combo.isEnabled():
                self._saved_mode_idx = self.mode_combo.currentIndex()
            self.mode_combo.setCurrentIndex(0)
            self.mode_combo.setEnabled(False)
            self.mode_combo.setToolTip("Deep Search always runs Track-by-Track (1-by-1).")
        else:
            self.mode_combo.setEnabled(True)
            self.mode_combo.setToolTip("")
            if self._saved_mode_idx is not None:
                self.mode_combo.setCurrentIndex(self._saved_mode_idx)
                self._saved_mode_idx = None

    def _update_window_title(self):
        title_suffix = (
            f" — {TAG_LOOKUP_FIELD_LABELS.get(self._focus_field, 'Cover Art')}"
            if self._focus_field
            else ""
        )
        self.setWindowTitle(
            f"Online Auto-Tagger ({len(self._tracks)} song{'s' if len(self._tracks) != 1 else ''}){title_suffix}"
        )

    def _on_focus_field_changed(self):
        val = str(self.focus_field_combo.currentData() or "").strip()
        self._focus_field = val or None
        self._update_window_title()
        self.reapply_rules()

    def _clear_focus_field(self):
        self._focus_field = None
        self.focus_field_combo.blockSignals(True)
        _set_combo_by_data(self.focus_field_combo, "")
        self.focus_field_combo.blockSignals(False)
        self._update_window_title()
        self.reapply_rules()

    def _open_rules_dialog(self, initial_tab: int = 0):
        prev_custom = self._rules.custom_gemini_rules
        dlg = TagLookupRulesDialog(
            self._rules, settings=self._settings, initial_tab=initial_tab, parent=self
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._rules = dlg.rules()
            self.reapply_rules()
            if (
                self._rules.custom_gemini_rules != prev_custom
                and any(r.candidates for r in self._results)
            ):
                self.summary_lbl.setText(
                    "Custom Gemini rules updated — click 'Lookup / Re-Run' to re-query Gemini."
                )

    # ---- Summary & Apply ----

    def _compute_row_pending_changes(self, row: int) -> tuple[dict[str, str], bool]:
        if not (0 <= row < len(self._tracks)):
            return {}, False
        trk = self._tracks[row]
        norm = self._proposed_values.get(row, {})
        checks = self._field_checked.get(row, {})
        row_diff: dict[str, str] = {}
        for field_key, _label in TAG_LOOKUP_FIELDS:
            if not checks.get(field_key, False):
                continue
            prop_val = norm.get(field_key, "")
            cur_val = TrackTableModel._field_value_for_track(trk, field_key)
            if prop_val != cur_val:
                row_diff[field_key] = prop_val
        cand = self._results[row].active_candidate()
        has_cover = bool(self._cover_checked.get(row, False) and cand and cand.cover_url)
        return row_diff, has_cover

    def _compute_pending_changes(self) -> tuple[dict[str, dict[str, str]], list[int]]:
        tag_changes: dict[str, dict[str, str]] = {}
        cover_rows: list[int] = []
        for row, trk in enumerate(self._tracks):
            if not self._track_enabled[row]:
                continue
            row_diff, has_cover = self._compute_row_pending_changes(row)
            if row_diff:
                tag_changes[trk.abs_path] = row_diff
            if has_cover:
                cover_rows.append(row)
        return tag_changes, cover_rows

    def _update_summary(self):
        tag_changes, cover_rows = self._compute_pending_changes()
        n_fields = sum(len(d) for d in tag_changes.values())
        n_covers = len(cover_rows)
        affected = set(tag_changes.keys()) | {self._tracks[r].abs_path for r in cover_rows}
        if not affected:
            self.summary_lbl.setText("No changes checked.")
            self.apply_btn.setEnabled(False)
        else:
            parts = []
            if n_fields:
                parts.append(f"{n_fields} tag field{'s' if n_fields != 1 else ''}")
            if n_covers:
                parts.append(f"{n_covers} cover{'s' if n_covers != 1 else ''}")
            self.summary_lbl.setText(
                f"Will update {' and '.join(parts)} across {len(affected)} song{'s' if len(affected) != 1 else ''}."
            )
            self.apply_btn.setEnabled(not self._lookup_active)

        if len(self._tracks) > 1:
            cur_diff, cur_cover = self._compute_row_pending_changes(self._active_row)
            self.apply_current_btn.setEnabled(
                not self._lookup_active
                and self._apply_single_cb is not None
                and bool(cur_diff or cur_cover)
            )

    def _mark_row_applied(
        self,
        row: int,
        updated_trk: Track,
        applied_fields: dict[str, str],
        applied_cover: bool,
    ):
        self._tracks[row] = updated_trk
        self._results[row].track = updated_trk
        self._current_cover_cache.pop(updated_trk.abs_path, None)
        checks = self._field_checked.setdefault(row, {})
        norm = self._proposed_values.get(row, {})
        for field_key, _label in TAG_LOOKUP_FIELDS:
            if field_key in applied_fields or (
                checks.get(field_key, False)
                and norm.get(field_key, "") == TrackTableModel._field_value_for_track(updated_trk, field_key)
            ):
                checks[field_key] = False
        if applied_cover:
            self._cover_checked[row] = False
        self._applied_rows.add(row)
        rem_diff, rem_cover = self._compute_row_pending_changes(row)
        if not rem_diff and not rem_cover:
            self._set_track_enabled_ui(row, False)
        self._update_top_row_ui(row)

    def _on_apply_current(self):
        if self._lookup_active:
            return
        if self._apply_single_cb is None or not (0 <= self._active_row < len(self._tracks)):
            return
        row = self._active_row
        trk = self._tracks[row]
        row_diff, has_cover = self._compute_row_pending_changes(row)
        if not row_diff and not has_cover:
            return

        self.apply_current_btn.setEnabled(False)
        self.apply_btn.setEnabled(False)
        self.run_btn.setEnabled(False)
        self.re_search_btn.setEnabled(False)
        self.deep_btn.setEnabled(False)

        payload: Optional[ArtworkPayload] = None
        if has_cover:
            cand = self._results[row].active_candidate()
            if cand and cand.cover_url:
                payload = self._cover_payloads.get(row)
                if payload is None:
                    self.summary_lbl.setText(f"Downloading cover art: {Path(trk.abs_path).name}...")
                    QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
                    try:
                        payload = fetch_cover_art_payload(cand.cover_url)
                        self._cover_payloads[row] = payload
                    except Exception as exc:
                        QMessageBox.warning(
                            self,
                            "Cover Download Failed",
                            f"{Path(trk.abs_path).name}: {exc}",
                        )
                        payload = None

        if not row_diff and payload is None:
            self.run_btn.setEnabled(True)
            self.re_search_btn.setEnabled(True)
            self.deep_btn.setEnabled(True)
            self._update_summary()
            return

        try:
            updated_trk, err = self._apply_single_cb(trk, row_diff, payload)
        except Exception as exc:
            updated_trk, err = None, str(exc)

        self.run_btn.setEnabled(True)
        self.re_search_btn.setEnabled(True)
        self.deep_btn.setEnabled(True)

        if err or updated_trk is None:
            QMessageBox.warning(
                self,
                "Tag Save Failed",
                err or f"Could not save changes for {Path(trk.abs_path).name}.",
            )
            self._update_summary()
            return

        self._mark_row_applied(row, updated_trk, row_diff, payload is not None)
        self._render_diff_for_active()
        self._update_summary()

    def _on_apply(self):
        if self._lookup_active:
            return
        tag_changes, cover_rows = self._compute_pending_changes()
        if not tag_changes and not cover_rows:
            return

        self.apply_btn.setEnabled(False)
        self.apply_current_btn.setEnabled(False)
        self.run_btn.setEnabled(False)
        self.re_search_btn.setEnabled(False)
        self.deep_btn.setEnabled(False)

        # Download any checked online covers that haven't been fetched yet
        art_map: dict[str, ArtworkPayload] = {}
        failed_covers: list[str] = []
        for row in cover_rows:
            trk = self._tracks[row]
            cand = self._results[row].active_candidate()
            if not cand or not cand.cover_url:
                continue
            payload = self._cover_payloads.get(row)
            if payload is None:
                self.summary_lbl.setText(f"Downloading cover art: {Path(trk.abs_path).name}...")
                QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
                try:
                    payload = fetch_cover_art_payload(cand.cover_url)
                    self._cover_payloads[row] = payload
                except Exception as exc:
                    failed_covers.append(f"{Path(trk.abs_path).name}: {exc}")
                    payload = None
            if payload is not None:
                art_map[trk.abs_path] = payload

        if failed_covers:
            QMessageBox.warning(
                self,
                "Some Covers Could Not Be Downloaded",
                "These cover downloads failed:\n\n" + "\n".join(failed_covers[:8]),
            )

        if not tag_changes and not art_map:
            self.run_btn.setEnabled(True)
            self.re_search_btn.setEnabled(True)
            self.deep_btn.setEnabled(True)
            self._update_summary()
            return

        applied_paths = set(tag_changes.keys()) | set(art_map.keys())
        applied_rows = {
            r for r, trk in enumerate(self._tracks) if trk.abs_path in applied_paths
        }
        has_remaining_songs = len(self._tracks) > 1 and any(
            r not in applied_rows and r not in self._applied_rows
            for r in range(len(self._tracks))
        )

        # If unchecked/unapplied songs still remain, write the checked batch in-place and keep window open
        if has_remaining_songs and self._apply_batch_cb is not None:
            target_tracks = [self._tracks[r] for r in sorted(applied_rows)]
            try:
                updated_map, errors = self._apply_batch_cb(target_tracks, tag_changes, art_map)
            except Exception as exc:
                updated_map, errors = {}, [str(exc)]

            for r in sorted(applied_rows):
                p = self._tracks[r].abs_path
                if p in updated_map:
                    self._mark_row_applied(
                        r, updated_map[p], tag_changes.get(p, {}), p in art_map
                    )
            self.run_btn.setEnabled(True)
            self.re_search_btn.setEnabled(True)
            self.deep_btn.setEnabled(True)
            if errors:
                QMessageBox.warning(
                    self,
                    "Tag Save Warnings",
                    f"Updated: {len(updated_map)}  |  Failed: {len(errors)}\n\n"
                    + "\n".join(errors[:10]),
                )
            self._render_diff_for_active()
            self._update_summary()
            return

        self._final_tag_changes = tag_changes
        self._final_artwork = art_map
        self.accept()

    def per_file_tag_changes(self) -> dict[str, dict[str, str]]:
        return dict(getattr(self, "_final_tag_changes", {}))

    def per_file_artwork(self) -> dict[str, ArtworkPayload]:
        return dict(getattr(self, "_final_artwork", {}))

    def _cleanup_worker(self):
        if self._worker is not None:
            w = self._worker
            self._worker = None
            cleanup_qthread(
                w,
                signals=(w.progress, w.track_done, w.finished_all),
                timeout_ms=1500,
                cancel_fn=w.cancel,
            )

    def done(self, result: int):
        self._cleanup_worker()
        super().done(result)

    def closeEvent(self, event: QCloseEvent):
        self._cleanup_worker()
        super().closeEvent(event)
