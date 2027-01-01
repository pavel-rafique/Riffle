import sys

sys.dont_write_bytecode = True

import dataclasses
import datetime
import html
import json
import os
import re
import signal
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlencode

from PyQt6.QtCore import (
    QAbstractTableModel,
    QByteArray,
    QDir,
    QEvent,
    QFile,
    QItemSelection,
    QItemSelectionModel,
    QMimeData,
    QModelIndex,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSettings,
    QSize,
    QSortFilterProxyModel,
    QStringListModel,
    Qt,
    QThread,
    QTimer,
    QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QCloseEvent,
    QColor,
    QCursor,
    QDesktopServices,
    QDrag,
    QDragEnterEvent,
    QDropEvent,
    QFileSystemModel,
    QFont,
    QFontDatabase,
    QIcon,
    QImage,
    QIntValidator,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QPolygon,
    QResizeEvent,
    QShortcut,
    QTextCursor,
    QTransform,
)
from PyQt6.QtWidgets import (
    QAbstractItemDelegate,
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QProgressDialog,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
    QTabWidget,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from riffle import __version__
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
    TransferWorker,
    TrashWorker,
    _locate_trashed_file,
    check_disk_space,
    is_inside_folder,
    move_path_to_trash,
    restore_from_trash,
    reveal_file_in_file_manager,
)
from riffle.organizer import (
    DEFAULT_PATTERNS,
    TAG_CHIPS,
    OrganizePlan,
    OrganizeResult,
    OrganizeWorker,
    UndoCopyOrganizeWorker,
    UndoOrganizeWorker,
    _plan_companion_moves,
    _resolve_base_dir,
    build_organize_plan,
    build_path_diff_html,
    check_edited_track_path_sync,
    check_organize_disk_space,
    format_display_path,
    get_track_tag,
    is_absolute_pattern,
    is_track_path_out_of_sync,
    prune_empty_dirs,
    resolve_effective_organize_base,
)
from riffle.player import ElidedLabel, PreviewPlayerBar, SeekSlider, _fmt_ms
from riffle.replaygain import (
    RG_DEFAULT_TARGET_LUFS,
    ReplayGainResult,
    ReplayGainScanWorker,
    detect_rg_engine,
    track_has_replaygain,
)
from riffle.playlist import (
    analyze_playlist_sync,
    analyze_playlist_update,
    append_to_playlist,
    build_synced_playlist_lines,
    create_playlist,
    detect_playlist_settings,
    format_track_path,
    inspect_playlist_entries,
    load_playlist_tracks_standalone,
    resolve_playlist_tracks,
    rewrite_playlist_lines,
    save_rewritten_playlist,
    sync_playlist,
)
from riffle.scanner import SUPPORTED_EXTENSIONS, DropScanWorker, ScanWorker, Track
from riffle.spotify import (
    MatchResult,
    SpotifyPlaylistResult,
    export_missing_tracks,
    fetch_spotify_playlist,
    match_spotify_tracks_to_library,
    parse_spotify_csv,
)
from riffle.tag_editor import (
    COMMON_TAG_SUGGESTIONS,
    ArtworkPayload,
    MetadataWriteWorker,
    RawTagEntry,
    atomic_apply_raw_tag_changes,
    atomic_set_track_artwork,
    atomic_update_track_tags,
    atomic_update_track_tags_and_artwork,
    extract_track_artwork,
    prepare_artwork_payload,
    prepare_artwork_payload_from_bytes,
    prepare_artwork_payload_from_image,
    read_all_track_tags,
    validate_new_tag_key,
)
from riffle.tag_lookup import (
    TAG_LOOKUP_FIELDS,
    TagLookupRules,
)
from riffle.undo import (
    ArtworkEditAction,
    CompoundTagArtworkAction,
    CrateSnapshotAction,
    FileCopyOrganizeAction,
    FileOrganizeAction,
    FolderCleanAction,
    MainListSnapshotAction,
    PlaylistFileAction,
    RawTagEditAction,
    TagEditAction,
    TrashFilesAction,
    UndoAction,
    UndoManager,
)

from riffle.ui.common import (
    ARTWORK_MAX_RECOMMENDED_BYTES,
    ARTWORK_MAX_RECOMMENDED_PX,
    ARTWORK_MIN_RECOMMENDED_PX,
    DEFAULT_GOOGLE_SEARCH_PRESETS,
    DEFAULT_GOOGLE_SEARCH_TEMPLATE,
    GOOGLE_TAG_CHIPS,
    KNOWN_LANGUAGES,
    RIFFLE_TRACKS_MIME,
    UNTAGGED_FILTER,
    _GOOGLE_TAG_TOKEN_RE,
    _range_box,
    _rlabel,
    _warning_theme_color,
    audit_artwork_warnings,
    build_artist_album_text,
    build_custom_google_query,
    build_release_date_query,
    build_web_lookup_url,
    format_bit_depth,
    format_duration,
    format_sample_spec,
    format_size,
    format_total_duration,
    init_app_settings,
    make_broom_icon,
    make_clear_list_icon,
    make_move_icon,
    parse_duration_input,
    ui_icon,
)
from riffle.ui.models import (
    FilterCriteria,
    TrackFilterProxyModel,
    TrackTableModel,
    _split_tag_tokens,
    has_multiple_artists,
    has_suspected_multiple_artists,
)
from riffle.ui.search import (
    QUERY_TOKEN_RE,
    SearchTerm,
    _PUNCT_FOLD_RE,
    _SMART_FIELD_ALIASES,
    _SMART_TOKEN_RE,
    _YEAR_CMP_RE,
    _YEAR_RANGE_RE,
    _match_text_pair,
    _track_matches_term,
    build_track_search_haystack,
    fold_search_punct,
    normalize_search_str,
    parse_search_query,
    parse_smart_search,
)
from riffle.ui.widgets.artwork import (
    ArtworkPanel,
    ArtworkThumb,
    ArtworkZoomDialog,
    ClickableCoverLabel,
)
from riffle.ui.widgets.crate import CratePanel, CrateTreeWidget
from riffle.ui.widgets.table import (
    TagItemDelegate,
    TrackTableView,
    _TagAutoCompleteEdit,
)
from riffle.ui.dialogs.library_tools import (
    FindDuplicatesDialog,
    FolderCleanerDialog,
    ReplayGainDialog,
)
from riffle.ui.dialogs.misc import (
    CopyDialog,
    ShortcutCheatsheetDialog,
    TransferDialog,
    UndoMetadataWorker,
)
from riffle.ui.dialogs.playlists import (
    PlaylistDialog,
    PlaylistPathEditorDialog,
    RefreshPlaylistDialog,
    SpotifyFetchWorker,
    SpotifyImportDialog,
)
from riffle.ui.dialogs.quality import AudioQualityDialog
from riffle.ui.dialogs.tags import (
    AllTagsDialog,
    GoogleSearchDialog,
    TagLookupDialog,
    TagLookupRulesDialog,
    TagToFileDialog,
    _AddTagDialog,
)





class _ElidedProgressDialog(QProgressDialog):
    """Fixed-width progress dialog whose label elides long paths instead of widening."""

    def __init__(
        self,
        label_text: str,
        cancel_text: str,
        minimum: int,
        maximum: int,
        parent: Optional[QWidget] = None,
        width: int = 440,
    ):
        super().__init__("", cancel_text, minimum, maximum, parent)
        self._elided_label = ElidedLabel(label_text, self)
        self.setLabel(self._elided_label)
        self.setFixedWidth(width)

    def setLabelText(self, text: str):  # type: ignore[override]
        self._elided_label.set_full_text(text)

    def labelText(self) -> str:  # type: ignore[override]
        return self._elided_label.full_text()


class _FitElidedLabel(ElidedLabel):
    """ElidedLabel that hugs its exact text width so sibling status-bar widgets shift dynamically."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)

    def sizeHint(self) -> QSize:
        w = self.fontMetrics().horizontalAdvance(self._full_text) + 6 if self._full_text else 0
        return QSize(w, super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:
        return QSize(0, super().minimumSizeHint().height())

    def set_full_text(self, text: str):
        super().set_full_text(text)
        self.updateGeometry()


class _ActiveFiltersLabel(ElidedLabel):
    """Orange elided active-filters label with theme-text-colored separator dots."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setMinimumWidth(0)

    def _update_elided(self):
        if not self._full_text:
            QLabel.setText(self, "")
            return
        avail = max(40, self.width() - 4)
        elided = self.fontMetrics().elidedText(
            self._full_text, Qt.TextElideMode.ElideRight, avail
        )
        text_color = QApplication.palette().color(QPalette.ColorRole.WindowText).name()
        rich = html.escape(elided)
        for pref in ("Active filters:", "Active filter:"):
            if rich.startswith(pref):
                rich = f"<span style='color:{text_color};'>{pref}</span>" + rich[len(pref):]
                break
        rich = rich.replace(
            " &lt;&gt; ", f" <span style='color:{text_color};'>&lt;&gt;</span> "
        )
        QLabel.setText(self, rich)


class MainWindow(QMainWindow):
    DECADES = [
        ("≤50s", 1000, 1959),
        ("60s", 1960, 1969),
        ("70s", 1970, 1979),
        ("80s", 1980, 1989),
        ("90s", 1990, 1999),
        ("2000s", 2000, 2009),
        ("2010s", 2010, 2019),
        ("2020s", 2020, 2029),
    ]

    def __init__(self, settings: Optional[QSettings] = None):
        super().__init__()
        self.setWindowTitle(f"Riffle {__version__}")
        self._restoring_ui = True
        self.resize(1380, 800)

        self.settings = settings if settings is not None else init_app_settings()
        self.library_root = ""
        self._last_scanned_root: Optional[Path] = None
        self.scan_worker: Optional[ScanWorker] = None
        self.drop_worker: Optional[DropScanWorker] = None
        self.trash_worker: Optional[TrashWorker] = None
        self.organize_worker: Optional[OrganizeWorker] = None
        self._undo_organize_worker: Optional[UndoOrganizeWorker] = None
        self._undo_copy_worker: Optional[UndoCopyOrganizeWorker] = None
        self._undo_copy_action: Optional[FileCopyOrganizeAction] = None
        self._organize_prog: Optional[QProgressDialog] = None
        self.meta_worker: Optional[MetadataWriteWorker] = None
        self._undo_meta_worker: Optional[UndoMetadataWorker] = None
        self._meta_prog: Optional[QProgressDialog] = None
        self.undo_manager = UndoManager(max_steps=50)
        self._pending_undo_action: Optional[UndoAction] = None
        self._pending_undo_ops: list[bool] = []  # queued True=undo, False=redo while async worker runs
        self._loaded_crate_playlist_path: Optional[Path] = None
        self._session_move_map: dict[str, str] = {}
        self._pending_path_sync: set[str] = set()
        self._inferred_sync_pattern: Optional[str] = None
        self._selection_order: list[str] = []
        self._isolate_field: str = ""
        self._isolate_value: str = ""
        self._isolate_display: str = ""
        self._open_spotify_after_scan: bool = False
        self._last_active_list: str = "table"  # "table" or "crate"
        self._decade_buttons: list[tuple[QPushButton, int, int]] = []
        self._more_filter_widgets: list[QWidget] = []
        self._dir_completer_initialized = False

        self._last_normal_size = QSize(
            max(640, self.settings.value("window_normal_width", 1380, type=int)),
            max(480, self.settings.value("window_normal_height", 800, type=int)),
        )
        self._saved_maximized = self.settings.value("window_maximized", False, type=bool)
        self._last_sidebar_width = max(
            290, self.settings.value("sidebar_width", 380, type=int)
        )
        self._last_artwork_height = max(
            120, self.settings.value("sidebar_artwork_height", 220, type=int)
        )
        self._last_crate_height = max(
            120, self.settings.value("sidebar_crate_height", 410, type=int)
        )
        self._initial_show_done = False

        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(120)
        self._filter_timer.timeout.connect(self.apply_filters)

        self._artwork_timer = QTimer(self)
        self._artwork_timer.setSingleShot(True)
        self._artwork_timer.setInterval(35)
        self._artwork_timer.timeout.connect(self._refresh_artwork_panel)

        self._ui_save_timer = QTimer(self)
        self._ui_save_timer.setSingleShot(True)
        self._ui_save_timer.setInterval(250)
        self._ui_save_timer.timeout.connect(self._save_ui_state)

        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(10, 8, 10, 8)
        main_layout.setSpacing(6)

        # --- Top Bar: Choose Folder, Editable Library Path, Manual Scan & Progress Bar ---
        top_row = QHBoxLayout()
        self.folder_edit = QLineEdit()
        self.folder_edit.setMinimumWidth(220)
        self.folder_edit.setMaximumWidth(350)
        self.folder_edit.setClearButtonEnabled(True)
        self.folder_edit.setPlaceholderText(
            "Type, paste, or choose a music folder (e.g. ~/Music/Library), then click Scan..."
        )
        self.folder_edit.textEdited.connect(self._ensure_dir_completer)
        self.folder_edit.returnPressed.connect(self.start_scan)

        last_folder = self.settings.value("last_folder", "", type=str)
        if last_folder and Path(last_folder).is_dir():
            self.folder_edit.setText(last_folder)
            self.library_root = last_folder

        browse_btn = QPushButton("Choose Folder...")
        browse_btn.setIcon(ui_icon("folder-music", QStyle.StandardPixmap.SP_DirOpenIcon))
        browse_btn.clicked.connect(self.choose_folder)

        self.scan_btn = QPushButton("Scan")
        self.scan_btn.setIcon(ui_icon("view-refresh", QStyle.StandardPixmap.SP_BrowserReload))
        self.scan_btn.setMaximumWidth(72)
        self.scan_btn.clicked.connect(self.start_scan)

        self.clear_scan_btn = QPushButton("Clear")
        self.clear_scan_btn.setIcon(make_clear_list_icon())
        self.clear_scan_btn.setMaximumWidth(72)
        self.clear_scan_btn.setToolTip("Clear the scanned track list (keeps The Crate intact)")
        self.clear_scan_btn.clicked.connect(self.clear_scan)

        self.undo_btn = QToolButton()
        self.undo_btn.setIcon(ui_icon("edit-undo", QStyle.StandardPixmap.SP_ArrowBack))
        self.undo_btn.setToolTip("Undo (Ctrl+Z)")
        self.undo_btn.setEnabled(False)
        self.undo_btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.undo_menu = QMenu(self)
        self.undo_menu.aboutToShow.connect(lambda: self._populate_undo_history_menu(True))
        self.undo_btn.setMenu(self.undo_menu)
        self.undo_btn.clicked.connect(self.undo_last_action)

        self.redo_btn = QToolButton()
        self.redo_btn.setIcon(ui_icon("edit-redo", QStyle.StandardPixmap.SP_ArrowForward))
        self.redo_btn.setToolTip("Redo (Ctrl+Shift+Z)")
        self.redo_btn.setEnabled(False)
        self.redo_btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.redo_menu = QMenu(self)
        self.redo_menu.aboutToShow.connect(lambda: self._populate_undo_history_menu(False))
        self.redo_btn.setMenu(self.redo_menu)
        self.redo_btn.clicked.connect(self.redo_last_action)

        self.scan_progress = QProgressBar()
        self.scan_progress.setFixedWidth(72)
        self.scan_progress.setVisible(False)

        self.cancel_scan_btn = QPushButton("Cancel")
        self.cancel_scan_btn.setIcon(
            ui_icon("process-stop", QStyle.StandardPixmap.SP_DialogCancelButton)
        )
        self.cancel_scan_btn.setMaximumWidth(72)
        self.cancel_scan_btn.setVisible(False)
        self.cancel_scan_btn.clicked.connect(self.cancel_scan)

        self._artwork_visible: bool = True
        self.toggle_crate_btn = QPushButton("Crate (0)")
        self.toggle_crate_btn.setCheckable(True)
        self.toggle_crate_btn.setChecked(True)
        self.toggle_crate_btn.setIcon(
            ui_icon("folder-favorites", QStyle.StandardPixmap.SP_FileDialogListView)
        )
        self.toggle_crate_btn.setToolTip("Show or hide The Crate staging panel (Alt+C)")
        self.toggle_crate_btn.toggled.connect(self._on_toggle_crate)

        self.shortcuts_btn = QToolButton()
        self.shortcuts_btn.setIcon(
            ui_icon("help-about", QStyle.StandardPixmap.SP_DialogHelpButton)
        )
        self.shortcuts_btn.setToolTip("Keyboard Shortcuts & Tips (F1)")
        self.shortcuts_btn.clicked.connect(self.open_shortcuts_cheatsheet)

        # --- Built-in Audio Preview Transport (Always Visible in Top Bar) ---
        saved_vol = self.settings.value("player_volume", 80, type=int)
        saved_rg = self.settings.value("player_rg_enabled", False, type=bool)
        self.player_bar = PreviewPlayerBar(
            initial_volume=saved_vol, initial_rg_enabled=saved_rg, parent=self
        )
        self.player_bar.play_requested.connect(self._play_selected_from_active_list)
        self.player_bar.prev_requested.connect(lambda: self._step_preview_track(-1))
        self.player_bar.next_requested.connect(lambda: self._step_preview_track(1))
        self.player_bar.volume_changed.connect(
            lambda v: self.settings.setValue("player_volume", v)
        )
        self.player_bar.rg_toggled.connect(
            lambda enabled: self.settings.setValue("player_rg_enabled", enabled)
        )
        self._transport_slot = QWidget()
        self._transport_slot.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        ts_layout = QHBoxLayout(self._transport_slot)
        ts_layout.setContentsMargins(4, 0, 4, 0)
        ts_layout.setSpacing(0)
        ts_layout.addWidget(self.player_bar, 1)

        def _vsep() -> QFrame:
            line = QFrame()
            line.setFrameShape(QFrame.Shape.VLine)
            line.setFrameShadow(QFrame.Shadow.Sunken)
            line.setFixedHeight(20)
            return line

        self._transport_sep_left = _vsep()
        self._transport_sep_right = _vsep()

        top_row.addWidget(self.undo_btn)
        top_row.addWidget(self.redo_btn)
        top_row.addSpacing(4)
        top_row.addWidget(_vsep())
        top_row.addSpacing(4)
        top_row.addWidget(browse_btn)
        top_row.addWidget(self.folder_edit, 1)
        top_row.addWidget(self.scan_btn)
        top_row.addWidget(self.cancel_scan_btn)
        top_row.addWidget(self.clear_scan_btn)
        top_row.addWidget(self.scan_progress)
        top_row.addSpacing(4)
        top_row.addWidget(self._transport_sep_left)
        top_row.addWidget(self._transport_slot, 2)
        top_row.addWidget(self._transport_sep_right)
        top_row.addSpacing(4)
        top_row.addWidget(self.toggle_crate_btn)
        top_row.addWidget(self.shortcuts_btn)
        main_layout.addLayout(top_row)

        # --- Symmetrical 4-Column Filter Grid ---
        filter_box = QFrame()
        filter_box.setObjectName("filter_box")
        filter_box.setFrameShape(QFrame.Shape.NoFrame)
        filter_box.setStyleSheet(
            "QFrame#filter_box {"
            "  border: 1px solid rgba(128, 128, 128, 0.38);"
            "  border-radius: 8px;"
            "}"
        )
        f_grid = QGridLayout(filter_box)
        f_grid.setContentsMargins(10, 8, 8, 8)
        f_grid.setHorizontalSpacing(10)
        f_grid.setVerticalSpacing(7)
        for field_col in (1, 3, 5, 7):
            f_grid.setColumnStretch(field_col, 1)

        # Row 0: Search (spans Cols 1-2) | Language (Col 3) | Genre (Col 4)
        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText(
            'Search everything (Ctrl+F) — "phrase", -exclude, jazz | blues, artist:pink, year:1970-1979, 24bit...'
        )
        self.search_edit.setToolTip(
            "Smart Search (Ctrl+F to focus, Esc to clear):\n"
            "• Accent & punctuation tolerant (beyonce → Beyoncé, dont → Don't, ac dc → AC/DC)\n"
            "• Exact phrase & exclude: \"dark side\" -live\n"
            "• OR matching: jazz | blues   or   flac OR dsf\n"
            "• Field prefixes: artist:, album:, title:, genre:, lang:, composer:, comment:, fmt:, path:\n"
            "• Year ranges: year:1970-1979, year:>=2020, year:<1980\n"
            "• File dates: added:7d, added:24h, added:today, modified:>=2026-12-01\n"
            "• Quality specs: lossless, hires, dsd, 24bit, 96khz, lossy"
        )
        self.search_edit.installEventFilter(self)

        self.language_combo = QComboBox()
        self.language_combo.addItem("ALL")

        self.genre_combo = QComboBox()
        self.genre_combo.addItem("ALL")

        f_grid.addWidget(_rlabel("Search:"), 0, 0)
        f_grid.addWidget(self.search_edit, 0, 1, 1, 3)
        f_grid.addWidget(_rlabel("Language:"), 0, 4)
        f_grid.addWidget(self.language_combo, 0, 5)
        f_grid.addWidget(_rlabel("Genre:"), 0, 6)
        f_grid.addWidget(self.genre_combo, 0, 7)

        # Always-visible mini cover thumbnail (right edge inside filter box); click toggles Artwork panel
        self.artwork_thumb = ArtworkThumb()
        self.artwork_thumb.clicked.connect(self.toggle_artwork_panel)
        f_grid.addWidget(
            self.artwork_thumb,
            0,
            8,
            3,
            1,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
        )
        f_grid.setColumnStretch(8, 0)

        # Row 1: Artist (Col 1) | Album (Col 2) | Format (Col 3) | Year From-To (Col 4)
        self.artist_edit = QLineEdit()
        self.artist_edit.setClearButtonEnabled(True)
        self.artist_edit.setPlaceholderText("Artist / Album Artist...")

        self.album_edit = QLineEdit()
        self.album_edit.setClearButtonEnabled(True)
        self.album_edit.setPlaceholderText("Album...")

        self.format_combo = QComboBox()
        self.format_combo.addItem("ALL")

        year_validator = QIntValidator(1000, 2999, self)
        self.year_from_edit = QLineEdit()
        self.year_from_edit.setValidator(year_validator)
        self.year_from_edit.setPlaceholderText("From")

        self.year_to_edit = QLineEdit()
        self.year_to_edit.setValidator(year_validator)
        self.year_to_edit.setPlaceholderText("To")

        f_grid.addWidget(_rlabel("Artist:"), 1, 0)
        f_grid.addWidget(self.artist_edit, 1, 1)
        f_grid.addWidget(_rlabel("Album:"), 1, 2)
        f_grid.addWidget(self.album_edit, 1, 3)
        f_grid.addWidget(_rlabel("Format:"), 1, 4)
        f_grid.addWidget(self.format_combo, 1, 5)
        f_grid.addWidget(_rlabel("Year:"), 1, 6)
        f_grid.addWidget(_range_box(self.year_from_edit, self.year_to_edit), 1, 7)

        # Row 2: Decades (Cols 1-4) | Clean Folders + Find Duplicates aligned with Format (Col 5) | More Filters + Clear (Cols 6-7)
        decade_strip = QWidget()
        decade_row = QHBoxLayout(decade_strip)
        decade_row.setContentsMargins(0, 0, 0, 0)
        decade_row.setSpacing(4)
        for label, y1, y2 in self.DECADES:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setMaximumWidth(58)
            btn.clicked.connect(
                lambda checked, a=y1, b=y2: self._on_decade_toggled(a, b, checked)
            )
            self._decade_buttons.append((btn, y1, y2))
            decade_row.addWidget(btn)
        decade_row.addStretch()

        tools_strip = QWidget()
        tools_row = QHBoxLayout(tools_strip)
        tools_row.setContentsMargins(0, 0, 0, 0)
        tools_row.setSpacing(4)

        self.clean_folders_btn = QPushButton("Clean Folders")
        self.clean_folders_btn.setIcon(make_broom_icon())
        self.clean_folders_btn.setToolTip(
            "Safety-first Junk & Empty Folder Cleaner (Ctrl+Shift+K)"
        )
        self.clean_folders_btn.clicked.connect(self.open_folder_cleaner_dialog)
        tools_row.addWidget(self.clean_folders_btn)

        self.find_dups_btn = QPushButton("Find Duplicates")
        self.find_dups_btn.setIcon(
            ui_icon("edit-find", QStyle.StandardPixmap.SP_FileDialogContentsView)
        )
        self.find_dups_btn.setToolTip("Find and clean up duplicate songs (Ctrl+Shift+F)")
        self.find_dups_btn.clicked.connect(self.open_find_duplicates_dialog)
        tools_row.addWidget(self.find_dups_btn)
        tools_row.addStretch()

        right_strip = QWidget()
        right_row = QHBoxLayout(right_strip)
        right_row.setContentsMargins(0, 0, 0, 0)
        right_row.setSpacing(4)
        right_row.addStretch()

        self.more_filters_btn = QPushButton("More Filters ▸")
        self.more_filters_btn.setCheckable(True)
        self.more_filters_btn.toggled.connect(self._on_toggle_more_filters)
        right_row.addWidget(self.more_filters_btn)

        self.refresh_filters_btn = QPushButton()
        self.refresh_filters_btn.setIcon(
            ui_icon("view-refresh", QStyle.StandardPixmap.SP_BrowserReload)
        )
        self.refresh_filters_btn.setFixedWidth(30)
        self.refresh_filters_btn.setEnabled(False)
        self.refresh_filters_btn.setToolTip("Refresh Filters (Ctrl+R) — no edited rows pinned")
        self.refresh_filters_btn.clicked.connect(self.refresh_filters)
        right_row.addWidget(self.refresh_filters_btn)

        clear_btn = QPushButton("Clear Filters")
        clear_btn.setIcon(ui_icon("window-close", QStyle.StandardPixmap.SP_DialogCloseButton))
        clear_btn.setToolTip(
            "Clear all search, filter & isolation criteria (Ctrl+Q; Ctrl+Shift+Q also closes More Filters)"
        )
        clear_btn.clicked.connect(self.clear_filters)
        right_row.addWidget(clear_btn)

        # Keep More Filters & Refresh identical in height to Clear Filters
        # (prevents Unicode ▸/▾ symbol font fallback from making More Filters taller)
        row_btn_h = clear_btn.sizeHint().height()
        if row_btn_h > 0:
            self.more_filters_btn.setFixedHeight(row_btn_h)
            self.refresh_filters_btn.setFixedHeight(row_btn_h)

        f_grid.addWidget(_rlabel("Decades:"), 2, 0)
        f_grid.addWidget(decade_strip, 2, 1, 1, 4)
        f_grid.addWidget(tools_strip, 2, 5, 1, 1)
        f_grid.addWidget(right_strip, 2, 6, 1, 2)

        # Row 3: Thin Separator Line (visible when More Filters is expanded)
        more_divider = QFrame()
        more_divider.setFrameShape(QFrame.Shape.HLine)
        more_divider.setFrameShadow(QFrame.Shadow.Sunken)
        f_grid.addWidget(more_divider, 3, 0, 1, 9)
        self._more_filter_widgets.append(more_divider)

        # Row 4 (More Filters): Title | Folder | Composer | Length
        self.title_edit = QLineEdit()
        self.title_edit.setClearButtonEnabled(True)
        self.title_edit.setPlaceholderText("Song title...")

        self.composer_edit = QLineEdit()
        self.composer_edit.setClearButtonEnabled(True)
        self.composer_edit.setPlaceholderText("Composer / music director...")

        self.comment_edit = QLineEdit()
        self.comment_edit.setClearButtonEnabled(True)
        self.comment_edit.setPlaceholderText("Comment / notes...")

        self.path_edit = QLineEdit()
        self.path_edit.setClearButtonEnabled(True)
        self.path_edit.setPlaceholderText("Subfolder / path...")

        # Row 5 (More Filters): Quality | Bitrate | Comment | Audit
        self.audio_spec_combo = QComboBox()
        self.audio_spec_combo.addItem("ALL")
        self.audio_spec_combo.insertSeparator(self.audio_spec_combo.count())
        self.audio_spec_combo.addItems(
            [
                "Lossless Only",
                "Hi-Res / DSD Only",
                "Lossy Only",
                "DSD (.dsf / .dff)",
            ]
        )
        self.audio_spec_combo.insertSeparator(self.audio_spec_combo.count())
        self.audio_spec_combo.addItems(
            [
                "32-bit",
                "24-bit+",
                "24-bit",
                "16-bit",
            ]
        )
        self.audio_spec_combo.insertSeparator(self.audio_spec_combo.count())
        self.audio_spec_combo.addItems(
            [
                "352.8+ kHz (DXD)",
                "192+ kHz",
                "192 kHz",
                "176.4 kHz",
                "96 kHz",
                "88.2+ kHz (Hi-Res)",
                "88.2 kHz",
                "48 kHz",
                "44.1 kHz",
            ]
        )

        br_validator = QIntValidator(0, 99999, self)
        self.bitrate_min_edit = QLineEdit()
        self.bitrate_min_edit.setValidator(br_validator)
        self.bitrate_min_edit.setPlaceholderText("Min kbps")
        self.bitrate_max_edit = QLineEdit()
        self.bitrate_max_edit.setValidator(br_validator)
        self.bitrate_max_edit.setPlaceholderText("Max kbps")
        br_box = _range_box(self.bitrate_min_edit, self.bitrate_max_edit)

        self.dur_min_edit = QLineEdit()
        self.dur_min_edit.setPlaceholderText("Min (1:00)")
        self.dur_max_edit = QLineEdit()
        self.dur_max_edit.setPlaceholderText("Max (8:00)")
        dur_box = _range_box(self.dur_min_edit, self.dur_max_edit)

        self.audit_combo = QComboBox()
        self.audit_combo.addItems(
            [
                "ALL",
                "Edited This Session",
                "Path Out of Sync (Tag → File)",
                "Missing Year",
                "Missing Language",
                "Missing Genre",
                "Missing Album",
                "Missing Artist",
                "Missing Album Artist",
                "Missing Composer",
                "Missing Track #",
                "Missing Cover Art",
                "Has Cover Art",
                "Missing ReplayGain",
                "Has ReplayGain",
                "Missing Any Core Tag",
                "Multiple Artists",
                "Multiple Artists (Suspected)",
            ]
        )

        for col_idx, (lbl_txt, field_w) in enumerate(
            [
                ("Title:", self.title_edit),
                ("Folder:", self.path_edit),
                ("Composer:", self.composer_edit),
                ("Length:", dur_box),
            ]
        ):
            lbl = _rlabel(lbl_txt)
            f_grid.addWidget(lbl, 4, col_idx * 2)
            f_grid.addWidget(field_w, 4, col_idx * 2 + 1)
            self._more_filter_widgets.extend([lbl, field_w])

        for col_idx, (lbl_txt, field_w) in enumerate(
            [
                ("Quality:", self.audio_spec_combo),
                ("Bitrate:", br_box),
                ("Comment:", self.comment_edit),
                ("Audit:", self.audit_combo),
            ]
        ):
            lbl = _rlabel(lbl_txt)
            f_grid.addWidget(lbl, 5, col_idx * 2)
            f_grid.addWidget(field_w, 5, col_idx * 2 + 1)
            self._more_filter_widgets.extend([lbl, field_w])

        # Lock label column widths across both collapsed and expanded rows so
        # toggling More Filters never shifts any textbox horizontally.
        for lbl_col in (0, 2, 4, 6):
            max_w = 0
            for r in range(f_grid.rowCount()):
                item = f_grid.itemAtPosition(r, lbl_col)
                w = item.widget() if item is not None else None
                if isinstance(w, QLabel):
                    max_w = max(max_w, w.sizeHint().width())
            if max_w > 0:
                f_grid.setColumnMinimumWidth(lbl_col, max_w)

        # Keep all 4 field columns consistent regardless of combo item lengths
        # or whether More Filters is expanded/collapsed (zero horizontal shift).
        for cb in (
            self.language_combo,
            self.genre_combo,
            self.format_combo,
            self.audio_spec_combo,
            self.audit_combo,
        ):
            cb.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            cb.setMinimumContentsLength(6)
            cb.setSizePolicy(QSizePolicy.Policy.Expanding, cb.sizePolicy().verticalPolicy())
        for rng in (br_box, dur_box):
            rng.setSizePolicy(QSizePolicy.Policy.Expanding, rng.sizePolicy().verticalPolicy())

        for w in self._more_filter_widgets:
            w.setVisible(False)

        main_layout.addWidget(filter_box)

        for text_widget in (
            self.search_edit,
            self.artist_edit,
            self.album_edit,
            self.year_from_edit,
            self.year_to_edit,
            self.title_edit,
            self.composer_edit,
            self.comment_edit,
            self.path_edit,
            self.bitrate_min_edit,
            self.bitrate_max_edit,
            self.dur_min_edit,
            self.dur_max_edit,
        ):
            text_widget.textChanged.connect(self._schedule_filter_apply)

        self.year_from_edit.textChanged.connect(self._sync_decade_buttons)
        self.year_to_edit.textChanged.connect(self._sync_decade_buttons)

        for combo_widget in (
            self.language_combo,
            self.genre_combo,
            self.format_combo,
            self.audio_spec_combo,
            self.audit_combo,
        ):
            combo_widget.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            combo_widget.setMinimumContentsLength(6)
            combo_widget.view().setMinimumWidth(220)
            combo_widget.currentTextChanged.connect(self.apply_filters)

        # --- Center Splitter: Results Table + Right Sidebar (Artwork + Crate) ---
        self.splitter = QSplitter(Qt.Orientation.Horizontal)

        self.model = TrackTableModel()
        self.model.tag_edit_requested.connect(self._on_tag_edit_requested)
        self.proxy = TrackFilterProxyModel()
        self.proxy.setSourceModel(self.model)

        self.table = TrackTableView()
        self.table.setMinimumSize(260, 90)
        self.table.files_dropped.connect(self.on_files_dropped_to_table)
        self.table.set_selected_paths_provider(
            lambda: [t.abs_path for t in self.selected_tracks_in_selection_order()]
        )
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.DoubleClicked
        )
        self.table.setItemDelegate(
            TagItemDelegate(self._tag_suggestions_for_column, self.table)
        )
        self.table.setAlternatingRowColors(True)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.show_context_menu)
        self.table.selectionModel().selectionChanged.connect(
            self._update_selection_order
        )
        self.table.pressed.connect(lambda *_: self._mark_active_list("table"))
        self.table.selectionModel().selectionChanged.connect(self._on_table_selection_changed)
        self.table.selectionModel().currentChanged.connect(
            lambda *_: self._schedule_artwork_refresh()
        )

        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(20)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionsMovable(True)
        header.setStretchLastSection(False)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._show_header_menu)

        self._default_table_widths = {
            0: 36,   # #
            1: 190,  # Title
            2: 140,  # Artist
            3: 160,  # Album
            4: 115,  # Genre
            5: 88,   # Language
            6: 88,   # Year (full release date)
            7: 58,   # Format
            8: 88,   # Bitrate
            9: 64,   # Duration
            10: 72,  # Size
            11: 140, # Composer
            12: 115, # Sample Rate
            13: 150, # Comment
            14: 140, # Album Artist
            15: 56,  # Disc #
            16: 54,  # Cover
            17: 260, # Absolute Path
            18: 88,  # Track Gain
            19: 84,  # Track Peak
            20: 88,  # Album Gain
            21: 84,  # Album Peak
            22: 76,  # Bit Depth
            23: 132, # Date Added
            24: 132, # Date Modified
        }
        self._table_col_widths: dict[int, int] = dict(self._default_table_widths)
        for col_idx, width in self._default_table_widths.items():
            self.table.setColumnWidth(col_idx, width)
        for hidden_col in TrackTableModel.DEFAULT_HIDDEN_COLS:
            self.table.setColumnHidden(hidden_col, True)
        header.sectionResized.connect(self._on_table_section_resized)
        header.sectionMoved.connect(lambda *_: self._schedule_ui_state_save())

        self.artwork_panel = ArtworkPanel()
        self.artwork_panel.set_art_clicked.connect(self.prompt_and_set_artwork)
        self.artwork_panel.paste_art_clicked.connect(self.paste_artwork_from_clipboard)
        self.artwork_panel.set_art_from_file.connect(self.set_artwork_from_path)
        self.artwork_panel.remove_art_clicked.connect(self.remove_selected_artwork)
        self.artwork_panel.export_art_clicked.connect(self.export_current_artwork)

        self.crate_panel = CratePanel()
        self._crate_col_widths: dict[int, int] = dict(self.crate_panel.DEFAULT_WIDTHS)
        crate_hdr = self.crate_panel.tree.header()
        crate_hdr.sectionResized.connect(self._on_crate_section_resized)
        crate_hdr.sectionMoved.connect(lambda *_: self._schedule_ui_state_save())
        self.crate_panel.columns_changed.connect(self._schedule_ui_state_save)
        self.crate_panel.changed.connect(self._on_crate_changed)
        self.crate_panel.play_requested.connect(self._play_crate_track_in_preview)
        self.crate_panel.tree.itemSelectionChanged.connect(
            lambda: self._mark_active_list("crate")
        )
        self.crate_panel.tree.itemPressed.connect(
            lambda *_: self._mark_active_list("crate")
        )
        self.crate_panel.copy_requested.connect(
            lambda: self._open_transfer_for_tracks("copy", self.crate_panel.tracks())
        )
        self.crate_panel.move_requested.connect(
            lambda: self._open_transfer_for_tracks("move", self.crate_panel.tracks())
        )
        self.crate_panel.create_playlist_requested.connect(
            lambda: self._open_playlist_for_tracks(
                "create",
                self.crate_panel.tracks(),
                loaded_playlist_path=self._loaded_crate_playlist_path,
            )
        )
        self.crate_panel.update_playlist_requested.connect(
            lambda: self._open_playlist_for_tracks(
                "update",
                self.crate_panel.tracks(),
                loaded_playlist_path=self._loaded_crate_playlist_path,
                default_update_action="sync",
            )
        )
        self.crate_panel.detach_loaded_playlist_requested.connect(
            lambda: self._set_loaded_crate_playlist(None)
        )
        self.crate_panel.load_playlist_requested.connect(self.load_playlist_into_crate)
        self.crate_panel.import_spotify_requested.connect(self.import_spotify_into_crate)
        self.crate_panel.show_in_main_list_requested.connect(
            self._on_crate_show_in_main_list_requested
        )
        self.crate_panel.allow_duplicates_changed.connect(
            lambda checked: self.settings.setValue("crate_allow_duplicates", checked)
        )
        self.crate_panel.crate_mutated.connect(self._on_crate_mutated)
        self.crate_panel.tree.tracks_dropped.connect(self._on_tracks_dropped_to_crate)
        self.crate_panel.tree.playlist_files_dropped.connect(
            self._on_playlist_files_dropped_to_crate
        )

        self.right_sidebar = QSplitter(Qt.Orientation.Vertical)
        self.right_sidebar.setChildrenCollapsible(False)
        self.right_sidebar.addWidget(self.artwork_panel)
        self.right_sidebar.addWidget(self.crate_panel)
        self.right_sidebar.setCollapsible(0, False)
        self.right_sidebar.setCollapsible(1, False)
        self.right_sidebar.setStretchFactor(0, 2)
        self.right_sidebar.setStretchFactor(1, 3)
        self.right_sidebar.setSizes([self._last_artwork_height, self._last_crate_height])
        self.right_sidebar.splitterMoved.connect(self._on_right_splitter_moved)

        # --- Bottom Action Bar (Attached beneath Main Table so Right Sidebar aligns flush) ---
        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 0, 0, 0)
        bottom_row.setSpacing(6)

        self.select_all_btn = QPushButton("Select All")
        self.select_all_btn.setToolTip("Select all songs (Alt+Click or Ctrl+Shift+A to deselect all)")
        self.select_all_btn.clicked.connect(self._on_select_all_clicked)
        # Keep width steady so holding Alt doesn't shift the bottom bar
        self.select_all_btn.setText("Deselect All")
        self.select_all_btn.setMinimumWidth(self.select_all_btn.sizeHint().width())
        self.select_all_btn.setText("Select All")

        self.add_crate_btn = QPushButton("Crate →")
        self.add_crate_btn.setToolTip("Add selected songs to The Crate (Ctrl+D)")
        self.add_crate_btn.clicked.connect(self.add_selected_to_crate)

        self.tag_to_file_btn = QToolButton()
        self.tag_to_file_btn.setText("Tag → File")
        self.tag_to_file_btn.setIcon(
            ui_icon("document-edit", QStyle.StandardPixmap.SP_FileDialogDetailedView)
        )
        self.tag_to_file_btn.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        self.tag_to_file_btn.setPopupMode(
            QToolButton.ToolButtonPopupMode.MenuButtonPopup
        )
        self._ttf_default_tooltip = (
            "Quick Tag → File using your saved folder & pattern (Ctrl+T)\n"
            "Click the arrow for Preview & Pattern editor (Ctrl+Shift+T)"
        )
        self.tag_to_file_btn.setToolTip(self._ttf_default_tooltip)
        self.tag_to_file_btn.clicked.connect(self.run_quick_tag_to_file)

        ttf_menu = QMenu(self.tag_to_file_btn)
        self.ttf_sync_out_of_sync_act = QAction("Organize Out-of-Sync Edited Tracks...", ttf_menu)
        self.ttf_sync_out_of_sync_act.setIcon(
            ui_icon("document-edit", QStyle.StandardPixmap.SP_FileDialogDetailedView)
        )
        self.ttf_sync_out_of_sync_act.triggered.connect(self.open_tag_to_file_for_out_of_sync)
        self.ttf_sync_out_of_sync_act.setVisible(False)
        ttf_menu.addAction(self.ttf_sync_out_of_sync_act)

        self.ttf_dismiss_sync_act = QAction("Dismiss Path-Sync Reminder", ttf_menu)
        self.ttf_dismiss_sync_act.triggered.connect(self.dismiss_path_sync_reminder)
        self.ttf_dismiss_sync_act.setVisible(False)
        ttf_menu.addAction(self.ttf_dismiss_sync_act)

        self.ttf_sync_sep = ttf_menu.addSeparator()
        self.ttf_sync_sep.setVisible(False)

        self.ttf_preview_act = QAction("Preview && Edit Pattern...\tCtrl+Shift+T", ttf_menu)
        self.ttf_preview_act.setIcon(
            ui_icon("document-edit", QStyle.StandardPixmap.SP_FileDialogDetailedView)
        )
        self.ttf_preview_act.triggered.connect(lambda: self.open_tag_to_file_dialog())
        ttf_menu.addAction(self.ttf_preview_act)
        ttf_menu.addSeparator()

        self.ttf_always_preview_act = QAction("Always show preview first", ttf_menu)
        self.ttf_always_preview_act.setCheckable(True)
        self.ttf_always_preview_act.setChecked(
            self.settings.value("organize_always_preview", False, type=bool)
        )
        self.ttf_always_preview_act.toggled.connect(
            lambda v: self.settings.setValue("organize_always_preview", bool(v))
        )
        ttf_menu.addAction(self.ttf_always_preview_act)

        self.ttf_remind_exit_act = QAction("Remind on exit when paths are out of sync", ttf_menu)
        self.ttf_remind_exit_act.setCheckable(True)
        self.ttf_remind_exit_act.setChecked(
            self.settings.value("organize_remind_on_exit", True, type=bool)
        )
        self.ttf_remind_exit_act.toggled.connect(
            lambda v: self.settings.setValue("organize_remind_on_exit", bool(v))
        )
        ttf_menu.addAction(self.ttf_remind_exit_act)
        self.tag_to_file_btn.setMenu(ttf_menu)

        self.actions_menu_btn = QPushButton("Actions")
        self.actions_menu_btn.setIcon(
            ui_icon("application-menu", QStyle.StandardPixmap.SP_FileDialogDetailedView)
        )
        self.actions_menu_btn.setToolTip(
            "Copy or move selected files, create/update playlists, or edit playlist paths"
        )
        actions_menu = QMenu(self.actions_menu_btn)

        self.copy_files_act = QAction("Copy Selected...", actions_menu)
        self.copy_files_act.setIcon(ui_icon("edit-copy", QStyle.StandardPixmap.SP_DirLinkIcon))
        self.copy_files_act.triggered.connect(lambda: self.open_transfer_dialog("copy"))

        self.move_files_act = QAction("Move Selected...", actions_menu)
        self.move_files_act.setIcon(make_move_icon())
        self.move_files_act.triggered.connect(lambda: self.open_transfer_dialog("move"))

        self.create_pl_act = QAction("New Playlist...", actions_menu)
        self.create_pl_act.setIcon(
            ui_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton)
        )
        self.create_pl_act.triggered.connect(lambda: self.open_playlist_dialog("create"))

        self.update_pl_act = QAction("Update Playlist...", actions_menu)
        self.update_pl_act.setIcon(
            ui_icon("view-refresh", QStyle.StandardPixmap.SP_BrowserReload)
        )
        self.update_pl_act.triggered.connect(lambda: self.open_playlist_dialog("update"))

        self.edit_pl_paths_act = QAction("Edit Playlist Path...", actions_menu)
        self.edit_pl_paths_act.setIcon(
            ui_icon("document-edit", QStyle.StandardPixmap.SP_FileDialogDetailedView)
        )
        self.edit_pl_paths_act.triggered.connect(self.open_playlist_path_editor)

        self.refresh_pl_paths_act = QAction("Refresh / Repair Playlist Paths...", actions_menu)
        self.refresh_pl_paths_act.setIcon(
            ui_icon("view-refresh", QStyle.StandardPixmap.SP_BrowserReload)
        )
        self.refresh_pl_paths_act.triggered.connect(self.open_playlist_repair_dialog)

        self.clear_edit_marks_act = QAction("Clear Edit Markings", actions_menu)
        self.clear_edit_marks_act.setIcon(make_clear_list_icon())
        self.clear_edit_marks_act.triggered.connect(self.clear_session_edit_markings)

        self.all_tags_act = QAction("Properties && All Tags...\tAlt+Enter", actions_menu)
        self.all_tags_act.setIcon(
            ui_icon("document-edit", QStyle.StandardPixmap.SP_FileDialogDetailedView)
        )
        self.all_tags_act.triggered.connect(
            lambda: self.open_all_tags_dialog(initial_tab="properties")
        )

        self.tag_lookup_act = QAction("Online Auto-Tagger...\tCtrl+Shift+L", actions_menu)
        self.tag_lookup_act.setIcon(
            ui_icon("edit-find", QStyle.StandardPixmap.SP_BrowserReload)
        )
        self.tag_lookup_act.triggered.connect(lambda: self.open_tag_lookup_dialog())

        self.tag_lookup_rules_act = QAction("Auto-Tagger Rules && Gemini...", actions_menu)
        self.tag_lookup_rules_act.setIcon(
            ui_icon("configure", QStyle.StandardPixmap.SP_FileDialogDetailedView)
        )
        self.tag_lookup_rules_act.triggered.connect(self.open_tag_lookup_rules_dialog)

        self.replaygain_act = QAction("ReplayGain Scanner...\tCtrl+Shift+R", actions_menu)
        self.replaygain_act.setIcon(
            ui_icon("audio-volume-high", QStyle.StandardPixmap.SP_MediaVolume)
        )
        self.replaygain_act.triggered.connect(self.open_replaygain_dialog)

        self.audio_quality_act = QAction("Audio Quality Check...\tCtrl+Shift+H", actions_menu)
        self.audio_quality_act.setIcon(
            ui_icon("view-statistics", QStyle.StandardPixmap.SP_ComputerIcon)
        )
        self.audio_quality_act.triggered.connect(lambda: self.open_audio_quality_dialog())

        self.find_dups_act = QAction("Find Duplicates...\tCtrl+Shift+F", actions_menu)
        self.find_dups_act.setIcon(
            ui_icon("edit-find", QStyle.StandardPixmap.SP_FileDialogContentsView)
        )
        self.find_dups_act.triggered.connect(self.open_find_duplicates_dialog)

        self.clean_folders_act = QAction("Clean Junk / Empty Folders...\tCtrl+Shift+K", actions_menu)
        self.clean_folders_act.setIcon(make_broom_icon())
        self.clean_folders_act.triggered.connect(self.open_folder_cleaner_dialog)

        actions_menu.addAction(self.all_tags_act)
        actions_menu.addAction(self.tag_lookup_act)
        actions_menu.addAction(self.tag_lookup_rules_act)
        actions_menu.addAction(self.replaygain_act)
        actions_menu.addAction(self.audio_quality_act)
        actions_menu.addAction(self.find_dups_act)
        actions_menu.addAction(self.clean_folders_act)
        actions_menu.addSeparator()
        actions_menu.addAction(self.copy_files_act)
        actions_menu.addAction(self.move_files_act)
        actions_menu.addSeparator()
        actions_menu.addAction(self.create_pl_act)
        actions_menu.addAction(self.update_pl_act)
        actions_menu.addSeparator()
        actions_menu.addAction(self.edit_pl_paths_act)
        actions_menu.addAction(self.refresh_pl_paths_act)
        actions_menu.addSeparator()
        actions_menu.addAction(self.clear_edit_marks_act)
        self.actions_menu_btn.setMenu(actions_menu)

        bottom_row.addWidget(self.select_all_btn)
        bottom_row.addWidget(self.add_crate_btn)
        bottom_row.addWidget(self.tag_to_file_btn)
        bottom_row.addWidget(self.actions_menu_btn)

        self.isolate_banner = QWidget()
        iso_lay = QHBoxLayout(self.isolate_banner)
        iso_lay.setContentsMargins(6, 0, 0, 0)
        iso_lay.setSpacing(8)
        iso_sep = QFrame()
        iso_sep.setFrameShape(QFrame.Shape.VLine)
        iso_sep.setFrameShadow(QFrame.Shadow.Sunken)
        iso_lay.addWidget(iso_sep)
        self.isolate_banner_lbl = QLabel("")
        self.isolate_banner_lbl.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        iso_lay.addWidget(self.isolate_banner_lbl, 1)
        clear_iso_btn = QPushButton("Clear (Ctrl+Shift+I)")
        clear_iso_btn.setToolTip("Clear column isolation (Ctrl+Shift+I)")
        clear_iso_btn.clicked.connect(self.clear_isolation)
        iso_lay.addWidget(clear_iso_btn)
        self.isolate_banner.setVisible(False)
        bottom_row.addWidget(self.isolate_banner, 100)
        bottom_row.addStretch(1)

        left_pane = QWidget()
        left_layout = QVBoxLayout(left_pane)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)
        left_layout.addWidget(self.table, 1)
        left_layout.addLayout(bottom_row)

        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(left_pane)
        self.splitter.addWidget(self.right_sidebar)
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, False)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([max(400, 1350 - self._last_sidebar_width), self._last_sidebar_width])
        self.splitter.splitterMoved.connect(self._on_main_splitter_moved)

        main_layout.addWidget(self.splitter, 1)

        # Bottom status strip: stats + active filters on the left, now-playing track info on the right
        sb = self.statusBar()
        sb.setSizeGripEnabled(True)
        sb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        sb.setMinimumWidth(80)

        left_status = QWidget()
        left_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        left_status_lay = QHBoxLayout(left_status)
        left_status_lay.setContentsMargins(0, 0, 0, 0)
        left_status_lay.setSpacing(6)

        self.stats_label = _FitElidedLabel("No folder scanned yet.")
        left_status_lay.addWidget(self.stats_label, 0)

        self._active_filters_sep = QLabel("|")
        self._active_filters_sep.setStyleSheet("color: #9ca3af;")
        self._active_filters_sep.setVisible(False)
        left_status_lay.addWidget(self._active_filters_sep, 0)

        self.active_filters_label = _ActiveFiltersLabel("")
        self.active_filters_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.active_filters_label.setStyleSheet("color: #d97706; font-weight: 600;")
        left_status_lay.addWidget(self.active_filters_label, 1)

        sb.addWidget(left_status, 1)
        sb.addPermanentWidget(self.player_bar.track_label, 1)

        # --- Keyboard Shortcuts ---
        copy_shortcut = QShortcut(QKeySequence.StandardKey.Copy, self.table)
        copy_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        copy_shortcut.activated.connect(self.copy_current_cell)

        remove_list_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.table)
        remove_list_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        remove_list_shortcut.activated.connect(self.remove_selected_from_list)

        del_table_shortcut = QShortcut(QKeySequence("Ctrl+Del"), self.table)
        del_table_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        del_table_shortcut.activated.connect(self.trash_selected_tracks)

        copy_aa_shortcut = QShortcut(QKeySequence("Ctrl+Shift+C"), self)
        copy_aa_shortcut.activated.connect(self.copy_current_artist_album)

        google_shortcut = QShortcut(QKeySequence("Ctrl+G"), self)
        google_shortcut.activated.connect(lambda: self.lookup_current_on_web("google"))

        google_custom_shortcut = QShortcut(QKeySequence("Ctrl+Shift+G"), self)
        google_custom_shortcut.activated.connect(self.open_google_search_customizer)

        undo_shortcut = QShortcut(QKeySequence("Ctrl+Z"), self)
        undo_shortcut.activated.connect(self._on_undo_shortcut)

        redo_shortcut = QShortcut(QKeySequence("Ctrl+Shift+Z"), self)
        redo_shortcut.activated.connect(self._on_redo_shortcut)

        redo_shortcut_y = QShortcut(QKeySequence("Ctrl+Y"), self)
        redo_shortcut_y.activated.connect(self._on_redo_shortcut)

        paste_shortcut = QShortcut(QKeySequence("Ctrl+V"), self)
        paste_shortcut.activated.connect(self._on_paste_shortcut)

        crate_shortcut = QShortcut(QKeySequence("Ctrl+D"), self)
        crate_shortcut.activated.connect(self.add_selected_to_crate)

        show_crate_in_main_shortcut = QShortcut(QKeySequence("Ctrl+M"), self.crate_panel)
        show_crate_in_main_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        show_crate_in_main_shortcut.activated.connect(self.show_selected_crate_track_in_main_list)
        self._show_crate_in_main_shortcut = show_crate_in_main_shortcut

        deselect_shortcut = QShortcut(QKeySequence("Ctrl+Shift+A"), self)
        deselect_shortcut.activated.connect(self.deselect_all_tracks)

        scroll_sel_shortcut = QShortcut(QKeySequence("Alt+S"), self)
        scroll_sel_shortcut.activated.connect(lambda: self.scroll_to_selected_track(1))
        self._scroll_sel_shortcut = scroll_sel_shortcut

        scroll_sel_prev_shortcut = QShortcut(QKeySequence("Alt+Shift+S"), self)
        scroll_sel_prev_shortcut.activated.connect(lambda: self.scroll_to_selected_track(-1))
        self._scroll_sel_prev_shortcut = scroll_sel_prev_shortcut

        focus_main_shortcut = QShortcut(QKeySequence("Alt+1"), self)
        focus_main_shortcut.activated.connect(self.focus_main_list)
        self._focus_main_shortcut = focus_main_shortcut

        focus_crate_shortcut = QShortcut(QKeySequence("Alt+2"), self)
        focus_crate_shortcut.activated.connect(self.focus_crate)
        self._focus_crate_shortcut = focus_crate_shortcut

        toggle_crate_shortcut = QShortcut(QKeySequence("Alt+C"), self)
        toggle_crate_shortcut.activated.connect(self.toggle_crate_btn.toggle)
        self._toggle_crate_shortcut = toggle_crate_shortcut

        ttf_preview_shortcut = QShortcut(QKeySequence("Ctrl+Shift+T"), self)
        ttf_preview_shortcut.activated.connect(lambda: self.open_tag_to_file_dialog())

        refresh_filters_shortcut = QShortcut(QKeySequence("Ctrl+R"), self)
        refresh_filters_shortcut.activated.connect(
            lambda: self.refresh_filters() if self.refresh_filters_btn.isEnabled() else None
        )

        ttf_quick_shortcut = QShortcut(QKeySequence("Ctrl+T"), self)
        ttf_quick_shortcut.activated.connect(self.run_quick_tag_to_file)

        tag_lookup_shortcut = QShortcut(QKeySequence("Ctrl+Shift+L"), self)
        tag_lookup_shortcut.activated.connect(lambda: self.open_tag_lookup_dialog())

        tag_lookup_col_shortcut = QShortcut(QKeySequence("Ctrl+L"), self.table)
        tag_lookup_col_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        tag_lookup_col_shortcut.activated.connect(self.open_tag_lookup_for_current_column)

        isolate_shortcut = QShortcut(QKeySequence("Ctrl+I"), self.table)
        isolate_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        isolate_shortcut.activated.connect(self.isolate_current_cell)
        self._isolate_shortcut = isolate_shortcut

        clear_isolate_shortcut = QShortcut(QKeySequence("Ctrl+Shift+I"), self)
        clear_isolate_shortcut.activated.connect(self.clear_isolation)
        self._clear_isolate_shortcut = clear_isolate_shortcut

        clear_all_filters_shortcut = QShortcut(QKeySequence("Ctrl+Q"), self)
        clear_all_filters_shortcut.activated.connect(self.clear_filters)

        clear_filters_close_more_shortcut = QShortcut(QKeySequence("Ctrl+Shift+Q"), self)
        clear_filters_close_more_shortcut.activated.connect(self.clear_filters_and_close_more)
        self._clear_all_filters_shortcut = clear_all_filters_shortcut

        open_folder_shortcut = QShortcut(QKeySequence("Ctrl+O"), self)
        open_folder_shortcut.activated.connect(self.open_current_containing_folder)
        self._open_folder_shortcut = open_folder_shortcut

        rg_shortcut = QShortcut(QKeySequence("Ctrl+Shift+R"), self)
        rg_shortcut.activated.connect(self.open_replaygain_dialog)

        quality_shortcut = QShortcut(QKeySequence("Ctrl+Shift+H"), self)
        quality_shortcut.activated.connect(lambda: self.open_audio_quality_dialog())

        dups_shortcut = QShortcut(QKeySequence("Ctrl+Shift+F"), self)
        dups_shortcut.activated.connect(self.open_find_duplicates_dialog)

        clean_shortcut = QShortcut(QKeySequence("Ctrl+Shift+K"), self)
        clean_shortcut.activated.connect(self.open_folder_cleaner_dialog)

        all_tags_shortcut = QShortcut(QKeySequence("Ctrl+E"), self)
        all_tags_shortcut.activated.connect(lambda: self.open_all_tags_dialog(initial_tab="tags"))

        song_info_shortcut_ret = QShortcut(QKeySequence("Alt+Return"), self)
        song_info_shortcut_ret.activated.connect(
            lambda: self.open_all_tags_dialog(initial_tab="properties")
        )

        song_info_shortcut_ent = QShortcut(QKeySequence("Alt+Enter"), self)
        song_info_shortcut_ent.activated.connect(
            lambda: self.open_all_tags_dialog(initial_tab="properties")
        )

        shortcuts_help_shortcut = QShortcut(QKeySequence("F1"), self)
        shortcuts_help_shortcut.activated.connect(self.open_shortcuts_cheatsheet)

        focus_search_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        focus_search_shortcut.activated.connect(self._focus_main_search)

        space_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Space), self.table)
        space_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        space_shortcut.activated.connect(self._on_space_pressed)

        crate_space_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Space), self.crate_panel.tree)
        crate_space_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        crate_space_shortcut.activated.connect(self._on_crate_space_pressed)
        self._crate_space_shortcut = crate_space_shortcut

        stop_table_shortcut = QShortcut(QKeySequence("Shift+Space"), self.table)
        stop_table_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        stop_table_shortcut.activated.connect(self.player_bar.stop_and_hide)

        stop_crate_shortcut = QShortcut(QKeySequence("Shift+Space"), self.crate_panel.tree)
        stop_crate_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        stop_crate_shortcut.activated.connect(self.player_bar.stop_and_hide)

        prev_track_shortcut = QShortcut(QKeySequence("Alt+Left"), self)
        prev_track_shortcut.activated.connect(lambda: self._step_preview_track(-1))

        next_track_shortcut = QShortcut(QKeySequence("Alt+Right"), self)
        next_track_shortcut.activated.connect(lambda: self._step_preview_track(1))

        seek_back_2_shortcut = QShortcut(QKeySequence("Ctrl+Left"), self)
        seek_back_2_shortcut.activated.connect(lambda: self._on_seek_shortcut(-2000, False))

        seek_fwd_2_shortcut = QShortcut(QKeySequence("Ctrl+Right"), self)
        seek_fwd_2_shortcut.activated.connect(lambda: self._on_seek_shortcut(2000, False))

        seek_back_5_shortcut = QShortcut(QKeySequence("Ctrl+Shift+Left"), self)
        seek_back_5_shortcut.activated.connect(lambda: self._on_seek_shortcut(-5000, True))

        seek_fwd_5_shortcut = QShortcut(QKeySequence("Ctrl+Shift+Right"), self)
        seek_fwd_5_shortcut.activated.connect(lambda: self._on_seek_shortcut(5000, True))

        vol_up_shortcut = QShortcut(QKeySequence("Ctrl+Up"), self)
        vol_up_shortcut.activated.connect(lambda: self._adjust_preview_volume(5))

        vol_down_shortcut = QShortcut(QKeySequence("Ctrl+Down"), self)
        vol_down_shortcut.activated.connect(lambda: self._adjust_preview_volume(-5))

        self._restore_ui_state()
        self._restoring_ui = False

        if self.library_root:
            self.stats_label.setText("Folder ready. Click 'Scan' to load songs.")

    # --- Lazy Directory Autocompletion & UI Persistence ---

    def _ensure_dir_completer(self):
        if self._dir_completer_initialized:
            return
        self._dir_completer_initialized = True
        fs_model = QFileSystemModel(self)
        fs_model.setFilter(QDir.Filter.AllDirs | QDir.Filter.NoDotAndDotDot)
        fs_model.setRootPath("")
        completer = QCompleter(fs_model, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.folder_edit.setCompleter(completer)

    def _schedule_ui_state_save(self):
        if not self._restoring_ui:
            self._ui_save_timer.start()

    def _on_table_section_resized(self, logical_index: int, _old_size: int, new_size: int):
        if self._restoring_ui:
            return
        if new_size > 0 and not self.table.isColumnHidden(logical_index):
            self._table_col_widths[logical_index] = new_size
            self._schedule_ui_state_save()

    def _on_crate_section_resized(self, logical_index: int, _old_size: int, new_size: int):
        if self._restoring_ui:
            return
        if new_size > 0 and not self.crate_panel.tree.isColumnHidden(logical_index):
            self._crate_col_widths[logical_index] = new_size
            self._schedule_ui_state_save()

    def _on_main_splitter_moved(self, _pos: int, _index: int):
        if self._restoring_ui or not self.right_sidebar.isVisible():
            return
        sizes = self.splitter.sizes()
        if len(sizes) >= 2 and sizes[1] > 0:
            self._last_sidebar_width = max(290, sizes[1])
            self._schedule_ui_state_save()

    def _on_right_splitter_moved(self, _pos: int, _index: int):
        if self._restoring_ui:
            return
        if self.artwork_panel.isVisible() and self.crate_panel.isVisible():
            v_sizes = self.right_sidebar.sizes()
            if len(v_sizes) >= 2 and v_sizes[0] > 0 and v_sizes[1] > 0:
                self._last_artwork_height = max(120, v_sizes[0])
                self._last_crate_height = max(120, v_sizes[1])
                self._schedule_ui_state_save()

    def _capture_live_sidebar_sizes(self):
        if self.right_sidebar.isVisible():
            sizes = self.splitter.sizes()
            if len(sizes) >= 2 and sizes[1] > 0:
                self._last_sidebar_width = max(290, sizes[1])
            if self.artwork_panel.isVisible() and self.crate_panel.isVisible():
                v_sizes = self.right_sidebar.sizes()
                if len(v_sizes) >= 2 and v_sizes[0] > 0 and v_sizes[1] > 0:
                    self._last_artwork_height = max(120, v_sizes[0])
                    self._last_crate_height = max(120, v_sizes[1])

    def _apply_saved_sidebar_sizes(self):
        any_open = self._artwork_visible or self.toggle_crate_btn.isChecked()
        if not any_open:
            return
        min_table_w = max(260, self.table.minimumWidth())
        min_side_w = 290
        total_w = sum(self.splitter.sizes())
        if not self.isVisible() or total_w < (min_table_w + min_side_w):
            total_w = max(min_table_w + self._last_sidebar_width, self.width() - 24)
        target_side_w = max(
            min_side_w,
            min(self._last_sidebar_width, max(min_side_w, total_w - min_table_w)),
        )
        prev_flag = self._restoring_ui
        self._restoring_ui = True
        try:
            self.splitter.setSizes([max(min_table_w, total_w - target_side_w), target_side_w])
            if self._artwork_visible and self.toggle_crate_btn.isChecked():
                self.right_sidebar.setSizes(
                    [max(120, self._last_artwork_height), max(120, self._last_crate_height)]
                )
        finally:
            self._restoring_ui = prev_flag

    @staticmethod
    def _encode_width_map(widths: dict[int, int]) -> str:
        return ",".join(f"{k}:{v}" for k, v in sorted(widths.items()) if v > 0)

    @staticmethod
    def _decode_width_map(raw: str) -> dict[int, int]:
        out: dict[int, int] = {}
        if not raw:
            return out
        for pair in raw.split(","):
            if ":" not in pair:
                continue
            k_s, v_s = pair.split(":", 1)
            if k_s.strip().isdigit() and v_s.strip().isdigit():
                val = int(v_s.strip())
                if val > 0:
                    out[int(k_s.strip())] = val
        return out

    def _clamp_size_to_screen(self, sz: QSize) -> QSize:
        w = max(640, sz.width())
        h = max(480, sz.height())
        if QApplication.platformName() == "offscreen":
            return QSize(w, h)
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if avail.width() >= 640 and avail.height() >= 480:
                w = min(w, avail.width())
                h = min(h, avail.height())
        return QSize(w, h)

    def _restore_ui_state(self):
        geom = self.settings.value("window_geometry")
        if isinstance(geom, QByteArray) and not geom.isEmpty():
            self.restoreGeometry(geom)

        self._saved_maximized = self.settings.value(
            "window_maximized",
            bool(self.windowState() & Qt.WindowState.WindowMaximized) or self.isMaximized(),
            type=bool,
        )
        self._last_normal_size = self._clamp_size_to_screen(self._last_normal_size)
        if not self._saved_maximized:
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMaximized)
            self.resize(self._last_normal_size)
        else:
            self.resize(self._last_normal_size)
            self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)

        header = self.table.horizontalHeader()
        hdr_state = self.settings.value("table_header_state_v2")
        saved_hdr_cols = self.settings.value("table_header_col_count", 0, type=int)
        if (
            isinstance(hdr_state, QByteArray)
            and not hdr_state.isEmpty()
            and saved_hdr_cols == len(TrackTableModel.COLUMNS)
        ):
            header.restoreState(hdr_state)
        else:
            # Place Bit Depth right after Bitrate by default on fresh/upgraded layouts
            bd_vis = header.visualIndex(22)
            br_vis = header.visualIndex(8)
            if bd_vis >= 0 and br_vis >= 0 and bd_vis != br_vis + 1:
                header.moveSection(bd_vis, br_vis + 1)
        header.setMinimumSectionSize(20)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionsMovable(True)
        header.setStretchLastSection(False)

        saved_t_widths = self._decode_width_map(
            self.settings.value("table_col_widths_v2", "", type=str)
        )
        if saved_t_widths:
            self._table_col_widths.update(saved_t_widths)
        else:
            for c in range(len(TrackTableModel.COLUMNS)):
                if not self.table.isColumnHidden(c) and self.table.columnWidth(c) > 0:
                    self._table_col_widths[c] = self.table.columnWidth(c)

        if self.settings.contains("table_hidden_cols_v2"):
            raw_hidden = self.settings.value("table_hidden_cols_v2", "", type=str)
            hidden_set = {
                int(x) for x in raw_hidden.split(",") if x.strip().isdigit()
            } - {1}
            if not self.settings.value("rg_cols_default_hidden_v1", False, type=bool):
                hidden_set.update({18, 19, 20, 21})
                self.settings.setValue("rg_cols_default_hidden_v1", True)
            if not self.settings.value("date_cols_default_hidden_v1", False, type=bool):
                hidden_set.update({23, 24})
                self.settings.setValue("date_cols_default_hidden_v1", True)
            for c in range(len(TrackTableModel.COLUMNS)):
                self.table.setColumnHidden(c, c in hidden_set)
        else:
            self.settings.setValue("rg_cols_default_hidden_v1", True)
            self.settings.setValue("date_cols_default_hidden_v1", True)

        for c in range(len(TrackTableModel.COLUMNS)):
            if not self.table.isColumnHidden(c) and c in self._table_col_widths:
                self.table.setColumnWidth(c, self._table_col_widths[c])

        if not self.settings.value("year_col_full_date_v1", False, type=bool):
            if not self.table.isColumnHidden(6) and self.table.columnWidth(6) < 88:
                self.table.setColumnWidth(6, 88)
                self._table_col_widths[6] = 88
            self.settings.setValue("year_col_full_date_v1", True)

        crate_hdr_state = self.settings.value(
            "crate_header_state_v2", self.settings.value("crate_header_state")
        )
        if isinstance(crate_hdr_state, QByteArray) and not crate_hdr_state.isEmpty():
            self.crate_panel.tree.header().restoreState(crate_hdr_state)
            self.crate_panel.tree.header().setSectionResizeMode(
                QHeaderView.ResizeMode.Interactive
            )
            self.crate_panel.tree.header().setStretchLastSection(True)

        saved_c_widths = self._decode_width_map(
            self.settings.value("crate_col_widths_v2", "", type=str)
        )
        if saved_c_widths:
            self._crate_col_widths.update(saved_c_widths)

        if self.settings.contains("crate_hidden_cols_v2"):
            raw_c_hidden = self.settings.value("crate_hidden_cols_v2", "", type=str)
            c_hidden_set = {
                int(x) for x in raw_c_hidden.split(",") if x.strip().isdigit()
            } - {1}
            for c in range(len(CratePanel.COLUMNS)):
                self.crate_panel.tree.setColumnHidden(c, c in c_hidden_set)
            if not self.settings.value("crate_path_col_init_v1", False, type=bool):
                self.crate_panel.tree.setColumnHidden(7, True)
                self.settings.setValue("crate_path_col_init_v1", True)

        for c in range(len(CratePanel.COLUMNS)):
            if not self.crate_panel.tree.isColumnHidden(c) and c in self._crate_col_widths:
                self.crate_panel.tree.setColumnWidth(c, self._crate_col_widths[c])

        art_vis = self.settings.value("artwork_visible", True, type=bool)
        crate_vis = self.settings.value("crate_visible", True, type=bool)
        crate_allow_dups = self.settings.value("crate_allow_duplicates", False, type=bool)
        self.crate_panel.set_allow_duplicates(crate_allow_dups)
        self._artwork_visible = art_vis
        self.toggle_crate_btn.blockSignals(True)
        self.toggle_crate_btn.setChecked(crate_vis)
        self.toggle_crate_btn.blockSignals(False)
        self.artwork_panel.setVisible(art_vis)
        self.crate_panel.setVisible(crate_vis)
        self.right_sidebar.setVisible(art_vis or crate_vis)
        self._apply_saved_sidebar_sizes()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._initial_show_done:
            self._initial_show_done = True
            QTimer.singleShot(0, self._post_show_layout_sync)

    def show_with_saved_state(self):
        if self._saved_maximized:
            self.showMaximized()
        else:
            self.show()

    def _sync_track_label_alignment(self):
        return

    def _post_show_layout_sync(self):
        if not self.isMaximized() and QApplication.platformName() != "offscreen":
            clamped = self._clamp_size_to_screen(self.size())
            if clamped != self.size():
                self.resize(clamped)
        self._apply_saved_sidebar_sizes()
        self._sync_track_label_alignment()

    def resizeEvent(self, event: QResizeEvent):
        super().resizeEvent(event)
        self._sync_track_label_alignment()
        if self._restoring_ui:
            return
        is_max = bool(self.windowState() & Qt.WindowState.WindowMaximized) or self.isMaximized()
        if not is_max and not self.isFullScreen() and not self.isMinimized():
            sz = self.size()
            if sz.width() >= 400 and sz.height() >= 300:
                self._last_normal_size = QSize(sz.width(), sz.height())
            self._schedule_ui_state_save()

    def changeEvent(self, event: QEvent):
        if event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            self._update_select_all_label(False)
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and not self._restoring_ui:
            self._saved_maximized = (
                bool(self.windowState() & Qt.WindowState.WindowMaximized) or self.isMaximized()
            )
            self._schedule_ui_state_save()

    def _save_ui_state(self):
        self._ui_save_timer.stop()
        self._capture_live_sidebar_sizes()
        is_max = bool(self.windowState() & Qt.WindowState.WindowMaximized) or self.isMaximized()
        self._saved_maximized = is_max
        if not is_max and not self.isFullScreen() and not self.isMinimized():
            sz = self.size()
            if sz.width() >= 400 and sz.height() >= 300:
                self._last_normal_size = QSize(sz.width(), sz.height())

        for c in range(len(TrackTableModel.COLUMNS)):
            if not self.table.isColumnHidden(c) and self.table.columnWidth(c) > 0:
                self._table_col_widths[c] = self.table.columnWidth(c)
        for c in range(len(CratePanel.COLUMNS)):
            if not self.crate_panel.tree.isColumnHidden(c) and self.crate_panel.tree.columnWidth(c) > 0:
                self._crate_col_widths[c] = self.crate_panel.tree.columnWidth(c)

        t_hidden = ",".join(
            str(c) for c in range(len(TrackTableModel.COLUMNS)) if self.table.isColumnHidden(c)
        )
        c_hidden = ",".join(
            str(c) for c in range(len(CratePanel.COLUMNS)) if self.crate_panel.tree.isColumnHidden(c)
        )

        self.settings.setValue("window_geometry", self.saveGeometry())
        self.settings.setValue("window_maximized", self._saved_maximized)
        self.settings.setValue("window_normal_width", self._last_normal_size.width())
        self.settings.setValue("window_normal_height", self._last_normal_size.height())
        self.settings.setValue("sidebar_width", self._last_sidebar_width)
        self.settings.setValue("sidebar_artwork_height", self._last_artwork_height)
        self.settings.setValue("sidebar_crate_height", self._last_crate_height)
        self.settings.setValue("table_header_state_v2", self.table.horizontalHeader().saveState())
        self.settings.setValue("table_header_col_count", len(TrackTableModel.COLUMNS))
        self.settings.setValue("table_col_widths_v2", self._encode_width_map(self._table_col_widths))
        self.settings.setValue("table_hidden_cols_v2", t_hidden)
        self.settings.setValue(
            "crate_header_state_v2", self.crate_panel.tree.header().saveState()
        )
        self.settings.setValue("crate_col_widths_v2", self._encode_width_map(self._crate_col_widths))
        self.settings.setValue("crate_hidden_cols_v2", c_hidden)
        self.settings.setValue("artwork_visible", self._artwork_visible)
        self.settings.setValue("crate_visible", self.toggle_crate_btn.isChecked())
        self.settings.setValue(
            "crate_allow_duplicates", self.crate_panel.allow_duplicates()
        )
        self.settings.sync()

    def closeEvent(self, event: QCloseEvent):
        if self.settings.value("organize_remind_on_exit", True, type=bool):
            pending_tracks = self._live_pending_path_sync_tracks()
            if pending_tracks:
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Icon.Warning)
                box.setWindowTitle("Paths Out of Sync with Tag → File")
                box.setText(
                    f"{len(pending_tracks)} edited track(s) no longer match your "
                    "Tag → File folder/filename pattern."
                )
                box.setInformativeText(
                    "Run Tag → File now to keep your folders and filenames in sync with the updated tags?"
                )
                dont_ask_chk = QCheckBox("Don't remind me on exit")
                box.setCheckBox(dont_ask_chk)
                review_btn = box.addButton(
                    "Review && Tag → File...", QMessageBox.ButtonRole.AcceptRole
                )
                close_btn = box.addButton(
                    "Close Anyway", QMessageBox.ButtonRole.DestructiveRole
                )
                cancel_btn = box.addButton(QMessageBox.StandardButton.Cancel)
                box.setDefaultButton(review_btn)
                box.exec()
                clicked = box.clickedButton()
                if dont_ask_chk.isChecked() and clicked is not cancel_btn:
                    self.settings.setValue("organize_remind_on_exit", False)
                    self.ttf_remind_exit_act.blockSignals(True)
                    self.ttf_remind_exit_act.setChecked(False)
                    self.ttf_remind_exit_act.blockSignals(False)
                if clicked is review_btn:
                    event.ignore()
                    QTimer.singleShot(0, self.open_tag_to_file_for_out_of_sync)
                    return
                if clicked is not close_btn:
                    event.ignore()
                    return

        write_workers = [
            w
            for w in (
                self.trash_worker,
                self.meta_worker,
                self.organize_worker,
                self._undo_organize_worker,
                self._undo_copy_worker,
                self._undo_meta_worker,
            )
            if w is not None and w.isRunning()
        ]
        if write_workers:
            ans = QMessageBox.question(
                self,
                "Operation in Progress",
                "A file or tag write operation is still running.\n\n"
                "Cancel it and wait for it to finish cleanly before closing?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return

        self._pending_undo_ops.clear()
        self._save_ui_state()
        self.player_bar.shutdown()
        for worker in (
            self.scan_worker,
            self.drop_worker,
            self.trash_worker,
            self.meta_worker,
            self.organize_worker,
            self._undo_organize_worker,
            self._undo_copy_worker,
            self._undo_meta_worker,
        ):
            if worker is not None and worker.isRunning():
                if hasattr(worker, "cancel"):
                    worker.cancel()
                if not worker.wait(10000):
                    worker.setParent(None)
                    worker.finished.connect(worker.deleteLater)
        super().closeEvent(event)

    # --- Header Column Visibility Menu ---

    def _toggle_table_column(
        self,
        col_idx: int,
        visible: bool,
        insert_after_col: Optional[int] = None,
    ):
        self.table.setColumnHidden(col_idx, not visible)
        if visible:
            if (
                insert_after_col is not None
                and insert_after_col >= 0
                and insert_after_col != col_idx
            ):
                header = self.table.horizontalHeader()
                anchor_vis = header.visualIndex(insert_after_col)
                cur_vis = header.visualIndex(col_idx)
                if anchor_vis >= 0 and cur_vis >= 0:
                    target_vis = anchor_vis + 1 if cur_vis > anchor_vis else anchor_vis
                    if cur_vis != target_vis:
                        header.moveSection(cur_vis, target_vis)
            saved_w = self._table_col_widths.get(
                col_idx, self._default_table_widths.get(col_idx, 100)
            )
            if self.table.columnWidth(col_idx) <= 0 and saved_w > 0:
                self.table.setColumnWidth(col_idx, saved_w)
        self._schedule_ui_state_save()

    def _show_header_menu(self, pos):
        menu = QMenu(self)
        header = self.table.horizontalHeader()
        clicked_col = header.logicalIndexAt(pos)
        for col_idx, name in enumerate(TrackTableModel.COLUMNS):
            act = QAction(name, menu)
            act.setCheckable(True)
            act.setChecked(not self.table.isColumnHidden(col_idx))
            if col_idx == 1:
                act.setEnabled(False)
            act.toggled.connect(
                lambda checked, c=col_idx, anchor=clicked_col: self._toggle_table_column(
                    c, checked, insert_after_col=anchor if checked else None
                )
            )
            menu.addAction(act)
        menu.exec(header.mapToGlobal(pos))

    # --- Folder & Scanning ---

    def choose_folder(self):
        current_text = self.folder_edit.text().strip()
        start_dir = current_text if current_text and Path(current_text).expanduser().is_dir() else (
            self.library_root or str(Path.home())
        )
        folder = QFileDialog.getExistingDirectory(
            self, "Select Music Folder", start_dir
        )
        if folder:
            self.library_root = folder
            self.folder_edit.setText(folder)
            self.settings.setValue("last_folder", folder)
            self.apply_filters()
            if self.model.rowCount() > 0:
                self.statusBar().showMessage(
                    "Library folder updated. Click 'Scan' to load songs from it.", 3500
                )
            else:
                self.stats_label.setText("Folder ready. Click 'Scan' to load songs.")

    def _reset_dynamic_combos(self):
        if hasattr(self, "_stale_combo_items"):
            self._stale_combo_items.clear()
        for combo in (self.language_combo, self.genre_combo, self.format_combo):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("ALL")
            combo.blockSignals(False)

    def start_scan(self):
        typed = self.folder_edit.text().strip()
        resolved_str = str(Path(typed).expanduser()) if typed else ""
        if not resolved_str or not Path(resolved_str).is_dir():
            QMessageBox.information(
                self,
                "Valid Folder Required",
                "Please enter or choose an existing music folder before scanning.",
            )
            return

        if (self.scan_worker and self.scan_worker.isRunning()) or (
            self.drop_worker and self.drop_worker.isRunning()
        ):
            return
        if self._is_undo_worker_busy():
            self.statusBar().showMessage("Wait for the current file/tag operation to finish before scanning.", 3500)
            return

        new_root = Path(resolved_str).resolve()
        if self._last_scanned_root is not None and self._last_scanned_root != new_root:
            self.model.clear_session_edits()
            self._pending_path_sync.clear()
            self._inferred_sync_pattern = None
            self._refresh_tag_to_file_sync_badge()
            if self._isolate_field:
                self._isolate_field = ""
                self._isolate_value = ""
                self._isolate_display = ""
                self._update_isolate_banner()
        self._last_scanned_root = new_root

        if resolved_str != self.library_root:
            self.model.set_tracks([])
            self._reset_dynamic_combos()
        self.library_root = resolved_str
        self.folder_edit.setText(resolved_str)
        self.settings.setValue("last_folder", resolved_str)

        self.scan_btn.setVisible(False)
        self.cancel_scan_btn.setVisible(True)
        self.clear_scan_btn.setVisible(False)
        self.scan_progress.setRange(0, 0)
        self.scan_progress.setVisible(True)
        self.stats_label.setText("Counting audio files...")

        self.scan_worker = ScanWorker(self.library_root)
        self.scan_worker.progress.connect(self._on_scan_progress)
        self.scan_worker.finished_scan.connect(self.on_scan_finished)
        self.scan_worker.error.connect(self.on_scan_error)
        self.scan_worker.start()

    def _on_scan_progress(self, current: int, total: int, filename: str):
        if self.scan_progress.maximum() != total:
            self.scan_progress.setRange(0, max(1, total))
        self.scan_progress.setValue(current)
        self.stats_label.setText(f"Scanning ({current}/{total}): {filename}")

    def cancel_scan(self):
        if self.scan_worker and self.scan_worker.isRunning():
            self.scan_worker.cancel()
            self.stats_label.setText("Cancelling scan...")
        if self.drop_worker and self.drop_worker.isRunning():
            self.drop_worker.cancel()
            self.stats_label.setText("Cancelling drop scan...")

    def _populate_tag_combo(
        self,
        combo: QComboBox,
        values: list[str],
        include_untagged: bool = True,
        preserve_active: bool = True,
    ):
        prev = combo.currentText()
        stale_map: dict[QComboBox, str] = getattr(self, "_stale_combo_items", {})
        if not hasattr(self, "_stale_combo_items"):
            self._stale_combo_items = stale_map
        stale_map.pop(combo, None)

        items = list(values)
        if (
            preserve_active
            and prev
            and prev not in ("ALL", UNTAGGED_FILTER)
            and prev not in items
        ):
            items.append(prev)
            items.sort(key=str.lower)
            stale_map[combo] = prev

        combo.blockSignals(True)
        combo.clear()
        combo.addItem("ALL")
        if include_untagged:
            combo.addItem(UNTAGGED_FILTER)
        combo.addItems(items)
        idx = combo.findText(prev)
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)

    def _prune_stale_combo_items(self):
        stale_map: dict[QComboBox, str] = getattr(self, "_stale_combo_items", {})
        if not stale_map:
            return
        for combo, stale_val in list(stale_map.items()):
            if combo.currentText() != stale_val:
                combo.blockSignals(True)
                idx = combo.findText(stale_val)
                if idx >= 0:
                    combo.removeItem(idx)
                combo.blockSignals(False)
                stale_map.pop(combo, None)

    def _refresh_filter_combos_from_model(self, preserve_active: bool = True):
        tracks = self.model.all_tracks()
        formats = sorted({t.fmt for t in tracks if t.fmt})
        genres = sorted(
            {tok for t in tracks for tok in _split_tag_tokens(t.genre)},
            key=str.lower,
        )
        languages = sorted(
            {tok for t in tracks for tok in _split_tag_tokens(t.language)},
            key=str.lower,
        )
        self._populate_tag_combo(
            self.format_combo, formats, include_untagged=False, preserve_active=preserve_active
        )
        self._populate_tag_combo(
            self.genre_combo, genres, include_untagged=True, preserve_active=preserve_active
        )
        self._populate_tag_combo(
            self.language_combo, languages, include_untagged=True, preserve_active=preserve_active
        )

    def on_scan_finished(self, tracks: list[Track]):
        worker = self.scan_worker
        self.scan_worker = None
        was_cancelled = bool(getattr(worker, "was_cancelled", False))
        if worker is not None:
            worker.wait(3000)
            worker.deleteLater()
        self.cancel_scan_btn.setVisible(False)
        self.scan_progress.setVisible(False)
        self.scan_btn.setVisible(True)
        self.clear_scan_btn.setVisible(True)
        if was_cancelled and self.model.all_tracks():
            self._open_spotify_after_scan = False
            self.update_stats()
            self.statusBar().showMessage("Scan cancelled (kept previous track list).", 3000)
            return
        self._selection_order.clear()
        self.model.set_tracks(tracks)
        self._refresh_filter_combos_from_model(preserve_active=False)
        self.apply_filters()
        self.table.scrollToTop()
        self._refresh_artwork_panel()
        if self._open_spotify_after_scan:
            self._open_spotify_after_scan = False
            if tracks:
                QTimer.singleShot(0, self.import_spotify_into_crate)

    def on_scan_error(self, message: str):
        worker = self.scan_worker
        self.scan_worker = None
        if worker is not None:
            worker.wait(3000)
            worker.deleteLater()
        self._open_spotify_after_scan = False
        self.cancel_scan_btn.setVisible(False)
        self.scan_progress.setVisible(False)
        self.scan_btn.setVisible(True)
        self.clear_scan_btn.setVisible(True)
        QMessageBox.critical(self, "Scan Error", message)

    def _candidate_local_base_dir(self) -> Optional[Path]:
        if self.library_root:
            p = Path(self.library_root)
            if p.is_dir():
                return p
        txt = self.folder_edit.text().strip()
        if txt:
            p = Path(txt).expanduser()
            if p.is_dir():
                return p
        return None

    def _load_playlist_with_foreign_notice(
        self, pl_path: Path
    ) -> Optional[tuple[list[Track], int, int]]:
        """Loads a playlist standalone; if foreign paths were remapped against a local base folder, notifies the user."""
        all_tracks = self.model.active_tracks()
        lib_root = Path(self.library_root) if self.library_root else None
        base_dir = self._candidate_local_base_dir()
        user_picked_folder = False

        while True:
            res_info: dict = {}
            loaded, disk_n, offline_n = load_playlist_tracks_standalone(
                pl_path,
                library_tracks=all_tracks,
                library_root=lib_root,
                fallback_base_dir=base_dir,
                resolution_info=res_info,
            )
            remapped_n = int(res_info.get("remapped_count", 0))
            resolved_base = str(res_info.get("base_dir", "") or "")
            foreign_pref = str(res_info.get("foreign_prefix", "") or "")
            if remapped_n <= 0 or not resolved_base:
                if not user_picked_folder or base_dir is None:
                    return loaded, disk_n, offline_n
                resolved_base = str(base_dir.resolve())

            msg = (
                f"Playlist <b>{html.escape(pl_path.name)}</b> contains external/foreign paths.<br><br>"
                f"Resolved <b>{remapped_n}</b> song(s) from local base folder:<br>"
                f"<b style='color:#935dc9; font-size:13px;'>{html.escape(resolved_base)}</b>"
            )
            if foreign_pref:
                msg += f"<br><br>Playlist prefix: <code>{html.escape(foreign_pref)}</code>"
            if offline_n:
                msg += f"<br>Unresolved entries: <b>{offline_n}</b>"

            box = QMessageBox(self)
            box.setIcon(
                QMessageBox.Icon.Warning
                if remapped_n <= 0
                else QMessageBox.Icon.Information
            )
            box.setWindowTitle("Foreign Playlist Paths Resolved")
            box.setTextFormat(Qt.TextFormat.RichText)
            box.setText(msg)
            ok_btn = box.addButton("Continue", QMessageBox.ButtonRole.AcceptRole)
            choose_btn = box.addButton(
                "Choose Different Folder...", QMessageBox.ButtonRole.ActionRole
            )
            cancel_btn = box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(choose_btn if remapped_n <= 0 else ok_btn)
            box.exec()

            clicked = box.clickedButton()
            if clicked == choose_btn:
                picked = QFileDialog.getExistingDirectory(
                    self, "Choose Local Music Base Folder", resolved_base
                )
                if picked and Path(picked).is_dir():
                    base_dir = Path(picked)
                    user_picked_folder = True
                    continue
                continue
            if clicked != ok_btn:
                return None
            return loaded, disk_n, offline_n

    def on_files_dropped_to_table(self, paths: list[Path]):
        if (self.scan_worker and self.scan_worker.isRunning()) or (
            self.drop_worker and self.drop_worker.isRunning()
        ):
            QMessageBox.information(
                self, "Scan in Progress", "Wait for the current scan to finish before dropping files."
            )
            return
        if self._is_undo_worker_busy():
            self.statusBar().showMessage("Wait for the current file/tag operation to finish before dropping files.", 3500)
            return

        lib_root = Path(self.library_root) if self.library_root else None
        pl_paths = [p for p in paths if p.is_file() and p.suffix.lower() in {".m3u", ".m3u8"}]
        media_paths = [p for p in paths if p not in pl_paths]

        pl_tracks: list[Track] = []
        for pl_p in pl_paths:
            try:
                res = self._load_playlist_with_foreign_notice(pl_p)
                if res is None:
                    continue
                loaded, _, _ = res
                # Only append real on-disk audio files into the main table
                pl_tracks.extend(t for t in loaded if Path(t.abs_path).is_file())
            except Exception as exc:
                self.statusBar().showMessage(f"Could not read {pl_p.name}: {exc}", 4000)

        if not media_paths:
            if pl_tracks:
                self._finish_drop_append(pl_tracks)
            return

        self._pending_drop_pl_tracks = pl_tracks
        self.scan_btn.setVisible(False)
        self.clear_scan_btn.setVisible(False)
        self.cancel_scan_btn.setVisible(True)
        self.scan_progress.setVisible(True)
        self.scan_progress.setRange(0, 0)
        self.stats_label.setText("Reading dropped files...")

        self.drop_worker = DropScanWorker(media_paths, library_root=lib_root)
        self.drop_worker.progress.connect(self._on_scan_progress)
        self.drop_worker.finished_scan.connect(self._on_drop_scan_finished)
        self.drop_worker.error.connect(self._on_drop_scan_error)
        self.drop_worker.start()

    def _finish_drop_append(self, tracks: list[Track]):
        before = list(self.model.all_tracks())
        before_trashed = set(self.model._trashed_paths)
        added, skipped = self.model.append_tracks(tracks)
        if added > 0:
            self._record_undo(
                MainListSnapshotAction(
                    label=f"Drop {added} track(s) into main list",
                    before=before,
                    after=list(self.model.all_tracks()),
                    before_trashed=before_trashed,
                    after_trashed=set(self.model._trashed_paths),
                )
            )
            self.activateWindow()
            self.table.setFocus()
        self._refresh_filter_combos_from_model()
        self.apply_filters()
        self._refresh_artwork_panel()
        if added == 0 and skipped == 0:
            self.statusBar().showMessage("No supported audio files found in dropped items.", 3500)
        else:
            msg = f"Added {added} dropped track(s)"
            if skipped:
                msg += f" ({skipped} already in list)"
            self.statusBar().showMessage(msg, 4000)

    def _on_drop_scan_finished(self, tracks: list[Track]):
        worker = self.drop_worker
        self.drop_worker = None
        was_cancelled = bool(getattr(worker, "was_cancelled", False))
        if worker is not None:
            worker.wait(3000)
            worker.deleteLater()
        self.cancel_scan_btn.setVisible(False)
        self.scan_progress.setVisible(False)
        self.scan_btn.setVisible(True)
        self.clear_scan_btn.setVisible(True)
        extra = getattr(self, "_pending_drop_pl_tracks", [])
        self._pending_drop_pl_tracks = []
        if was_cancelled:
            self.update_stats()
            self.statusBar().showMessage("Drop scan cancelled.", 3000)
            return
        self._finish_drop_append(extra + tracks)

    def _on_drop_scan_error(self, message: str):
        worker = self.drop_worker
        self.drop_worker = None
        if worker is not None:
            worker.wait(3000)
            worker.deleteLater()
        self.cancel_scan_btn.setVisible(False)
        self.scan_progress.setVisible(False)
        self.scan_btn.setVisible(True)
        self.clear_scan_btn.setVisible(True)
        self._pending_drop_pl_tracks = []
        QMessageBox.critical(self, "Drop Scan Error", message)

    # --- Filtering & Decade Controls ---

    def _schedule_filter_apply(self):
        self._filter_timer.start()

    def _on_toggle_more_filters(self, checked: bool):
        for w in self._more_filter_widgets:
            w.setVisible(checked)
        self._update_more_filters_button_label()

    def _count_active_more_filters(self) -> int:
        active = 0
        for edit in (
            self.title_edit,
            self.composer_edit,
            self.comment_edit,
            self.path_edit,
            self.bitrate_min_edit,
            self.bitrate_max_edit,
            self.dur_min_edit,
            self.dur_max_edit,
        ):
            if edit.text().strip():
                active += 1
        for combo in (self.audio_spec_combo, self.audit_combo):
            if combo.currentIndex() > 0:
                active += 1
        return active

    def _update_more_filters_button_label(self):
        arrow = "▾" if self.more_filters_btn.isChecked() else "▸"
        n_active = self._count_active_more_filters()
        if n_active > 0:
            self.more_filters_btn.setText(f"More Filters ({n_active} active) {arrow}")
        else:
            self.more_filters_btn.setText(f"More Filters {arrow}")

    def _on_decade_toggled(self, y_from: int, y_to: int, checked: bool):
        if checked:
            self.set_year_range(y_from, y_to)
        else:
            self.year_from_edit.blockSignals(True)
            self.year_to_edit.blockSignals(True)
            self.year_from_edit.clear()
            self.year_to_edit.clear()
            self.year_from_edit.blockSignals(False)
            self.year_to_edit.blockSignals(False)
            self._sync_decade_buttons()
            self.apply_filters()

    def _sync_decade_buttons(self):
        yf = int(self.year_from_edit.text()) if self.year_from_edit.text().isdigit() else None
        yt = int(self.year_to_edit.text()) if self.year_to_edit.text().isdigit() else None
        for btn, a, b in self._decade_buttons:
            btn.blockSignals(True)
            btn.setChecked(yf == a and yt == b)
            btn.blockSignals(False)

    def set_year_range(self, y_from: int, y_to: int):
        self.year_from_edit.blockSignals(True)
        self.year_to_edit.blockSignals(True)
        self.year_from_edit.setText(str(y_from))
        self.year_to_edit.setText(str(y_to))
        self.year_from_edit.blockSignals(False)
        self.year_to_edit.blockSignals(False)
        self._sync_decade_buttons()
        self.apply_filters()

    def clear_filters_and_close_more(self):
        """Clears all filters/search/isolation and collapses More Filters if open (Ctrl+Shift+Q)."""
        self.clear_filters()
        if self.more_filters_btn.isChecked():
            self.more_filters_btn.setChecked(False)

    def clear_filters(self):
        for edit in (
            self.search_edit,
            self.artist_edit,
            self.album_edit,
            self.year_from_edit,
            self.year_to_edit,
            self.title_edit,
            self.composer_edit,
            self.comment_edit,
            self.path_edit,
            self.bitrate_min_edit,
            self.bitrate_max_edit,
            self.dur_min_edit,
            self.dur_max_edit,
        ):
            edit.blockSignals(True)
            edit.clear()
            edit.blockSignals(False)

        for combo in (
            self.language_combo,
            self.genre_combo,
            self.format_combo,
            self.audio_spec_combo,
            self.audit_combo,
        ):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)

        self._sync_decade_buttons()
        self._prune_stale_combo_items()
        self._isolate_field = ""
        self._isolate_value = ""
        self._isolate_display = ""
        self._update_isolate_banner()
        self.apply_filters()

    def apply_filters(self):
        self._filter_timer.stop()
        self._prune_stale_combo_items()
        y_from = int(self.year_from_edit.text()) if self.year_from_edit.text().isdigit() else None
        y_to = int(self.year_to_edit.text()) if self.year_to_edit.text().isdigit() else None
        br_min = (
            int(self.bitrate_min_edit.text())
            if self.bitrate_min_edit.text().isdigit()
            else None
        )
        br_max = (
            int(self.bitrate_max_edit.text())
            if self.bitrate_max_edit.text().isdigit()
            else None
        )
        dur_min = parse_duration_input(self.dur_min_edit.text())
        dur_max = parse_duration_input(self.dur_max_edit.text())

        criteria = FilterCriteria(
            general=self.search_edit.text().strip(),
            artist=self.artist_edit.text().strip(),
            album=self.album_edit.text().strip(),
            title=self.title_edit.text().strip(),
            composer=self.composer_edit.text().strip(),
            comment=self.comment_edit.text().strip(),
            path_sub=self.path_edit.text().strip(),
            genre=self.genre_combo.currentText(),
            language=self.language_combo.currentText(),
            fmt=self.format_combo.currentText(),
            year_from=y_from,
            year_to=y_to,
            audio_spec=self.audio_spec_combo.currentText(),
            bitrate_min=br_min,
            bitrate_max=br_max,
            dur_min=dur_min,
            dur_max=dur_max,
            audit=self.audit_combo.currentText(),
            isolate_field=self._isolate_field,
            isolate_value=self._isolate_value,
        )
        org_pattern = self.settings.value("organize_pattern", "", type=str).strip()
        org_base = resolve_effective_organize_base(
            self.settings.value("organize_base_dir", "", type=str).strip(),
            self.library_root,
        )
        self.proxy.set_organize_context(org_base, org_pattern)
        criteria_changed = criteria != self.proxy.criteria
        self.proxy.set_criteria(criteria)
        if criteria_changed:
            self.table.scrollToTop()
            if criteria.audit == "Path Out of Sync (Tag → File)" and not org_pattern:
                self.statusBar().showMessage(
                    "Set a naming pattern in Tag → File (Ctrl+Shift+T) first to audit mismatched paths.",
                    4500,
                )
        self._update_refresh_filters_button()
        self._update_more_filters_button_label()
        self._update_active_filters_label(criteria)
        self.update_stats()

    def _update_active_filters_label(self, criteria: FilterCriteria):
        parts: list[str] = []
        if criteria.general:
            parts.append(f'Search: "{criteria.general}"')
        if criteria.artist:
            parts.append(f"Artist: {criteria.artist}")
        if criteria.album:
            parts.append(f"Album: {criteria.album}")
        if criteria.genre and criteria.genre.upper() != "ALL":
            parts.append(f"Genre: {criteria.genre}")
        if criteria.language and criteria.language.upper() != "ALL":
            parts.append(f"Language: {criteria.language}")
        if criteria.fmt and criteria.fmt.upper() != "ALL":
            parts.append(f"Format: {criteria.fmt}")
        if criteria.year_from is not None and criteria.year_to is not None:
            parts.append(f"Year: {criteria.year_from}–{criteria.year_to}")
        elif criteria.year_from is not None:
            parts.append(f"Year: ≥{criteria.year_from}")
        elif criteria.year_to is not None:
            parts.append(f"Year: ≤{criteria.year_to}")
        if criteria.title:
            parts.append(f"Title: {criteria.title}")
        if criteria.path_sub:
            parts.append(f"Folder: {criteria.path_sub}")
        if criteria.composer:
            parts.append(f"Composer: {criteria.composer}")
        if criteria.comment:
            parts.append(f"Comment: {criteria.comment}")
        if criteria.audio_spec and criteria.audio_spec.upper() != "ALL":
            parts.append(f"Quality: {criteria.audio_spec}")
        if criteria.bitrate_min is not None and criteria.bitrate_max is not None:
            parts.append(f"Bitrate: {criteria.bitrate_min}–{criteria.bitrate_max}k")
        elif criteria.bitrate_min is not None:
            parts.append(f"Bitrate: ≥{criteria.bitrate_min}k")
        elif criteria.bitrate_max is not None:
            parts.append(f"Bitrate: ≤{criteria.bitrate_max}k")
        if criteria.dur_min is not None or criteria.dur_max is not None:
            d_min = self.dur_min_edit.text().strip()
            d_max = self.dur_max_edit.text().strip()
            if criteria.dur_min is not None and criteria.dur_max is not None:
                parts.append(f"Length: {d_min}–{d_max}")
            elif criteria.dur_min is not None:
                parts.append(f"Length: ≥{d_min}")
            elif criteria.dur_max is not None:
                parts.append(f"Length: ≤{d_max}")
        if criteria.audit and criteria.audit.upper() != "ALL":
            parts.append(f"Audit: {criteria.audit}")
        if criteria.isolate_field:
            iso = self._isolate_display or criteria.isolate_value or criteria.isolate_field
            parts.append(f"Isolated: {iso}")

        if parts:
            prefix = "Active filter: " if len(parts) == 1 else "Active filters: "
            summary = prefix + " <> ".join(parts)
        else:
            summary = ""
        self.active_filters_label.set_full_text(summary)
        self._active_filters_sep.setVisible(bool(summary))

    @staticmethod
    def _isolate_spec_for_column(col: int, track: Track) -> Optional[tuple[str, str, str, str]]:
        """Returns (isolate_field, raw_value, label, display_value) for a main-table column, or None."""
        if col == 1:
            return ("title", track.title.strip(), "Title", track.title.strip() or "<Empty>")
        if col == 2:
            return ("artist", track.artist.strip(), "Artist", track.artist.strip() or "<Empty>")
        if col == 3:
            return ("album", track.album.strip(), "Album", track.album.strip() or "<Empty>")
        if col == 4:
            return ("genre", track.genre.strip(), "Genre", track.genre.strip() or "<Empty>")
        if col == 5:
            return ("language", track.language.strip(), "Language", track.language.strip() or "<Empty>")
        if col == 6:
            val = str(track.year) if track.year is not None else ""
            return ("year", val, "Year", val or "<Empty>")
        if col == 7:
            return ("fmt", track.fmt, "Format", track.fmt)
        if col == 11:
            return ("composer", track.composer.strip(), "Composer", track.composer.strip() or "<Empty>")
        if col == 12:
            disp = f"{track.sample_rate / 1000:.1f} kHz" if track.sample_rate else "<Unknown>"
            return ("sample_rate", str(track.sample_rate), "Sample Rate", disp)
        if col == 13:
            return ("comment", track.comment.strip(), "Comment", track.comment.strip() or "<Empty>")
        if col == 14:
            return (
                "album_artist",
                track.album_artist.strip(),
                "Album Artist",
                track.album_artist.strip() or "<Empty>",
            )
        if col == 16:
            return ("has_cover", "1" if track.has_cover else "0", "Cover", "Has Cover" if track.has_cover else "No Cover")
        if col == 17:
            parent = Path(track.abs_path).parent
            return (
                "folder",
                str(parent).replace("\\", "/").lower(),
                "Folder",
                parent.name or str(parent),
            )
        if col == 22:
            disp = f"{track.bit_depth}-bit" if track.bit_depth > 1 else ("DSD" if track.bit_depth == 1 else "<Unknown>")
            return ("bit_depth", str(track.bit_depth), "Bit Depth", disp)
        return None

    def _update_isolate_banner(self):
        banner = getattr(self, "isolate_banner", None)
        if banner is None:
            return
        if self._isolate_field:
            self.isolate_banner_lbl.setText(
                f"<b>Isolated:</b> {html.escape(self._isolate_display)}"
            )
            banner.setVisible(True)
        else:
            self.isolate_banner_lbl.clear()
            banner.setVisible(False)

    def isolate_by_index(self, proxy_idx: QModelIndex) -> bool:
        """Isolates tracks matching the column & value at `proxy_idx` without altering other filters."""
        if not proxy_idx.isValid():
            return False
        track = self._track_from_proxy_index(proxy_idx)
        if track is None:
            return False
        spec = self._isolate_spec_for_column(proxy_idx.column(), track)
        if spec is None:
            self.statusBar().showMessage("This column cannot be isolated.", 2500)
            return False
        field_key, raw_val, col_lbl, disp_val = spec
        self._isolate_field = field_key
        self._isolate_value = raw_val
        self._isolate_display = f'{col_lbl} = "{disp_val}"'
        self._update_isolate_banner()
        self.apply_filters()
        self.statusBar().showMessage(
            f'Isolated {col_lbl}: "{disp_val}" ({self.proxy.rowCount()} songs) — Ctrl+Shift+I to clear',
            3500,
        )
        return True

    def isolate_current_cell(self) -> bool:
        """Isolates based on the currently active cell in the main table (Ctrl+I)."""
        return self.isolate_by_index(self.table.currentIndex())

    def clear_isolation(self) -> bool:
        """Clears active column isolation (Ctrl+Shift+I) while preserving search & other filters."""
        if not self._isolate_field:
            return False
        cur_trk = self.current_or_first_selected_track()
        self._isolate_field = ""
        self._isolate_value = ""
        self._isolate_display = ""
        self._update_isolate_banner()
        self.apply_filters()
        if cur_trk is not None:
            src_row = self.model.row_for_path(cur_trk.abs_path)
            if src_row is not None:
                p_idx = self.proxy.mapFromSource(self.model.index(src_row, 1))
                if p_idx.isValid():
                    self.table.scrollTo(p_idx, QAbstractItemView.ScrollHint.PositionAtCenter)
        self.statusBar().showMessage("Isolation cleared.", 2500)
        return True

    def refresh_filters(self):
        """Re-apply current filters and unpin edited rows so fixed items drop out cleanly."""
        self.apply_filters()

    def _update_refresh_filters_button(self):
        btn = getattr(self, "refresh_filters_btn", None)
        if btn is None:
            return
        n = self.proxy.pinned_count()
        btn.setEnabled(n > 0)
        if n > 0:
            noun = "song" if n == 1 else "songs"
            btn.setToolTip(
                f"Refresh Filters (Ctrl+R) — re-apply current filters ({n} edited {noun} kept visible)"
            )
        else:
            btn.setToolTip("Refresh Filters (Ctrl+R) — no edited rows pinned")

    def _pin_edited_tracks_if_filtered(self, updated_pairs: list[tuple[str, Track]]):
        if not updated_pairs:
            return
        self.proxy.pin_visible_paths([old_p for old_p, _ in updated_pairs])
        self._update_refresh_filters_button()

    # --- Selection & Stats ---

    def _update_selection_order(self, selected, deselected):
        self._mark_active_list("table")
        sel_model = self.table.selectionModel()
        if sel_model is None or not sel_model.hasSelection():
            self._selection_order.clear()
            return

        desel_rows = {idx.row() for idx in deselected.indexes()}
        if desel_rows:
            desel_paths: set[str] = set()
            for r in desel_rows:
                trk = self._track_from_proxy_index(self.proxy.index(r, 0))
                if trk is not None:
                    desel_paths.add(trk.abs_path)
            if desel_paths:
                self._selection_order = [
                    p for p in self._selection_order if p not in desel_paths
                ]

        sel_rows = sorted({idx.row() for idx in selected.indexes()})
        if sel_rows:
            seen = set(self._selection_order)
            for r in sel_rows:
                trk = self._track_from_proxy_index(self.proxy.index(r, 0))
                if trk is not None and trk.abs_path not in seen:
                    self._selection_order.append(trk.abs_path)
                    seen.add(trk.abs_path)

    def selected_tracks_in_selection_order(self, include_trashed: bool = False) -> list[Track]:
        """Returns selected tracks in the chronological order they were selected (Ctrl+Click sequence)."""
        visual = self.selected_tracks(include_trashed=include_trashed)
        if len(visual) <= 1 or not self._selection_order:
            return visual
        by_path = {t.abs_path: t for t in visual}
        ordered: list[Track] = []
        for p in self._selection_order:
            trk = by_path.pop(p, None)
            if trk is not None:
                ordered.append(trk)
        if by_path:
            for t in visual:
                if t.abs_path in by_path:
                    ordered.append(by_path.pop(t.abs_path))
        return ordered

    def selected_tracks(self, include_trashed: bool = False) -> list[Track]:
        rows = sorted({idx.row() for idx in self.table.selectionModel().selectedRows()})
        tracks: list[Track] = []
        for proxy_row in rows:
            src_index = self.proxy.mapToSource(self.proxy.index(proxy_row, 0))
            track = self.model.track_at(src_index.row())
            if track is not None:
                if not include_trashed and self.model.is_trashed(track.abs_path):
                    continue
                tracks.append(track)
        return tracks

    def current_or_first_selected_track(self) -> Optional[Track]:
        cur = self._track_from_proxy_index(self.table.currentIndex())
        if cur is not None:
            return cur
        sel = self.selected_tracks(include_trashed=True)
        return sel[0] if sel else None

    def update_stats(self):
        total = self.model.rowCount()
        shown = self.proxy.rowCount()
        sel = self.selected_tracks()
        trashed_n = self.model.trashed_count()
        trashed_part = f"  |  Trashed: {trashed_n} (rescan to clear)" if trashed_n else ""
        if sel:
            sel_size = sum(t.size for t in sel)
            sel_dur = format_total_duration(sum(t.duration for t in sel))
            self.stats_label.setText(
                f"Showing {shown} of {total} songs{trashed_part}  |  "
                f"Selected: {len(sel)} ({sel_dur} · {format_size(sel_size)})"
            )
        else:
            self.stats_label.setText(f"Showing {shown} of {total} songs{trashed_part}")
        if self._pending_path_sync:
            self._refresh_tag_to_file_sync_badge()

    def _track_from_proxy_index(self, proxy_index: QModelIndex) -> Optional[Track]:
        if not proxy_index.isValid():
            return None
        src_index = self.proxy.mapToSource(proxy_index)
        return self.model.track_at(src_index.row())

    # --- Built-in Audio Preview & External Player ---

    def _release_player_if_affected(self, target_tracks: list[Track]):
        cur = self.player_bar.current_track
        if cur is None:
            return
        affected = {t.abs_path for t in target_tracks}
        if cur.abs_path in affected:
            self.player_bar.stop_and_hide()

    def preview_proxy_index(self, proxy_index: QModelIndex):
        track = self._track_from_proxy_index(proxy_index)
        if track:
            self._last_active_list = "table"
            self._play_track_in_preview(track)

    def _play_track_in_preview(self, track: Track):
        if self.model.is_trashed(track.abs_path):
            self.statusBar().showMessage(
                "Cannot play: song was moved to Trash (click Scan to refresh).", 3000
            )
            return
        self.player_bar.play_track(track)
        QTimer.singleShot(0, self._sync_track_label_alignment)

    def _on_space_pressed(self):
        self._last_active_list = "table"
        cur_track = self.current_or_first_selected_track()
        if self.player_bar.current_track is not None:
            if cur_track and cur_track.abs_path != self.player_bar.current_track.abs_path:
                self._play_track_in_preview(cur_track)
            else:
                self.player_bar.toggle_play_pause()
        elif cur_track is not None:
            self._play_track_in_preview(cur_track)

    def _on_crate_space_pressed(self):
        if not self.crate_panel.isVisible():
            return
        self._last_active_list = "crate"
        cur_track = self._selected_crate_track()
        if self.player_bar.current_track is not None:
            if cur_track and cur_track.abs_path != self.player_bar.current_track.abs_path:
                self._play_crate_track_in_preview(cur_track)
            else:
                self.player_bar.toggle_play_pause()
        elif cur_track is not None:
            self._play_crate_track_in_preview(cur_track)

    def _mark_active_list(self, which: str):
        self._last_active_list = which

    def _play_crate_track_in_preview(self, track: Track):
        self._last_active_list = "crate"
        self._play_track_in_preview(track)

    def _selected_crate_track(self) -> Optional[Track]:
        cur = self.crate_panel.tree.currentItem()
        if cur is not None and cur.isSelected():
            item = cur
        else:
            sel = self.crate_panel.tree.selectedItems()
            item = sel[0] if sel else cur
        if item is None:
            return None
        trk = item.data(0, Qt.ItemDataRole.UserRole)
        return trk if isinstance(trk, Track) else None

    def _on_crate_show_in_main_list_requested(self, payload):
        if not payload:
            self.statusBar().showMessage("Select a song in The Crate first.", 3000)
            return
        self.show_tracks_in_main_list(payload, primary_track=self._selected_crate_track())

    def show_selected_crate_track_in_main_list(self):
        if not self.crate_panel.isVisible():
            return
        tracks = self.crate_panel.selected_tracks()
        if not tracks:
            self.statusBar().showMessage("Select a song in The Crate first.", 3000)
            return
        self.show_tracks_in_main_list(tracks, primary_track=self._selected_crate_track())

    def _is_crate_focused(self) -> bool:
        if not self.crate_panel.isVisible():
            return False
        fw = QApplication.focusWidget()
        return fw is not None and (fw is self.crate_panel or self.crate_panel.isAncestorOf(fw))

    def focus_main_list(self):
        """Focuses the Main List (Alt+1)."""
        self.table.setFocus()
        self._mark_active_list("table")
        self._refresh_artwork_panel()

    def focus_crate(self):
        """Focuses The Crate if it is open (Alt+2)."""
        if not self.crate_panel.isVisible():
            return
        self.crate_panel.tree.setFocus()
        self._mark_active_list("crate")
        self._refresh_artwork_panel()

    def _scroll_to_selected_crate_track(self, step: int = 1) -> bool:
        """Scrolls to / cycles through selected songs in The Crate without altering selection."""
        tree = self.crate_panel.tree
        sel_rows = sorted(
            {tree.indexOfTopLevelItem(it) for it in tree.selectedItems()}
        )
        sel_rows = [r for r in sel_rows if r >= 0]
        if not sel_rows:
            return False

        cur_item = tree.currentItem()
        cur_row = tree.indexOfTopLevelItem(cur_item) if cur_item is not None else -1

        if cur_row in sel_rows:
            pos = sel_rows.index(cur_row)
            vp_rect = tree.viewport().rect()
            row_rect = tree.visualItemRect(tree.topLevelItem(cur_row))
            in_view = row_rect.isValid() and vp_rect.intersects(row_rect)
            if in_view and len(sel_rows) > 1:
                pos = (pos + (1 if step >= 0 else -1)) % len(sel_rows)
        else:
            pos = 0 if step >= 0 else len(sel_rows) - 1

        target_row = sel_rows[pos]
        target_item = tree.topLevelItem(target_row)
        if target_item is None:
            return False

        tree.setCurrentItem(target_item, 1, QItemSelectionModel.SelectionFlag.NoUpdate)
        tree.scrollToItem(target_item, QAbstractItemView.ScrollHint.PositionAtCenter)
        tree.setFocus()
        self._mark_active_list("crate")
        self._refresh_artwork_panel()

        trk = target_item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(trk, Track) and len(sel_rows) > 1:
            disp = f"{trk.artist} — {trk.title}" if trk.artist else trk.title
            self.statusBar().showMessage(
                f"Crate selected {pos + 1} / {len(sel_rows)}: {disp}", 3000
            )
        return True

    def scroll_to_selected_track(self, step: int = 1) -> bool:
        """Scrolls to / cycles through selected songs in the focused list (Main list or Crate) without altering selection (Alt+S / Alt+Shift+S)."""
        if self._is_crate_focused():
            return self._scroll_to_selected_crate_track(step)

        sel_model = self.table.selectionModel()
        if sel_model is None:
            return False
        selected_rows = sorted({idx.row() for idx in sel_model.selectedRows()})
        if not selected_rows:
            return False

        cur_idx = self.table.currentIndex()
        cur_col = cur_idx.column() if cur_idx.isValid() else 1
        cur_row = cur_idx.row() if cur_idx.isValid() else -1

        if cur_row in selected_rows:
            pos = selected_rows.index(cur_row)
            # If the active selected row is scrolled out of view, jump to it first; otherwise cycle.
            vp_rect = self.table.viewport().rect()
            row_rect = self.table.visualRect(self.proxy.index(cur_row, cur_col))
            in_view = row_rect.isValid() and vp_rect.intersects(row_rect)
            if in_view and len(selected_rows) > 1:
                pos = (pos + (1 if step >= 0 else -1)) % len(selected_rows)
        else:
            pos = 0 if step >= 0 else len(selected_rows) - 1

        target_row = selected_rows[pos]
        target_idx = self.proxy.index(target_row, cur_col)
        if not target_idx.isValid():
            return False

        sel_model.setCurrentIndex(target_idx, QItemSelectionModel.SelectionFlag.NoUpdate)
        self.table.scrollTo(target_idx, QAbstractItemView.ScrollHint.PositionAtCenter)
        self.table.setFocus()
        self._mark_active_list("table")
        self._refresh_artwork_panel()

        trk = self._track_from_proxy_index(target_idx)
        if trk is not None and len(selected_rows) > 1:
            disp = f"{trk.artist} — {trk.title}" if trk.artist else trk.title
            self.statusBar().showMessage(
                f"Selected {pos + 1} / {len(selected_rows)}: {disp}", 3000
            )
        return True

    def show_track_in_main_list(self, track: Track) -> bool:
        """Selects and scrolls to `track` in the main table, clearing active filters if needed."""
        if track is None:
            return False
        return self.show_tracks_in_main_list([track], primary_track=track)

    def show_tracks_in_main_list(
        self,
        tracks,
        primary_track: Optional[Track] = None,
    ) -> bool:
        """Selects one or more tracks in the main table, clearing active filters if any matched track is hidden."""
        if tracks is None:
            return False
        raw_tracks = [tracks] if isinstance(tracks, Track) else list(tracks)
        unique_tracks: list[Track] = []
        seen_keys: set[str] = set()
        for t in raw_tracks:
            if not isinstance(t, Track):
                continue
            key = t.abs_path.replace("\\", "/").lower() if os.name == "nt" else t.abs_path
            if key in seen_keys:
                continue
            seen_keys.add(key)
            unique_tracks.append(t)

        if not unique_tracks:
            return False

        exact_to_row: dict[str, int] = {}
        norm_to_row: dict[str, int] = {}
        for r in range(self.model.rowCount()):
            cand = self.model.track_at(r)
            if cand is None or self.model.is_trashed(cand.abs_path):
                continue
            if cand.abs_path not in exact_to_row:
                exact_to_row[cand.abs_path] = r
            key = cand.abs_path.replace("\\", "/").lower()
            if key not in norm_to_row:
                norm_to_row[key] = r

        matched: list[tuple[Track, int]] = []
        seen_rows: set[int] = set()
        for t in unique_tracks:
            src_row = exact_to_row.get(t.abs_path)
            if src_row is None:
                src_row = norm_to_row.get(t.abs_path.replace("\\", "/").lower())
            if src_row is not None and src_row not in seen_rows:
                seen_rows.add(src_row)
                matched.append((t, src_row))

        if not matched:
            if len(unique_tracks) == 1:
                t0 = unique_tracks[0]
                self.statusBar().showMessage(
                    f"Not in current main list (scan its folder first): {t0.title or Path(t0.abs_path).name}",
                    4000,
                )
            else:
                self.statusBar().showMessage(
                    f"None of the {len(unique_tracks)} selected Crate songs are in the current main list (scan their folder first).",
                    4000,
                )
            return False

        cleared_filters = False
        if any(
            not self.proxy.mapFromSource(self.model.index(src_row, 1)).isValid()
            for _t, src_row in matched
        ):
            self.clear_filters()
            cleared_filters = True

        visible_matched: list[tuple[Track, QModelIndex]] = []
        for t, src_row in matched:
            proxy_idx = self.proxy.mapFromSource(self.model.index(src_row, 1))
            if proxy_idx.isValid():
                visible_matched.append((t, proxy_idx))

        if not visible_matched:
            t0 = unique_tracks[0]
            self.statusBar().showMessage(
                f"Could not locate in main list: {t0.title or Path(t0.abs_path).name}",
                3500,
            )
            return False

        focus_proxy_idx = visible_matched[0][1]
        if isinstance(primary_track, Track):
            primary_exact = primary_track.abs_path
            primary_key = primary_exact.replace("\\", "/").lower()
            for t, p_idx in visible_matched:
                if t.abs_path == primary_exact:
                    focus_proxy_idx = p_idx
                    break
            else:
                for t, p_idx in visible_matched:
                    if t.abs_path.replace("\\", "/").lower() == primary_key:
                        focus_proxy_idx = p_idx
                        break

        sel_model = self.table.selectionModel()
        if sel_model is not None:
            selection = QItemSelection()
            last_col = max(0, self.model.columnCount() - 1)
            for _t, p_idx in visible_matched:
                row = p_idx.row()
                selection.select(
                    self.proxy.index(row, 0),
                    self.proxy.index(row, last_col),
                )
            sel_model.select(
                selection,
                QItemSelectionModel.SelectionFlag.ClearAndSelect
                | QItemSelectionModel.SelectionFlag.Rows,
            )
            sel_model.setCurrentIndex(
                focus_proxy_idx,
                QItemSelectionModel.SelectionFlag.NoUpdate,
            )

        self.table.scrollTo(focus_proxy_idx, QAbstractItemView.ScrollHint.PositionAtCenter)
        self.table.setFocus()
        self._mark_active_list("table")
        self._refresh_artwork_panel()

        suffix = " (filters cleared)" if cleared_filters else ""
        if len(unique_tracks) == 1:
            t0 = visible_matched[0][0]
            disp = f"{t0.artist} — {t0.title}" if t0.artist else t0.title
            self.statusBar().showMessage(f"Shown in main list: {disp}{suffix}", 3500)
        else:
            found_n = len(visible_matched)
            total_n = len(unique_tracks)
            missing_n = total_n - found_n
            if missing_n > 0:
                self.statusBar().showMessage(
                    f"Selected {found_n} of {total_n} songs in main list ({missing_n} not in current list){suffix}",
                    4000,
                )
            else:
                self.statusBar().showMessage(
                    f"Selected {found_n} songs in main list{suffix}",
                    3500,
                )
        return True

    def _active_list_track(self) -> tuple[Optional[Track], str]:
        """Returns (track, source_list) for the active list, with fallback if Crate is hidden/empty."""
        crate_open = self.crate_panel.isVisible() and self.crate_panel.count() > 0
        if self._last_active_list == "crate" and crate_open:
            trk = self._selected_crate_track()
            if trk is not None:
                return trk, "crate"
        tbl_trk = self.current_or_first_selected_track()
        if tbl_trk is not None:
            return tbl_trk, "table"
        if crate_open:
            trk = self._selected_crate_track()
            if trk is not None:
                return trk, "crate"
        return None, self._last_active_list

    def _play_selected_from_active_list(self):
        if self.player_bar.is_playing():
            self.player_bar.toggle_play_pause()
            return

        active_trk, source = self._active_list_track()
        cur_loaded = self.player_bar.current_track
        if cur_loaded is not None and (
            active_trk is None or active_trk.abs_path == cur_loaded.abs_path
        ):
            self.player_bar.toggle_play_pause()
            return

        if active_trk is not None:
            if source == "crate":
                self._play_crate_track_in_preview(active_trk)
            else:
                self._last_active_list = "table"
                self._play_track_in_preview(active_trk)

    def _step_preview_track(self, delta: int):
        cur_playing = self.player_bar.current_track
        if cur_playing is None:
            return

        if self._last_active_list == "crate" and self.crate_panel.isVisible() and self.crate_panel.count() > 0:
            crate_tracks = self.crate_panel.tracks()
            n = len(crate_tracks)
            if n == 0:
                return
            start_row = 0
            cur_item = self.crate_panel.tree.currentItem()
            cur_idx = (
                self.crate_panel.tree.indexOfTopLevelItem(cur_item)
                if cur_item is not None
                else -1
            )
            if 0 <= cur_idx < n and crate_tracks[cur_idx].abs_path == cur_playing.abs_path:
                start_row = (cur_idx + delta) % n
            else:
                for idx, trk in enumerate(crate_tracks):
                    if trk.abs_path == cur_playing.abs_path:
                        start_row = (idx + delta) % n
                        break
            step = 1 if delta >= 0 else -1
            for offset in range(n):
                cand_row = (start_row + offset * step) % n
                cand_trk = crate_tracks[cand_row]
                if not self.model.is_trashed(cand_trk.abs_path):
                    item = self.crate_panel.tree.topLevelItem(cand_row)
                    if item is not None:
                        self.crate_panel.tree.setCurrentItem(item)
                        self.crate_panel.tree.scrollToItem(item)
                    self._play_crate_track_in_preview(cand_trk)
                    return
            return

        row_count = self.proxy.rowCount()
        if row_count == 0:
            return
        start_row = 0
        for r in range(row_count):
            trk = self._track_from_proxy_index(self.proxy.index(r, 0))
            if trk and trk.abs_path == cur_playing.abs_path:
                start_row = (r + delta) % row_count
                break

        step = 1 if delta >= 0 else -1
        for offset in range(row_count):
            cand_row = (start_row + offset * step) % row_count
            cand_idx = self.proxy.index(cand_row, 0)
            cand_trk = self._track_from_proxy_index(cand_idx)
            if cand_trk and not self.model.is_trashed(cand_trk.abs_path):
                self.table.selectRow(cand_row)
                self.table.scrollTo(cand_idx)
                self.preview_proxy_index(cand_idx)
                return

    def open_in_external_app(self, track: Track):
        QDesktopServices.openUrl(QUrl.fromLocalFile(track.abs_path))

    def open_current_containing_folder(self):
        trk, _src = self._active_list_track()
        if trk is None:
            self.statusBar().showMessage("Select a song first to open its folder.", 2500)
            return
        self.open_containing_folder(trk)

    def open_containing_folder(self, track: Track):
        if not reveal_file_in_file_manager(track.abs_path):
            QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(Path(track.abs_path).parent))
            )

    # --- Web Release Date Lookup & Clipboard Helpers ---

    def _active_google_template(self) -> str:
        tpl = self.settings.value(
            "google_search_template", DEFAULT_GOOGLE_SEARCH_TEMPLATE, type=str
        ).strip()
        return tpl or DEFAULT_GOOGLE_SEARCH_TEMPLATE

    def _saved_google_presets(self) -> list[str]:
        raw = self.settings.value("google_search_presets", None)
        presets: list[str] = []
        if isinstance(raw, list):
            presets = [str(p).strip() for p in raw if str(p).strip()]
        elif isinstance(raw, str) and raw.strip():
            presets = [raw.strip()]
        if not presets:
            presets = list(DEFAULT_GOOGLE_SEARCH_PRESETS)
        active = self._active_google_template()
        if active not in presets:
            presets.insert(0, active)
        return presets

    def lookup_track_on_web(
        self,
        track: Track,
        provider: str = "google",
        custom_template: Optional[str] = None,
    ):
        tpl = (
            custom_template
            if custom_template is not None
            else (self._active_google_template() if provider == "google" else None)
        )
        url = build_web_lookup_url(track, provider, custom_template=tpl)
        QDesktopServices.openUrl(url)
        if provider == "google":
            q = build_custom_google_query(track, tpl)
            self.statusBar().showMessage(f'Opened Google search: "{q}"', 3500)
        else:
            self.statusBar().showMessage(
                f"Opened {provider.title()} search for: {build_artist_album_text(track)}", 3000
            )

    def lookup_current_on_web(
        self,
        provider: str = "google",
        custom_template: Optional[str] = None,
    ):
        track = self.current_or_first_selected_track()
        if track is None:
            QMessageBox.information(
                self, "No Song Selected", "Select a song first to search on the web."
            )
            return
        self.lookup_track_on_web(track, provider, custom_template=custom_template)

    def open_google_search_customizer(self, track: Optional[Track] = None):
        target = track if isinstance(track, Track) else self.current_or_first_selected_track()
        dlg = GoogleSearchDialog(
            settings=self.settings,
            sample_track=target,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.chosen_action in {"search_and_save", "search_once"} and target is not None:
                self.lookup_track_on_web(
                    target, "google", custom_template=dlg.chosen_template
                )
            elif dlg.chosen_action == "save_only":
                self.statusBar().showMessage(
                    f"Saved Google Search template: {dlg.chosen_template}", 3500
                )

    def copy_current_cell(self):
        idx = self.table.currentIndex()
        if not idx.isValid():
            return
        text = self.proxy.data(idx, Qt.ItemDataRole.DisplayRole)
        if text is not None:
            self._copy_text(str(text))

    def copy_current_artist_album(self):
        track = self.current_or_first_selected_track()
        if track is not None:
            self._copy_text(build_artist_album_text(track))

    def _copy_text(self, text: str):
        QApplication.clipboard().setText(text)
        self.statusBar().showMessage(f"Copied: {text}", 2500)

    def _quick_filter_combo(self, combo: QComboBox, value: str):
        if not value.strip():
            idx = combo.findText(UNTAGGED_FILTER)
        else:
            first_token = _split_tag_tokens(value)[0]
            idx = combo.findText(first_token)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    # --- Context Menu ---

    def show_context_menu(self, pos):
        idx = self.table.indexAt(pos)
        track = self._track_from_proxy_index(idx)
        if not track:
            return

        col_name = TrackTableModel.COLUMNS[idx.column()]
        cell_text = str(self.proxy.data(idx, Qt.ItemDataRole.DisplayRole) or "")
        artist_album = build_artist_album_text(track)
        active_google_tpl = self._active_google_template()
        google_query = build_custom_google_query(track, active_google_tpl)
        is_trashed = self.model.is_trashed(track.abs_path)

        menu = QMenu(self)

        # 1. Cell Actions (contextual to clicked cell)
        has_cell_group = False
        ctx_field_key = TrackTableModel.COLUMN_TO_TAG_FIELD.get(idx.column())
        if idx.column() in TrackTableModel.COLUMN_TO_TAG_FIELD and not is_trashed:
            edit_cell_act = QAction(f"Edit {col_name}...\tF2", self)
            edit_cell_act.setIcon(
                ui_icon("document-edit", QStyle.StandardPixmap.SP_FileDialogDetailedView)
            )
            edit_cell_act.triggered.connect(lambda: self.table.edit(idx))
            menu.addAction(edit_cell_act)
            has_cell_group = True

            clipboard = QApplication.clipboard()
            clip_txt = (clipboard.text() if clipboard is not None else "").strip()
            if clip_txt and not self._clipboard_has_image():
                short_clip = re.sub(r"[\r\n]+", " ", clip_txt)
                short_clip = short_clip if len(short_clip) <= 28 else short_clip[:25] + "..."
                safe_clip = short_clip.replace("&", "&&")
                paste_cell_act = QAction(f'Paste "{safe_clip}" into {col_name}\tCtrl+V', self)
                paste_cell_act.setIcon(
                    ui_icon("edit-paste", QStyle.StandardPixmap.SP_FileDialogContentsView)
                )
                paste_cell_act.triggered.connect(
                    lambda _chk=False, pidx=idx: self.paste_text_into_current_tag_cell(pidx)
                )
                menu.addAction(paste_cell_act)

        iso_spec = self._isolate_spec_for_column(idx.column(), track)
        if iso_spec is not None:
            _fk, _rv, iso_lbl, iso_disp = iso_spec
            short_iso = iso_disp if len(iso_disp) <= 32 else iso_disp[:29] + "..."
            iso_act = QAction(
                f'Isolate {iso_lbl}: "{short_iso.replace("&", "&&")}"\tCtrl+I', self
            )
            iso_act.setIcon(ui_icon("view-filter", QStyle.StandardPixmap.SP_FileDialogListView))
            iso_act.triggered.connect(lambda _chk=False, pidx=idx: self.isolate_by_index(pidx))
            menu.addAction(iso_act)
            has_cell_group = True
        if self._isolate_field:
            clear_iso_act = QAction("Clear Isolation\tCtrl+Shift+I", self)
            clear_iso_act.setIcon(make_clear_list_icon())
            clear_iso_act.triggered.connect(self.clear_isolation)
            menu.addAction(clear_iso_act)
            has_cell_group = True
        if has_cell_group:
            menu.addSeparator()

        # 2. Play & Crate
        ext_play_act = QAction("Play in External Music App", self)
        ext_play_act.setIcon(ui_icon("media-playback-start", QStyle.StandardPixmap.SP_MediaPlay))
        ext_play_act.triggered.connect(lambda: self.open_in_external_app(track))
        menu.addAction(ext_play_act)

        add_crate_act = QAction("Add Selected to Crate\tCtrl+D", self)
        add_crate_act.setIcon(ui_icon("list-add", QStyle.StandardPixmap.SP_ArrowRight))
        add_crate_act.triggered.connect(self.add_selected_to_crate)
        menu.addAction(add_crate_act)

        # 3. Tagging & Metadata
        if not is_trashed:
            menu.addSeparator()
            all_tags_ctx = QAction("Properties && All Tags...\tAlt+Enter", self)
            all_tags_ctx.setIcon(
                ui_icon("document-edit", QStyle.StandardPixmap.SP_FileDialogDetailedView)
            )
            all_tags_ctx.triggered.connect(
                lambda: self.open_all_tags_dialog(track, initial_tab="properties")
            )
            menu.addAction(all_tags_ctx)

            autotag_menu = menu.addMenu("Auto-Tag Online")
            autotag_menu.setIcon(ui_icon("edit-find", QStyle.StandardPixmap.SP_BrowserReload))
            if ctx_field_key and ctx_field_key != "comment":
                autotag_col_act = QAction(f"Auto-Tag {col_name} Only...\tCtrl+L", self)
                autotag_col_act.triggered.connect(
                    lambda _chk=False, fk=ctx_field_key: self.open_tag_lookup_dialog(focus_field=fk)
                )
                autotag_menu.addAction(autotag_col_act)
            autotag_all_act = QAction("Auto-Tag All Fields && Cover...\tCtrl+Shift+L", self)
            autotag_all_act.triggered.connect(lambda: self.open_tag_lookup_dialog())
            autotag_menu.addAction(autotag_all_act)
            autotag_menu.addSeparator()
            for fk, flabel in TAG_LOOKUP_FIELDS:
                f_act = QAction(f"Auto-Tag {flabel}...", self)
                f_act.triggered.connect(
                    lambda _chk=False, _fk=fk: self.open_tag_lookup_dialog(focus_field=_fk)
                )
                autotag_menu.addAction(f_act)
            cover_lookup_act = QAction("Fetch Cover Art Online...", self)
            cover_lookup_act.triggered.connect(
                lambda: self.open_tag_lookup_dialog(focus_field="cover_art")
            )
            autotag_menu.addAction(cover_lookup_act)
            autotag_menu.addSeparator()
            rules_ctx_act = QAction("Auto-Tagger Rules && Gemini...", self)
            rules_ctx_act.triggered.connect(self.open_tag_lookup_rules_dialog)
            autotag_menu.addAction(rules_ctx_act)

            art_menu = menu.addMenu("Cover Artwork")
            art_menu.setIcon(ui_icon("insert-image", QStyle.StandardPixmap.SP_DialogOpenButton))
            set_art_act = QAction("Set / Replace Cover Artwork...", self)
            set_art_act.setIcon(ui_icon("insert-image", QStyle.StandardPixmap.SP_DialogOpenButton))
            set_art_act.triggered.connect(self.prompt_and_set_artwork)
            art_menu.addAction(set_art_act)

            paste_art_act = QAction("Paste Cover Artwork", self)
            paste_art_act.setIcon(
                ui_icon("edit-paste", QStyle.StandardPixmap.SP_FileDialogContentsView)
            )
            paste_art_act.triggered.connect(self.paste_artwork_from_clipboard)
            art_menu.addAction(paste_art_act)

            fetch_art_ctx = QAction("Fetch Cover Art Online...", self)
            fetch_art_ctx.setIcon(ui_icon("edit-find", QStyle.StandardPixmap.SP_BrowserReload))
            fetch_art_ctx.triggered.connect(
                lambda: self.open_tag_lookup_dialog(focus_field="cover_art")
            )
            art_menu.addAction(fetch_art_ctx)

            if track.has_cover or any(t.has_cover for t in self.selected_tracks()):
                rem_art_act = QAction("Remove Cover Artwork...", self)
                rem_art_act.setIcon(
                    ui_icon("edit-delete", QStyle.StandardPixmap.SP_DialogDiscardButton)
                )
                rem_art_act.triggered.connect(self.remove_selected_artwork)
                art_menu.addAction(rem_art_act)

            rg_ctx = QAction("ReplayGain Scanner...\tCtrl+Shift+R", self)
            rg_ctx.setIcon(
                ui_icon("audio-volume-high", QStyle.StandardPixmap.SP_MediaVolume)
            )
            rg_ctx.triggered.connect(self.open_replaygain_dialog)
            menu.addAction(rg_ctx)

            qual_ctx = QAction("Audio Quality Check / Spectrogram...\tCtrl+Shift+H", self)
            qual_ctx.setIcon(
                ui_icon("view-statistics", QStyle.StandardPixmap.SP_ComputerIcon)
            )
            qual_ctx.triggered.connect(lambda: self.open_audio_quality_dialog())
            menu.addAction(qual_ctx)

        menu.addSeparator()

        # 4. Copy, Browser Search & Files
        copy_menu = menu.addMenu("Copy")
        copy_menu.setIcon(ui_icon("edit-copy", QStyle.StandardPixmap.SP_DirLinkIcon))
        copy_cell_act = QAction(
            f'Copy {col_name} ("{cell_text[:32].replace("&", "&&")}")\tCtrl+C', self
        )
        copy_cell_act.triggered.connect(lambda: self._copy_text(cell_text))
        copy_menu.addAction(copy_cell_act)

        copy_aa_act = QAction(
            f'Copy Artist - Album ("{artist_album[:34].replace("&", "&&")}")\tCtrl+Shift+C', self
        )
        copy_aa_act.triggered.connect(lambda: self._copy_text(artist_album))
        copy_menu.addAction(copy_aa_act)

        artist_title = f"{track.artist} - {track.title}" if track.artist else track.title
        copy_at_act = QAction("Copy Artist - Title", self)
        copy_at_act.triggered.connect(lambda: self._copy_text(artist_title))
        copy_menu.addAction(copy_at_act)

        copy_rq_act = QAction("Copy Google Search Query", self)
        copy_rq_act.triggered.connect(lambda: self._copy_text(google_query))
        copy_menu.addAction(copy_rq_act)

        copy_path_act = QAction("Copy Full File Path", self)
        copy_path_act.triggered.connect(lambda: self._copy_text(track.abs_path))
        copy_menu.addAction(copy_path_act)

        web_menu = menu.addMenu("Open in Browser")
        web_menu.setIcon(ui_icon("internet-web-browser", QStyle.StandardPixmap.SP_DriveNetIcon))
        short_q = google_query if len(google_query) <= 44 else google_query[:41] + "..."
        safe_q = short_q.replace("&", "&&")
        google_act = QAction(f'Google: "{safe_q}"\tCtrl+G', self)
        google_act.setIcon(ui_icon("edit-find", QStyle.StandardPixmap.SP_FileDialogContentsView))
        google_act.triggered.connect(lambda: self.lookup_track_on_web(track, "google"))
        web_menu.addAction(google_act)

        customize_g_act = QAction("Customize Google Search...\tCtrl+Shift+G", self)
        customize_g_act.setIcon(
            ui_icon("document-edit", QStyle.StandardPixmap.SP_FileDialogDetailedView)
        )
        customize_g_act.triggered.connect(lambda: self.open_google_search_customizer(track))
        web_menu.addAction(customize_g_act)

        presets = self._saved_google_presets()
        if presets:
            web_menu.addSeparator()
            for preset in presets[:10]:
                pq = build_custom_google_query(track, preset)
                pq_short = pq if len(pq) <= 46 else pq[:43] + "..."
                p_act = QAction(f'Google: "{pq_short.replace("&", "&&")}"', self)
                p_act.setToolTip(preset)
                p_act.triggered.connect(
                    lambda _chk=False, t=track, tpl=preset: self.lookup_track_on_web(
                        t, "google", custom_template=tpl
                    )
                )
                web_menu.addAction(p_act)

        web_menu.addSeparator()
        mb_act = QAction("MusicBrainz (Web)", self)
        mb_act.triggered.connect(lambda: self.lookup_track_on_web(track, "musicbrainz"))
        web_menu.addAction(mb_act)

        discogs_act = QAction("Discogs (Web)", self)
        discogs_act.triggered.connect(lambda: self.lookup_track_on_web(track, "discogs"))
        web_menu.addAction(discogs_act)

        open_dir_act = QAction("Open Containing Folder\tCtrl+O", self)
        open_dir_act.setIcon(ui_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon))
        open_dir_act.triggered.connect(lambda: self.open_containing_folder(track))
        menu.addAction(open_dir_act)

        org_menu = menu.addMenu("Organize && Playlist")
        org_menu.setIcon(make_move_icon())
        ttf_quick_ctx = QAction("Tag → File (Quick)\tCtrl+T", self)
        ttf_quick_ctx.setIcon(make_move_icon())
        ttf_quick_ctx.triggered.connect(self.run_quick_tag_to_file)
        org_menu.addAction(ttf_quick_ctx)

        ttf_prev_ctx = QAction("Tag → File (Preview && Pattern)...\tCtrl+Shift+T", self)
        ttf_prev_ctx.setIcon(
            ui_icon("document-edit", QStyle.StandardPixmap.SP_FileDialogDetailedView)
        )
        ttf_prev_ctx.triggered.connect(lambda: self.open_tag_to_file_dialog())
        org_menu.addAction(ttf_prev_ctx)

        org_menu.addSeparator()
        copy_files_act = QAction("Copy Selected Files...", self)
        copy_files_act.setIcon(ui_icon("edit-copy", QStyle.StandardPixmap.SP_DirLinkIcon))
        copy_files_act.triggered.connect(lambda: self.open_transfer_dialog("copy"))
        org_menu.addAction(copy_files_act)

        move_files_act = QAction("Move Selected Files (Verified)...", self)
        move_files_act.setIcon(make_move_icon())
        move_files_act.triggered.connect(lambda: self.open_transfer_dialog("move"))
        org_menu.addAction(move_files_act)

        org_menu.addSeparator()
        create_pl_act = QAction("Create Playlist from Selected...", self)
        create_pl_act.setIcon(ui_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton))
        create_pl_act.triggered.connect(lambda: self.open_playlist_dialog("create"))
        org_menu.addAction(create_pl_act)

        update_pl_act = QAction("Update Existing Playlist with Selected...", self)
        update_pl_act.setIcon(ui_icon("view-refresh", QStyle.StandardPixmap.SP_BrowserReload))
        update_pl_act.triggered.connect(lambda: self.open_playlist_dialog("update"))
        org_menu.addAction(update_pl_act)

        menu.addSeparator()

        # 5. Remove & Trash
        remove_list_act = QAction("Remove from List\tDel", self)
        remove_list_act.setIcon(
            ui_icon("list-remove", QStyle.StandardPixmap.SP_DialogDiscardButton)
        )
        remove_list_act.triggered.connect(self.remove_selected_from_list)
        menu.addAction(remove_list_act)

        trash_files_act = QAction("Move to Trash...\tCtrl+Del", self)
        trash_files_act.setIcon(ui_icon("user-trash", QStyle.StandardPixmap.SP_TrashIcon))
        trash_files_act.triggered.connect(self.trash_selected_tracks)
        menu.addAction(trash_files_act)

        menu.exec(self.table.viewport().mapToGlobal(pos))

    # --- The Crate Operations ---

    # --- Sidebar Visibility, F2 Tag Editing & Cover Artwork Operations ---

    def _sync_right_sidebar_visibility(self):
        any_open = self._artwork_visible or self.toggle_crate_btn.isChecked()
        self.right_sidebar.setVisible(any_open)
        if any_open:
            self._apply_saved_sidebar_sizes()

    def set_artwork_panel_visible(self, visible: bool):
        visible = bool(visible)
        if self._artwork_visible == visible and self.artwork_panel.isVisible() == visible:
            return
        self._artwork_visible = visible
        self._on_toggle_artwork(visible)

    def toggle_artwork_panel(self):
        self.set_artwork_panel_visible(not self._artwork_visible)

    def _on_toggle_artwork(self, checked: bool):
        self._artwork_visible = bool(checked)
        if not checked:
            self._capture_live_sidebar_sizes()
        self.artwork_panel.setVisible(checked)
        self._sync_right_sidebar_visibility()
        if checked:
            self._refresh_artwork_panel()
            self.artwork_panel.setFocus(Qt.FocusReason.OtherFocusReason)
        self._schedule_ui_state_save()

    def _on_toggle_crate(self, checked: bool):
        if not checked:
            self._capture_live_sidebar_sizes()
        self.crate_panel.setVisible(checked)
        self._sync_right_sidebar_visibility()
        self._schedule_ui_state_save()

    def _on_table_selection_changed(self, *_args):
        self.update_stats()
        self._schedule_artwork_refresh()

    def _schedule_artwork_refresh(self):
        # The thumbnail is always visible, so refresh regardless of the sidebar toggle.
        self._artwork_timer.start()

    def _refresh_artwork_panel(self):
        sel = self.selected_tracks()
        cur = self._track_from_proxy_index(self.table.currentIndex())
        if cur is not None and self.model.is_trashed(cur.abs_path):
            cur = None

        target = cur or (sel[0] if sel else None)
        payload: Optional[ArtworkPayload] = None
        if target is not None and Path(target.abs_path).is_file():
            payload = extract_track_artwork(target.abs_path)  # single read for both views

        if payload is not None:
            self.artwork_thumb.set_cover_pixmap(
                QPixmap.fromImage(QImage.fromData(payload.data))
            )
        else:
            self.artwork_thumb.set_cover_pixmap(None, "No Artwork")

        if self._artwork_visible:
            self.artwork_panel.update_for_selection(
                sel, cur, payload=payload, payload_prefetched=True
            )

    def _tag_suggestions_for_column(self, col: int) -> list[str]:
        if col == 4:  # Genre
            return [
                self.genre_combo.itemText(i)
                for i in range(self.genre_combo.count())
                if self.genre_combo.itemText(i) not in {"ALL", UNTAGGED_FILTER}
            ]
        if col == 5:  # Language
            seen_lower: set[str] = set()
            merged: list[str] = []
            lib_langs = [
                self.language_combo.itemText(i)
                for i in range(self.language_combo.count())
                if self.language_combo.itemText(i) not in {"ALL", UNTAGGED_FILTER}
            ]
            for lang in (*KNOWN_LANGUAGES, *lib_langs):
                clean = lang.strip()
                if clean and clean.lower() not in seen_lower:
                    seen_lower.add(clean.lower())
                    merged.append(clean)
            return merged
        return []

    def _on_tag_edit_requested(
        self,
        source_row: int,
        col_label: str,
        field_name: str,
        new_value: str,
    ):
        target = self.model.track_at(source_row)
        if target is None or self.model.is_trashed(target.abs_path):
            return

        tracks_to_edit = [target]
        sel = self.selected_tracks()
        if (
            field_name in TrackTableModel.BATCHABLE_TAG_FIELDS
            and len(sel) > 1
            and any(t.abs_path == target.abs_path for t in sel)
        ):
            val_disp = f'"{html.escape(new_value)}"' if new_value else "(clear / empty)"
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle(f"Edit {col_label}")
            box.setText(
                f"You have <b>{len(sel)}</b> songs selected.\n\n"
                f"Apply <b>{html.escape(col_label)} = {val_disp}</b> to all {len(sel)} selected songs, "
                "or only the edited song?"
            )
            btn_all = box.addButton(
                f"Apply to All {len(sel)} Selected", QMessageBox.ButtonRole.AcceptRole
            )
            btn_one = box.addButton("Only This Song", QMessageBox.ButtonRole.YesRole)
            btn_cancel = box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(btn_all)
            box.exec()
            clicked = box.clickedButton()
            if clicked == btn_cancel:
                return
            if clicked == btn_all:
                tracks_to_edit = sel

        self._start_metadata_write(
            tracks=tracks_to_edit,
            label=f"Saving {col_label}",
            tag_changes={field_name: new_value},
        )

    def prompt_and_set_artwork(self):
        tracks = self.selected_tracks()
        if not tracks:
            cur = self.current_or_first_selected_track()
            if cur and not self.model.is_trashed(cur.abs_path):
                tracks = [cur]
        if not tracks:
            QMessageBox.information(self, "No Selection", "Select one or more songs first.")
            return

        start_dir = self.settings.value(
            "last_artwork_dir",
            str(Path(tracks[0].abs_path).parent),
            type=str,
        )
        img_str, _ = QFileDialog.getOpenFileName(
            self,
            "Select Cover Image",
            start_dir,
            "Images (*.jpg *.jpeg *.png *.webp *.bmp);;All Files (*)",
        )
        if not img_str:
            return
        img_path = Path(img_str)
        self.settings.setValue("last_artwork_dir", str(img_path.parent))
        self.set_artwork_from_path(img_path)

    def _apply_artwork_payload(self, payload: ArtworkPayload, source_label: str):
        tracks = self.selected_tracks()
        if not tracks:
            cur = self.current_or_first_selected_track()
            if cur and not self.model.is_trashed(cur.abs_path):
                tracks = [cur]
        if not tracks:
            return

        if len(tracks) > 1:
            ans = QMessageBox.question(
                self,
                "Embed Cover Artwork",
                f"Embed {html.escape(source_label)} ({payload.width}×{payload.height} {payload.format_label}) "
                f"into all <b>{len(tracks)}</b> selected songs?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        self._start_metadata_write(
            tracks=tracks,
            label="Embedding Cover Artwork",
            artwork_mode="set",
            artwork_payload=payload,
        )

    def set_artwork_from_path(self, img_path: Path):
        tracks = self.selected_tracks()
        if not tracks:
            cur = self.current_or_first_selected_track()
            if cur and not self.model.is_trashed(cur.abs_path):
                tracks = [cur]
        if not tracks:
            return

        try:
            payload = prepare_artwork_payload(img_path)
        except Exception as exc:
            QMessageBox.critical(self, "Invalid Image", str(exc))
            return

        self._apply_artwork_payload(payload, f"'{img_path.name}'")

    def paste_artwork_from_clipboard(self):
        tracks = self.selected_tracks()
        if not tracks:
            cur = self.current_or_first_selected_track()
            if cur and not self.model.is_trashed(cur.abs_path):
                tracks = [cur]
        if not tracks:
            QMessageBox.information(self, "No Selection", "Select one or more songs first.")
            return

        clipboard = QApplication.clipboard()
        mime_data = clipboard.mimeData() if clipboard is not None else None
        payload: Optional[ArtworkPayload] = None
        source_label = "clipboard image"

        try:
            # 1. Copied local image file URL (e.g. Ctrl+C in Dolphin)
            if mime_data is not None and mime_data.hasUrls():
                for url in mime_data.urls():
                    if url.isLocalFile():
                        p = Path(url.toLocalFile())
                        if p.is_file() and p.suffix.lower() in ArtworkPanel.SUPPORTED_IMAGE_EXTS:
                            payload = prepare_artwork_payload(p)
                            source_label = f"'{p.name}'"
                            break

            # 2. Raw JPEG / PNG bytes directly in clipboard MIME data
            if payload is None and mime_data is not None:
                for mime_fmt in ("image/jpeg", "image/png"):
                    if mime_data.hasFormat(mime_fmt):
                        raw = bytes(mime_data.data(mime_fmt))
                        if raw:
                            payload = prepare_artwork_payload_from_bytes(raw, source_name="clipboard")
                            break

            # 3. Decoded QImage from clipboard (screenshots, browser "Copy Image", etc.)
            if payload is None and clipboard is not None:
                img = clipboard.image()
                if not img.isNull():
                    payload = prepare_artwork_payload_from_image(img)
        except Exception as exc:
            QMessageBox.critical(self, "Invalid Clipboard Image", str(exc))
            return

        if payload is None:
            QMessageBox.information(
                self,
                "No Image in Clipboard",
                "The clipboard does not contain an image or image file.",
            )
            return

        self._apply_artwork_payload(payload, source_label)

    def remove_selected_artwork(self):
        tracks = self.selected_tracks()
        if not tracks:
            cur = self.current_or_first_selected_track()
            if cur and not self.model.is_trashed(cur.abs_path):
                tracks = [cur]
        if not tracks:
            QMessageBox.information(self, "No Selection", "Select one or more songs first.")
            return

        ans = QMessageBox.question(
            self,
            "Remove Cover Artwork",
            f"Remove embedded cover artwork from <b>{len(tracks)}</b> selected song(s)?\n\n"
            "(All text tags and audio data will remain untouched.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        self._start_metadata_write(
            tracks=tracks,
            label="Removing Cover Artwork",
            artwork_mode="remove",
        )

    def export_current_artwork(self):
        payload = self.artwork_panel.current_payload
        if payload is None:
            return
        ext = ".png" if payload.mime == "image/png" else ".jpg"
        cur = self.current_or_first_selected_track()
        default_dir = (
            str(Path(cur.abs_path).parent)
            if cur
            else self.settings.value("last_artwork_dir", str(Path.home()), type=str)
        )
        default_name = str(Path(default_dir) / f"cover{ext}")
        out_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export Cover Artwork",
            default_name,
            f"Image (*{ext});;All Files (*)",
        )
        if not out_str:
            return
        out_path = Path(out_str)
        try:
            out_path.write_bytes(payload.data)
            self.settings.setValue("last_artwork_dir", str(out_path.parent))
            self.statusBar().showMessage(f"Exported cover artwork to: {out_path}", 3500)
        except Exception as exc:
            QMessageBox.critical(self, "Export Error", f"Could not save image:\n{exc}")

    def open_folder_cleaner_dialog(self):
        if self._is_undo_worker_busy():
            self.statusBar().showMessage("Wait for the current background operation to finish first.", 3500)
            return
        initial_root = self.library_root or self.folder_edit.text().strip()
        dlg = FolderCleanerDialog(
            initial_root=initial_root,
            settings=self.settings,
            undo_cb=self.undo_last_action,
            redo_cb=self.redo_last_action,
            parent=self,
        )
        dlg.clean_committed.connect(self._on_folder_clean_committed)
        dlg.exec()

    def _on_folder_clean_committed(
        self,
        trashed_pairs: list,
        removed_empty_dirs: list,
        protected_roots: list,
    ):
        if not trashed_pairs and not removed_empty_dirs:
            return
        total = len(trashed_pairs) + len(removed_empty_dirs)
        self._record_undo(
            FolderCleanAction(
                label=f"Clean Folders ({total} item(s))",
                trashed_pairs=list(trashed_pairs),
                removed_empty_dirs=list(removed_empty_dirs),
                protected_roots=list(protected_roots),
            )
        )
        self.statusBar().showMessage(
            f"Cleaned {len(trashed_pairs)} trashed item(s) and "
            f"{len(removed_empty_dirs)} empty folder(s) (Ctrl+Z to undo).",
            4000,
        )

    def open_find_duplicates_dialog(self):
        if self._is_undo_worker_busy():
            self.statusBar().showMessage("Wait for the current background operation to finish first.", 3500)
            return
        all_active = self.model.active_tracks()
        if len(all_active) < 2:
            QMessageBox.information(
                self,
                "Not Enough Songs",
                "Scan a folder or drop at least 2 songs into Riffle before searching for duplicates.",
            )
            return
        filtered_active: list[Track] = []
        for r in range(self.proxy.rowCount()):
            src_row = self.proxy.mapToSource(self.proxy.index(r, 0)).row()
            t = self.model.track_at(src_row)
            if t is not None and not self.model.is_trashed(t.abs_path):
                filtered_active.append(t)

        lib_path = Path(self.library_root) if self.library_root else None
        dlg = FindDuplicatesDialog(
            all_tracks=all_active,
            filtered_tracks=filtered_active,
            settings=self.settings,
            library_root=lib_path,
            play_track_cb=self._play_track_in_preview,
            stop_player_cb=self.player_bar.stop_and_hide,
            release_player_cb=self._release_player_if_affected,
            undo_cb=self.undo_last_action,
            redo_cb=self.redo_last_action,
            player_bar=self.player_bar,
            parent=self,
        )
        dlg.tracks_trashed.connect(self._on_dups_trashed)
        dlg.tracks_removed_from_list.connect(self._on_dups_removed_from_list)
        self._active_dup_dlg = dlg
        try:
            dlg.exec()
        finally:
            self._active_dup_dlg = None

    def open_audio_quality_dialog(self, auto_start: Optional[bool] = None):
        if self._is_undo_worker_busy():
            self.statusBar().showMessage("Wait for the current background operation to finish first.", 3500)
            return
        all_active = [
            t for t in self.model.all_tracks() if not self.model.is_trashed(t.abs_path)
        ]
        if not all_active:
            QMessageBox.information(
                self,
                "No Songs Loaded",
                "Scan a folder or drop audio files into Riffle before running Audio Quality Check.",
            )
            return

        selected_active = [
            t for t in self.selected_tracks() if not self.model.is_trashed(t.abs_path)
        ]
        filtered_active: list[Track] = []
        for r in range(self.proxy.rowCount()):
            src_row = self.proxy.mapToSource(self.proxy.index(r, 0)).row()
            t = self.model.track_at(src_row)
            if t is not None and not self.model.is_trashed(t.abs_path):
                filtered_active.append(t)

        lib_path = Path(self.library_root) if self.library_root else None
        dlg = AudioQualityDialog(
            selected_tracks=selected_active,
            filtered_tracks=filtered_active,
            all_tracks=all_active,
            settings=self.settings,
            library_root=lib_path,
            play_track_cb=self._play_track_in_preview,
            stop_player_cb=self.player_bar.stop_and_hide,
            release_player_cb=self._release_player_if_affected,
            player_bar=self.player_bar,
            auto_start=auto_start,
            parent=self,
        )
        dlg.tracks_trashed.connect(self._on_quality_trashed)
        dlg.isolate_requested.connect(self._on_quality_isolate)
        dlg.add_to_crate_requested.connect(self._on_quality_add_to_crate)
        dlg.exec()

    def _on_quality_trashed(
        self,
        trashed_paths: list[str],
        trashed_pairs: Optional[list[tuple[str, str]]] = None,
        prune_empty: bool = False,
        protected_roots: Optional[list[str]] = None,
    ):
        if not trashed_paths:
            return
        removed = set(trashed_paths)
        crate_before = self.crate_panel.tracks()
        crate_affected = any(t.abs_path in removed for t in crate_before)
        self.proxy.unpin_paths(removed)
        self.model.mark_trashed_paths(removed)
        self.crate_panel.remove_by_paths(removed)
        self._update_refresh_filters_button()
        if trashed_pairs:
            self._record_undo(
                TrashFilesAction(
                    label=f"Move {len(trashed_pairs)} flagged track(s) to Trash",
                    trashed_pairs=list(trashed_pairs),
                    prune_empty=bool(prune_empty),
                    protected_roots=list(protected_roots or []),
                    crate_before=crate_before if crate_affected else None,
                )
            )
        self.table.viewport().update()
        self.update_stats()
        self._refresh_artwork_panel()
        self.statusBar().showMessage(
            f"Moved {len(trashed_paths)} track(s) to System Trash (Ctrl+Z to restore).",
            4000,
        )

    def _on_quality_isolate(self, paths: list[str]):
        if not paths:
            return
        self._isolate_field = "paths"
        self._isolate_value = "\n".join(sorted(set(paths)))
        self._isolate_display = f"Audio Quality ({len(set(paths))} track(s))"
        self._update_isolate_banner()
        self.apply_filters()
        self.statusBar().showMessage(
            f"Isolated {self.proxy.rowCount()} track(s) from Audio Quality Check — Ctrl+Shift+I to clear.",
            4000,
        )

    def _on_quality_add_to_crate(self, tracks: list[Track]):
        if not tracks:
            return
        added, skipped = self.crate_panel.add_tracks(tracks)
        msg = f"Added {added} track(s) to The Crate"
        if skipped:
            msg += f" ({skipped} already in Crate)"
        self.statusBar().showMessage(msg, 3500)

    def _on_dups_trashed(
        self,
        trashed_paths: list[str],
        trashed_pairs: Optional[list[tuple[str, str]]] = None,
        prune_empty: bool = False,
        protected_roots: Optional[list[str]] = None,
    ):
        if not trashed_paths:
            return
        removed = set(trashed_paths)
        crate_before = self.crate_panel.tracks()
        crate_affected = any(t.abs_path in removed for t in crate_before)
        self.proxy.unpin_paths(removed)
        self.model.mark_trashed_paths(removed)
        self.crate_panel.remove_by_paths(removed)
        self._update_refresh_filters_button()
        if trashed_pairs:
            self._record_undo(
                TrashFilesAction(
                    label=f"Move {len(trashed_pairs)} duplicate(s) to Trash",
                    trashed_pairs=list(trashed_pairs),
                    prune_empty=bool(prune_empty),
                    protected_roots=list(protected_roots or []),
                    crate_before=crate_before if crate_affected else None,
                )
            )
        self.table.viewport().update()
        self.update_stats()
        self._refresh_artwork_panel()
        self.statusBar().showMessage(
            f"Moved {len(trashed_paths)} duplicate file(s) to System Trash (Ctrl+Z to restore).",
            4000,
        )

    def _on_dups_removed_from_list(self, removed_paths: list[str]):
        if not removed_paths:
            return
        path_set = set(removed_paths)
        before = self.model.all_tracks()
        before_trashed = set(self.model._trashed_paths)
        after = [t for t in before if t.abs_path not in path_set]
        if len(after) == len(before):
            return
        self.proxy.unpin_paths(path_set)
        self.model.remove_by_paths(path_set)
        self._record_undo(
            MainListSnapshotAction(
                label=f"Remove {len(before) - len(after)} duplicate(s) from list",
                before=before,
                after=after,
                before_trashed=before_trashed,
                after_trashed=set(self.model._trashed_paths),
            )
        )
        self._update_refresh_filters_button()
        self._refresh_filter_combos_from_model()
        self.proxy.invalidate()
        self.update_stats()
        self._refresh_artwork_panel()
        self.statusBar().showMessage(
            f"Removed {len(before) - len(after)} song(s) from list (files untouched; Ctrl+Z to undo).",
            4000,
        )

    def open_replaygain_dialog(self):
        if self._is_undo_worker_busy():
            self.statusBar().showMessage("Wait for the current background operation to finish first.", 3500)
            return
        tracks = [t for t in self.selected_tracks() if not self.model.is_trashed(t.abs_path)]
        if not tracks:
            QMessageBox.information(
                self, "No Songs Selected", "Select one or more songs to scan for ReplayGain."
            )
            return
        if all(Path(t.abs_path).suffix.lower() in {".aac", ".dff"} for t in tracks):
            ext = Path(tracks[0].abs_path).suffix.lower()
            if ext == ".aac":
                msg = "Raw .aac files cannot store tags. Save or convert the file as .m4a to store ReplayGain."
            else:
                msg = f"{ext.upper()} files are read-only and do not support ReplayGain tag editing."
            QMessageBox.information(self, "Read-Only Format", msg)
            return

        lib_path = Path(self.library_root) if self.library_root else None
        dlg = ReplayGainDialog(
            tracks=tracks,
            settings=self.settings,
            library_root=lib_path,
            release_player_cb=self._release_player_if_affected,
            parent=self,
        )
        dlg.tags_committed.connect(self._on_replaygain_tags_committed)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.per_file_changes:
            return
        affected = [t for t in dlg.tracks if t.abs_path in dlg.per_file_changes]
        if not affected:
            return
        self._start_metadata_write(
            tracks=affected,
            label="Saving ReplayGain Tags",
            per_file_tag_changes=dlg.per_file_changes,
        )

    def _on_replaygain_tags_committed(
        self,
        updated_pairs: list,
        label: str,
        before_tags: dict,
        after_tags: dict,
    ):
        if not updated_pairs:
            return
        if before_tags and after_tags:
            self.model.record_session_tag_edits(before_tags, updated_pairs)
            self._record_undo(
                TagEditAction(
                    label=f"{label} ({len(before_tags)} song(s))",
                    before_tags=before_tags,
                    after_tags=after_tags,
                )
            )
        self._pin_edited_tracks_if_filtered(updated_pairs)
        self.model.apply_updated_tracks(updated_pairs)
        self.crate_panel.apply_updated_tracks(updated_pairs)
        self._refresh_filter_combos_from_model()
        self.proxy.invalidate()
        self.update_stats()
        self._refresh_artwork_panel()
        self.statusBar().showMessage(
            f"{label}: updated {len(updated_pairs)} song(s).", 3500
        )

    def open_tag_lookup_rules_dialog(self):
        rules = TagLookupRules.from_settings(self.settings)
        dlg = TagLookupRulesDialog(rules, settings=self.settings, parent=self)
        dlg.exec()

    def open_tag_lookup_for_current_column(self):
        """Opens Online Auto-Tagger focused on the active main-table column's tag field (Ctrl+L)."""
        idx = self.table.currentIndex()
        fk = TrackTableModel.COLUMN_TO_TAG_FIELD.get(idx.column()) if idx.isValid() else None
        if fk and any(k == fk for k, _ in TAG_LOOKUP_FIELDS):
            self.open_tag_lookup_dialog(focus_field=fk)
        else:
            self.open_tag_lookup_dialog()

    def open_tag_lookup_dialog(self, focus_field: Optional[str] = None):
        if self._is_undo_worker_busy():
            self.statusBar().showMessage(
                "Wait for the current background operation to finish first.", 3500
            )
            return
        tracks = self.selected_tracks()
        if not tracks:
            cur = self.current_or_first_selected_track()
            if cur is not None and not self.model.is_trashed(cur.abs_path):
                tracks = [cur]
        if not tracks:
            self.statusBar().showMessage(
                "No songs selected — opened Auto-Tagger Rules & Gemini.", 3500
            )
            self.open_tag_lookup_rules_dialog()
            return

        writable = [t for t in tracks if Path(t.abs_path).suffix.lower() not in {".aac", ".dff"}]
        if not writable:
            QMessageBox.information(
                self,
                "Read-Only Format",
                "Selected file(s) are read-only (.aac / .dff) and cannot be tagged.",
            )
            return

        dlg = TagLookupDialog(
            writable,
            settings=self.settings,
            focus_field=focus_field,
            auto_start=True,
            play_track_cb=self._play_track_in_preview,
            player_bar=self.player_bar,
            apply_single_cb=self._apply_single_track_from_lookup,
            apply_batch_cb=self._apply_tracks_from_lookup,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        tag_changes = dlg.per_file_tag_changes()
        art_changes = dlg.per_file_artwork()
        if not tag_changes and not art_changes:
            return

        affected_paths = set(tag_changes.keys()) | set(art_changes.keys())
        affected_tracks: list[Track] = []
        for t in writable:
            if t.abs_path not in affected_paths:
                continue
            r = self.model.row_for_path(t.abs_path)
            latest = self.model.track_at(r) if r is not None else None
            affected_tracks.append(latest if latest is not None else t)
        if not affected_tracks:
            return

        self._start_metadata_write(
            tracks=affected_tracks,
            label="Online Auto-Tagger",
            per_file_tag_changes=tag_changes or None,
            per_file_artwork=art_changes or None,
        )

    def _apply_tracks_from_lookup(
        self,
        tracks: list[Track],
        per_file_tag_changes: dict[str, dict[str, str]],
        per_file_artwork: dict[str, ArtworkPayload],
    ) -> tuple[dict[str, Track], list[str]]:
        """Atomically writes one or more Auto-Tagger tracks immediately while keeping the dialog open."""
        if self._is_undo_worker_busy():
            return {}, ["Please wait for the current file or tag operation to finish."]
        if not tracks or (not per_file_tag_changes and not per_file_artwork):
            return {}, []

        self._release_player_if_affected(tracks)
        lib_path = Path(self.library_root) if self.library_root else None

        old_tracks_by_path: dict[str, Track] = {}
        before_tags: dict[str, dict[str, str]] = {}
        after_tags: dict[str, dict[str, str]] = {}
        before_art: dict[str, Optional[ArtworkPayload]] = {}
        after_art: dict[str, Optional[ArtworkPayload]] = {}
        updated_pairs: list[tuple[str, Track]] = []
        updated_map: dict[str, Track] = {}
        errors: list[str] = []

        for trk in tracks:
            r = self.model.row_for_path(trk.abs_path)
            old_trk = self.model.track_at(r) if r is not None else trk
            if old_trk is None:
                old_trk = trk

            f_tags = per_file_tag_changes.get(old_trk.abs_path) or {}
            f_art = per_file_artwork.get(old_trk.abs_path)
            if not f_tags and f_art is None:
                continue

            if f_tags:
                before_tags[old_trk.abs_path] = {
                    fn: TrackTableModel._field_value_for_track(old_trk, fn) for fn in f_tags
                }
                after_tags[old_trk.abs_path] = dict(f_tags)
            if f_art is not None:
                try:
                    before_art[old_trk.abs_path] = extract_track_artwork(old_trk.abs_path)
                except Exception:
                    before_art[old_trk.abs_path] = None
                after_art[old_trk.abs_path] = f_art

            try:
                if f_tags and f_art is not None:
                    cur_track = atomic_update_track_tags_and_artwork(
                        old_trk, f_tags, f_art, lib_path
                    )
                elif f_tags:
                    cur_track = atomic_update_track_tags(old_trk, f_tags, lib_path)
                else:
                    cur_track = atomic_set_track_artwork(old_trk, f_art, lib_path)
                old_tracks_by_path[old_trk.abs_path] = old_trk
                updated_pairs.append((old_trk.abs_path, cur_track))
                updated_map[old_trk.abs_path] = cur_track
            except Exception as exc:
                errors.append(f"{Path(old_trk.abs_path).name}: {exc}")

        if updated_pairs:
            succeeded = set(updated_map.keys())
            b_tags = {k: v for k, v in before_tags.items() if k in succeeded}
            a_tags = {k: v for k, v in after_tags.items() if k in succeeded}
            b_art = {k: v for k, v in before_art.items() if k in succeeded}
            a_art = {k: v for k, v in after_art.items() if k in succeeded}
            n_ok = len(succeeded)
            label = f"Online Auto-Tagger ({n_ok} song{'s' if n_ok != 1 else ''})"
            if a_tags and a_art:
                self.model.record_session_tag_edits(b_tags, updated_pairs)
                self._record_undo(
                    CompoundTagArtworkAction(
                        label=label,
                        before_tags=b_tags,
                        after_tags=a_tags,
                        before_art=b_art,
                        after_art=a_art,
                    )
                )
            elif a_tags:
                self.model.record_session_tag_edits(b_tags, updated_pairs)
                self._record_undo(
                    TagEditAction(label=label, before_tags=b_tags, after_tags=a_tags)
                )
            elif a_art:
                self._record_undo(
                    ArtworkEditAction(label=label, before_art=b_art, after_art=a_art)
                )

            self._pin_edited_tracks_if_filtered(updated_pairs)
            self.model.apply_updated_tracks(updated_pairs)
            self.crate_panel.apply_updated_tracks(updated_pairs)
            if a_tags:
                self._update_path_sync_after_tag_edits(old_tracks_by_path, updated_pairs)
            self._refresh_filter_combos_from_model()
            self.proxy.invalidate()
            self.update_stats()
            self._refresh_artwork_panel()
            self.statusBar().showMessage(
                f"Online Auto-Tagger: saved {n_ok} song{'s' if n_ok != 1 else ''}.", 3500
            )
        return updated_map, errors

    def _apply_single_track_from_lookup(
        self,
        track: Track,
        tag_changes: dict[str, str],
        artwork_payload: Optional[ArtworkPayload],
    ) -> tuple[Optional[Track], Optional[str]]:
        """Atomically writes one song's Auto-Tagger edits immediately while keeping the dialog open."""
        if not tag_changes and artwork_payload is None:
            return track, None
        tag_map = {track.abs_path: tag_changes} if tag_changes else {}
        art_map = {track.abs_path: artwork_payload} if artwork_payload is not None else {}
        updated_map, errors = self._apply_tracks_from_lookup([track], tag_map, art_map)
        if errors:
            return None, errors[0]
        return updated_map.get(track.abs_path), None

    def _make_progress_dialog(
        self,
        title: str,
        text: str,
        maximum: int,
        *,
        auto_close: bool = False,
    ) -> _ElidedProgressDialog:
        prog = _ElidedProgressDialog(text, "Cancel", 0, max(1, maximum), self)
        prog.setWindowTitle(title)
        prog.setWindowModality(Qt.WindowModality.WindowModal)
        prog.setAutoClose(auto_close)
        prog.setAutoReset(auto_close)
        prog.setMinimumDuration(250)
        return prog

    def _start_metadata_write(
        self,
        tracks: list[Track],
        label: str,
        tag_changes: Optional[dict[str, str]] = None,
        artwork_mode: Optional[str] = None,
        artwork_payload: Optional[ArtworkPayload] = None,
        per_file_tag_changes: Optional[dict[str, dict[str, str]]] = None,
        per_file_artwork: Optional[dict[str, Optional[ArtworkPayload]]] = None,
    ):
        if self._is_undo_worker_busy():
            QMessageBox.information(
                self, "Busy", "Please wait for the current file or tag operation to finish."
            )
            return

        if tracks and all(Path(t.abs_path).suffix.lower() in {".aac", ".dff"} for t in tracks):
            ext = Path(tracks[0].abs_path).suffix.lower()
            if ext == ".aac":
                what = "cover artwork" if artwork_mode else "tags"
                msg = f"Raw .aac files cannot store {what}. Save or convert the file as .m4a to edit {what}."
            else:
                msg = f"{ext.upper()} files are read-only and do not support tag or artwork editing."
            QMessageBox.information(self, "Read-Only Format", msg)
            return

        self._release_player_if_affected(tracks)
        lib_path = Path(self.library_root) if self.library_root else None

        self._meta_prog = self._make_progress_dialog(
            label, f"{label}...", len(tracks), auto_close=False
        )

        self._meta_label = label
        self._pending_undo_action = None
        if per_file_tag_changes or per_file_artwork:
            before_tags: dict[str, dict[str, str]] = {}
            after_tags: dict[str, dict[str, str]] = {}
            before_art: dict[str, Optional[ArtworkPayload]] = {}
            after_art: dict[str, Optional[ArtworkPayload]] = {}
            for trk in tracks:
                f_changes = per_file_tag_changes.get(trk.abs_path) if per_file_tag_changes else None
                if f_changes:
                    prev_map: dict[str, str] = {}
                    for field_name in f_changes:
                        prev_map[field_name] = TrackTableModel._field_value_for_track(
                            trk, field_name
                        )
                    before_tags[trk.abs_path] = prev_map
                    after_tags[trk.abs_path] = dict(f_changes)
                if per_file_artwork is not None and trk.abs_path in per_file_artwork:
                    try:
                        before_art[trk.abs_path] = extract_track_artwork(trk.abs_path)
                    except Exception:
                        before_art[trk.abs_path] = None
                    after_art[trk.abs_path] = per_file_artwork[trk.abs_path]

            affected_count = len(set(after_tags.keys()) | set(after_art.keys()))
            if after_tags and after_art:
                self._pending_undo_action = CompoundTagArtworkAction(
                    label=f"{label} ({affected_count} song(s))",
                    before_tags=before_tags,
                    after_tags=after_tags,
                    before_art=before_art,
                    after_art=after_art,
                )
            elif after_tags:
                self._pending_undo_action = TagEditAction(
                    label=f"{label} ({len(after_tags)} song(s))",
                    before_tags=before_tags,
                    after_tags=after_tags,
                )
            elif after_art:
                self._pending_undo_action = ArtworkEditAction(
                    label=f"{label} ({len(after_art)} song(s))",
                    before_art=before_art,
                    after_art=after_art,
                )
        elif tag_changes:
            before_tags: dict[str, dict[str, str]] = {}
            after_tags: dict[str, dict[str, str]] = {}
            for trk in tracks:
                prev_map: dict[str, str] = {}
                for field_name in tag_changes:
                    prev_map[field_name] = TrackTableModel._field_value_for_track(
                        trk, field_name
                    )
                before_tags[trk.abs_path] = prev_map
                after_tags[trk.abs_path] = dict(tag_changes)
            self._pending_undo_action = TagEditAction(
                label=f"{label} ({len(tracks)} song(s))",
                before_tags=before_tags,
                after_tags=after_tags,
            )
        elif artwork_mode in {"set", "remove"}:
            before_art: dict[str, Optional[ArtworkPayload]] = {}
            after_art: dict[str, Optional[ArtworkPayload]] = {}
            new_art = artwork_payload if artwork_mode == "set" else None
            for trk in tracks:
                try:
                    before_art[trk.abs_path] = extract_track_artwork(trk.abs_path)
                except Exception:
                    before_art[trk.abs_path] = None
                after_art[trk.abs_path] = new_art
            self._pending_undo_action = ArtworkEditAction(
                label=f"{label} ({len(tracks)} song(s))",
                before_art=before_art,
                after_art=after_art,
            )

        self.meta_worker = MetadataWriteWorker(
            tracks=tracks,
            library_root=lib_path,
            tag_changes=tag_changes,
            artwork_mode=artwork_mode,
            artwork_payload=artwork_payload,
            per_file_tag_changes=per_file_tag_changes,
            per_file_artwork=per_file_artwork,
        )
        self.meta_worker.progress.connect(self._on_meta_worker_progress)
        self._meta_prog.canceled.connect(self.meta_worker.cancel)
        self.meta_worker.finished_write.connect(self._on_meta_worker_finished)
        self.meta_worker.start()

    def _on_meta_worker_progress(self, current: int, total: int, filename: str):
        if self._meta_prog is not None:
            self._meta_prog.setValue(current)
            self._meta_prog.setLabelText(f"{self._meta_label} ({current}/{total}): {filename}")

    def _on_meta_worker_finished(self, updated_pairs: list, errors: list):
        worker = self.meta_worker
        self.meta_worker = None
        if worker is not None:
            worker.wait(3000)
            worker.deleteLater()
        if self._meta_prog is not None:
            try:
                self._meta_prog.canceled.disconnect()
            except TypeError:
                pass
            self._meta_prog.hide()
            self._meta_prog.reset()
            self._meta_prog.close()
            self._meta_prog.deleteLater()
            self._meta_prog = None

        if updated_pairs:
            old_tracks_by_path: dict[str, Track] = {}
            for old_abs, _ in updated_pairs:
                r = self.model.row_for_path(old_abs)
                if r is not None:
                    trk = self.model.track_at(r)
                    if trk is not None:
                        old_tracks_by_path[old_abs] = trk
            is_artwork_only = isinstance(self._pending_undo_action, ArtworkEditAction)
            if self._pending_undo_action is not None:
                succeeded = {old_p for old_p, _ in updated_pairs}
                act = self._pending_undo_action
                if isinstance(act, TagEditAction):
                    act.before_tags = {k: v for k, v in act.before_tags.items() if k in succeeded}
                    act.after_tags = {k: v for k, v in act.after_tags.items() if k in succeeded}
                    if act.before_tags:
                        self.model.record_session_tag_edits(act.before_tags, updated_pairs)
                        self._record_undo(act)
                elif isinstance(act, ArtworkEditAction):
                    act.before_art = {k: v for k, v in act.before_art.items() if k in succeeded}
                    act.after_art = {k: v for k, v in act.after_art.items() if k in succeeded}
                    if act.before_art:
                        self._record_undo(act)
                elif isinstance(act, CompoundTagArtworkAction):
                    act.before_tags = {k: v for k, v in act.before_tags.items() if k in succeeded}
                    act.after_tags = {k: v for k, v in act.after_tags.items() if k in succeeded}
                    act.before_art = {k: v for k, v in act.before_art.items() if k in succeeded}
                    act.after_art = {k: v for k, v in act.after_art.items() if k in succeeded}
                    if act.before_tags:
                        self.model.record_session_tag_edits(act.before_tags, updated_pairs)
                    if act.before_tags or act.before_art:
                        self._record_undo(act)
            self._pending_undo_action = None
            self._pin_edited_tracks_if_filtered(updated_pairs)
            self.model.apply_updated_tracks(updated_pairs)
            self.crate_panel.apply_updated_tracks(updated_pairs)
            if not is_artwork_only:
                self._update_path_sync_after_tag_edits(old_tracks_by_path, updated_pairs)
            self._refresh_filter_combos_from_model()
            self.proxy.invalidate()
            self.update_stats()
            self._refresh_artwork_panel()
        else:
            self._pending_undo_action = None

        if errors:
            QMessageBox.warning(
                self,
                "Tag Save Warnings",
                f"Updated: {len(updated_pairs)}  |  Failed: {len(errors)}\n\n"
                + "\n".join(errors[:10]),
            )
        elif updated_pairs:
            self.statusBar().showMessage(
                f"{self._meta_label}: saved {len(updated_pairs)} song(s).", 3500
            )
        self._drain_pending_undo_ops()

    def _set_loaded_crate_playlist(self, playlist_path: Optional[Path]):
        self._loaded_crate_playlist_path = playlist_path
        self.crate_panel.set_loaded_playlist_display(playlist_path)

    def _on_crate_changed(self):
        n = self.crate_panel.count()
        if n == 0:
            self._set_loaded_crate_playlist(None)
        self.toggle_crate_btn.setText(f"Crate ({n})")

    def _on_tracks_dropped_to_crate(self, abs_paths: list, insert_at: int):
        if not abs_paths:
            return
        by_path = {t.abs_path: t for t in self.model.active_tracks()}
        tracks = [by_path[p] for p in abs_paths if p in by_path]
        if not tracks:
            return
        added, skipped = self.crate_panel.add_tracks(tracks, insert_at=insert_at)
        if added:
            if not self.toggle_crate_btn.isChecked():
                self.toggle_crate_btn.setChecked(True)
            msg = f"Added {added} song(s) to The Crate"
            if skipped:
                msg += f" ({skipped} duplicate(s) skipped)"
            self.statusBar().showMessage(msg + ".", 3000)
        elif skipped:
            self.statusBar().showMessage(
                f"Skipped {skipped} duplicate song(s) already in The Crate.", 3000
            )

    def add_selected_to_crate(self):
        tracks = self.selected_tracks_in_selection_order()
        if not tracks:
            QMessageBox.information(self, "No Selection", "Select one or more songs first.")
            return
        if not self.crate_panel.isVisible():
            self.toggle_crate_btn.setChecked(True)
        added, skipped = self.crate_panel.add_tracks(tracks)
        if added:
            msg = f"Added {added} song(s) to Crate"
            if skipped:
                msg += f" ({skipped} already in Crate)"
            self.statusBar().showMessage(msg, 3000)
        elif skipped:
            self.statusBar().showMessage(
                f"Skipped {skipped} duplicate song(s) already in The Crate.", 3000
            )

    def clear_session_edit_markings(self):
        self.model.clear_session_edits()
        self.proxy.invalidate()
        self.update_stats()
        self.statusBar().showMessage("Cleared session edit markings.", 2500)

    def clear_scan(self):
        if self._is_undo_worker_busy():
            self.statusBar().showMessage(
                "Wait for the current file/tag operation to finish before clearing.", 3500
            )
            return
        if (self.scan_worker and self.scan_worker.isRunning()) or (
            self.drop_worker and self.drop_worker.isRunning()
        ):
            self.cancel_scan()
        before = list(self.model.all_tracks())
        before_trashed = set(self.model._trashed_paths)
        self._selection_order.clear()
        self._pending_path_sync.clear()
        self._inferred_sync_pattern = None
        self._refresh_tag_to_file_sync_badge()
        self.model.set_tracks([])
        if self._isolate_field:
            self._isolate_field = ""
            self._isolate_value = ""
            self._isolate_display = ""
            self._update_isolate_banner()
            self.apply_filters()
        self.proxy.clear_pinned_paths()
        self._update_refresh_filters_button()
        if before:
            self._record_undo(
                MainListSnapshotAction(
                    label=f"Clear main list ({len(before)} songs)",
                    before=before,
                    after=[],
                    before_trashed=before_trashed,
                    after_trashed=set(),
                )
            )
        self._reset_dynamic_combos()
        self.apply_filters()
        self.update_stats()
        self._refresh_artwork_panel()
        self.statusBar().showMessage("Cleared scanned track list (The Crate was kept).", 3000)

    def remove_selected_from_list(self):
        if self._is_undo_worker_busy():
            self.statusBar().showMessage(
                "Wait for the current file/tag operation to finish first.", 3500
            )
            return
        if self.table.state() == QAbstractItemView.State.EditingState:
            return
        tracks = self.selected_tracks(include_trashed=True)
        if not tracks:
            return

        sel_rows = [idx.row() for idx in self.table.selectionModel().selectedRows()]
        first_proxy_row = min(sel_rows) if sel_rows else 0

        before = list(self.model.all_tracks())
        before_trashed = set(self.model._trashed_paths)
        paths_to_remove = {t.abs_path for t in tracks}
        self.proxy.unpin_paths(paths_to_remove)
        self.model.remove_by_paths(paths_to_remove)
        self._update_refresh_filters_button()
        after = list(self.model.all_tracks())

        self._record_undo(
            MainListSnapshotAction(
                label=f"Remove {len(tracks)} song(s) from main list",
                before=before,
                after=after,
                before_trashed=before_trashed,
                after_trashed=set(self.model._trashed_paths),
            )
        )
        self._refresh_filter_combos_from_model()
        self.proxy.invalidate()

        remaining = self.proxy.rowCount()
        if remaining > 0:
            next_row = min(first_proxy_row, remaining - 1)
            self.table.selectRow(next_row)

        self.update_stats()
        self._refresh_artwork_panel()
        self.statusBar().showMessage(
            f"Removed {len(tracks)} song(s) from list (files untouched on disk).", 3000
        )

    def _refresh_undo_buttons(self):
        can_u = self.undo_manager.can_undo()
        can_r = self.undo_manager.can_redo()
        self.undo_btn.setEnabled(can_u)
        self.redo_btn.setEnabled(can_r)
        self.undo_btn.setToolTip(
            f"Undo: {self.undo_manager.undo_label()} (Ctrl+Z)" if can_u else "Undo (Ctrl+Z)"
        )
        self.redo_btn.setToolTip(
            f"Redo: {self.undo_manager.redo_label()} (Ctrl+Shift+Z)"
            if can_r
            else "Redo (Ctrl+Shift+Z)"
        )

    def _record_undo(self, action: UndoAction):
        self._pending_undo_ops.clear()
        self.undo_manager.push(action)
        self._refresh_undo_buttons()

    def _on_crate_mutated(self, label: str, before: list, after: list):
        self._record_undo(CrateSnapshotAction(label=label, before=list(before), after=list(after)))

    def _focus_main_search(self):
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.search_edit and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                if self.search_edit.text():
                    self.search_edit.clear()
                else:
                    self.table.setFocus()
                return True
        return super().eventFilter(obj, event)

    def _on_seek_shortcut(self, delta_ms: int, select: bool = False):
        fw = QApplication.focusWidget()
        forward = delta_ms > 0
        if isinstance(fw, QLineEdit):
            if forward:
                fw.cursorWordForward(select)
            else:
                fw.cursorWordBackward(select)
            return
        if isinstance(fw, QPlainTextEdit):
            cursor = fw.textCursor()
            op = (
                QTextCursor.MoveOperation.NextWord
                if forward
                else QTextCursor.MoveOperation.PreviousWord
            )
            mode = (
                QTextCursor.MoveMode.KeepAnchor
                if select
                else QTextCursor.MoveMode.MoveAnchor
            )
            cursor.movePosition(op, mode)
            fw.setTextCursor(cursor)
            return
        if fw is not None and hasattr(fw, "lineEdit") and callable(fw.lineEdit):
            le = fw.lineEdit()
            if isinstance(le, QLineEdit):
                if forward:
                    le.cursorWordForward(select)
                else:
                    le.cursorWordBackward(select)
                return
        self.player_bar.seek_relative(delta_ms)

    def _adjust_preview_volume(self, delta: int):
        vol = self.player_bar.adjust_volume(delta)
        self.statusBar().showMessage(f"Volume: {vol}%", 1200)

    def _on_undo_shortcut(self):
        fw = QApplication.focusWidget()
        if isinstance(fw, QLineEdit):
            if fw.isUndoAvailable():
                fw.undo()
            return
        if isinstance(fw, QPlainTextEdit):
            if fw.document().isUndoAvailable():
                fw.undo()
            return
        if self.table.state() == QAbstractItemView.State.EditingState:
            return
        self.undo_last_action()

    def _on_redo_shortcut(self):
        fw = QApplication.focusWidget()
        if isinstance(fw, QLineEdit):
            if fw.isRedoAvailable():
                fw.redo()
            return
        if isinstance(fw, QPlainTextEdit):
            if fw.document().isRedoAvailable():
                fw.redo()
            return
        if self.table.state() == QAbstractItemView.State.EditingState:
            return
        self.redo_last_action()

    def _clipboard_has_image(self) -> bool:
        clipboard = QApplication.clipboard()
        if clipboard is None:
            return False
        mime_data = clipboard.mimeData()
        if mime_data is not None:
            if mime_data.hasUrls():
                for url in mime_data.urls():
                    if url.isLocalFile():
                        p = Path(url.toLocalFile())
                        if p.is_file() and p.suffix.lower() in ArtworkPanel.SUPPORTED_IMAGE_EXTS:
                            return True
            if mime_data.hasFormat("image/jpeg") or mime_data.hasFormat("image/png"):
                return True
        img = clipboard.image()
        return not img.isNull()

    def paste_text_into_current_tag_cell(self, proxy_idx: Optional[QModelIndex] = None) -> bool:
        idx = proxy_idx if (proxy_idx is not None and proxy_idx.isValid()) else self.table.currentIndex()
        if not idx.isValid():
            return False
        src_idx = self.proxy.mapToSource(idx)
        col = src_idx.column()
        field_name = TrackTableModel.COLUMN_TO_TAG_FIELD.get(col)
        if not field_name:
            col_name = (
                TrackTableModel.COLUMNS[col]
                if 0 <= col < len(TrackTableModel.COLUMNS)
                else "column"
            )
            self.statusBar().showMessage(f"Cannot paste text: '{col_name}' is read-only.", 2500)
            return False

        clipboard = QApplication.clipboard()
        raw_text = clipboard.text() if clipboard is not None else ""
        if field_name == "comment":
            cleaned = raw_text.strip()
        else:
            cleaned = re.sub(r"[\r\n]+", " ", raw_text).strip()
        if not cleaned:
            return False

        # Skip no-op paste if every target track already has this exact value
        target_trk = self.model.track_at(src_idx.row())
        if target_trk is not None:
            sel = self.selected_tracks()
            check_tracks = (
                sel
                if (len(sel) > 1 and any(t.abs_path == target_trk.abs_path for t in sel))
                else [target_trk]
            )
            if all(
                TrackTableModel._field_value_for_track(t, field_name) == cleaned
                for t in check_tracks
            ):
                return False

        col_label = TrackTableModel.COLUMNS[col]
        self._on_tag_edit_requested(src_idx.row(), col_label, field_name, cleaned)
        return True

    def _on_paste_shortcut(self):
        fw = QApplication.focusWidget()
        if isinstance(fw, QLineEdit):
            fw.paste()
            return
        if isinstance(fw, QPlainTextEdit):
            fw.paste()
            return

        # 1. Image in clipboard -> paste Cover Artwork when Artwork panel is open
        if self._clipboard_has_image():
            if self.artwork_panel.isVisible() and self.artwork_panel.paste_btn.isEnabled():
                self.paste_artwork_from_clipboard()
            return

        # 2. Plain text in clipboard + song table focused & cell selected -> paste directly into tag cell
        clipboard = QApplication.clipboard()
        clip_text = (clipboard.text() if clipboard is not None else "").strip()
        table_focused = fw is self.table or fw is self.table.viewport()
        if clip_text and table_focused and self.table.currentIndex().isValid():
            self.paste_text_into_current_tag_cell()
            return

        if self.artwork_panel.isVisible() and self.artwork_panel.paste_btn.isEnabled():
            self.paste_artwork_from_clipboard()

    def _apply_undo_or_redo(self, action: UndoAction, is_undo: bool):
        verb = "Undid" if is_undo else "Redid"
        if isinstance(action, CrateSnapshotAction):
            target = action.before if is_undo else action.after
            self.crate_panel.set_tracks_snapshot(target)
            if action.track_playlist_path:
                self._set_loaded_crate_playlist(
                    action.before_playlist_path if is_undo else action.after_playlist_path
                )
            self.statusBar().showMessage(f"{verb}: {action.label}", 3500)
            self._refresh_undo_buttons()
            self._drain_pending_undo_ops()
            return

        if isinstance(action, MainListSnapshotAction):
            target = action.before if is_undo else action.after
            snap_trashed = action.before_trashed if is_undo else action.after_trashed
            prev_trashed = set(self.model._trashed_paths) | set(snap_trashed)
            self.model.set_tracks(list(target))
            if prev_trashed:
                self.model.mark_trashed_paths(prev_trashed)
            self._refresh_filter_combos_from_model()
            self.apply_filters()
            self._refresh_artwork_panel()
            self.statusBar().showMessage(f"{verb}: {action.label}", 3500)
            self._refresh_undo_buttons()
            self._drain_pending_undo_ops()
            return

        if isinstance(action, FolderCleanAction):
            if is_undo:
                restored_cnt = 0
                errs: list[str] = []
                # Recreate removed empty dirs first (shallowest first)
                for d_str in sorted(action.removed_empty_dirs, key=lambda s: len(Path(s).parts)):
                    try:
                        Path(d_str).mkdir(parents=True, exist_ok=True)
                        restored_cnt += 1
                    except OSError as exc:
                        errs.append(f"{Path(d_str).name}: {exc}")
                # Restore trashed OS junk / orphan dirs
                for orig_p, trash_p in reversed(action.trashed_pairs):
                    try:
                        restore_from_trash(orig_p, trash_p)
                        restored_cnt += 1
                    except Exception as exc:
                        errs.append(f"{Path(orig_p).name}: {exc}")
                if errs:
                    self._pending_undo_ops.clear()
                    QMessageBox.warning(
                        self, "Undo Clean Warnings", "\n".join(errs[:10])
                    )
                else:
                    self.statusBar().showMessage(
                        f"Undo: restored {restored_cnt} cleaned item(s).", 4000
                    )
            else:
                new_pairs: list[tuple[str, str]] = []
                errs = []
                for orig_p, _old_trash in action.trashed_pairs:
                    if not Path(orig_p).exists():
                        continue
                    ok, loc_str = move_path_to_trash(orig_p)
                    if ok:
                        if loc_str:
                            new_pairs.append((orig_p, loc_str))
                    else:
                        errs.append(f"{Path(orig_p).name}: Could not move back to Trash")
                if new_pairs:
                    action.trashed_pairs = new_pairs
                # Re-remove empty dirs deepest first
                for d_str in sorted(
                    action.removed_empty_dirs, key=lambda s: len(Path(s).parts), reverse=True
                ):
                    dp = Path(d_str)
                    try:
                        if dp.is_dir() and not dp.is_symlink() and next(dp.iterdir(), None) is None:
                            ok, _ = move_path_to_trash(dp)
                            if not ok:
                                dp.rmdir()
                    except OSError as exc:
                        errs.append(f"{dp.name}: {exc}")
                if errs:
                    self._pending_undo_ops.clear()
                    QMessageBox.warning(
                        self, "Redo Clean Warnings", "\n".join(errs[:10])
                    )
                else:
                    self.statusBar().showMessage(f"Redo: {action.label}", 4000)
            self._refresh_undo_buttons()
            self._drain_pending_undo_ops()
            return

        if isinstance(action, TrashFilesAction):
            if is_undo:
                restored_paths: set[str] = set()
                errs: list[str] = []
                for orig_p, trash_p in reversed(action.trashed_pairs):
                    try:
                        restore_from_trash(orig_p, trash_p)
                        restored_paths.add(orig_p)
                    except Exception as exc:
                        errs.append(f"{Path(orig_p).name}: {exc}")
                if restored_paths:
                    self.model.unmark_trashed_paths(restored_paths)
                    if action.crate_before:
                        cur_crate = self.crate_panel.tracks()
                        cur_crate_paths = {t.abs_path for t in cur_crate}
                        to_readd = [
                            t
                            for t in action.crate_before
                            if t.abs_path in restored_paths and t.abs_path not in cur_crate_paths
                        ]
                        if to_readd:
                            self.crate_panel.set_tracks_snapshot(cur_crate + to_readd)
                    dup_dlg = getattr(self, "_active_dup_dlg", None)
                    if dup_dlg is not None:
                        dup_dlg.unmark_paths_restored_in_tree(restored_paths)
                    self.table.viewport().update()
                    self.update_stats()
                    self._refresh_artwork_panel()
                if errs:
                    self._pending_undo_ops.clear()
                    QMessageBox.warning(
                        self,
                        "Restore Warnings",
                        f"Restored: {len(restored_paths)}  |  Failed: {len(errs)}\n\n"
                        + "\n".join(errs[:10]),
                    )
                else:
                    self.statusBar().showMessage(
                        f"Undo: restored {len(restored_paths)} song(s) from Trash.", 4000
                    )
            else:
                tracks_by_p = {t.abs_path: t for t in self.model.all_tracks()}
                affected = [
                    tracks_by_p[orig_p]
                    for orig_p, _ in action.trashed_pairs
                    if orig_p in tracks_by_p
                ]
                self._release_player_if_affected(affected)
                new_pairs: list[tuple[str, str]] = []
                retrashed: set[str] = set()
                errs = []
                for orig_p, old_trash_p in action.trashed_pairs:
                    ok, loc_str = move_path_to_trash(orig_p)
                    if ok:
                        retrashed.add(orig_p)
                        new_pairs.append((orig_p, loc_str or ""))
                    else:
                        new_pairs.append((orig_p, old_trash_p))
                        errs.append(f"{Path(orig_p).name}: Could not move back to Trash")
                if new_pairs:
                    action.trashed_pairs = new_pairs
                if retrashed:
                    self.proxy.unpin_paths(retrashed)
                    self.model.mark_trashed_paths(retrashed)
                    self.crate_panel.remove_by_paths(retrashed)
                    self._update_refresh_filters_button()
                    dup_dlg = getattr(self, "_active_dup_dlg", None)
                    if dup_dlg is not None:
                        dup_dlg._mark_paths_trashed_in_tree(retrashed)
                    if action.prune_empty:
                        prune_empty_dirs(
                            [Path(p).parent for p in retrashed],
                            protected_roots=[Path(r) for r in action.protected_roots if r],
                        )
                    self.table.viewport().update()
                    self.update_stats()
                    self._refresh_artwork_panel()
                if errs:
                    self._pending_undo_ops.clear()
                    QMessageBox.warning(
                        self,
                        "Redo Trash Warnings",
                        "\n".join(errs[:10]),
                    )
                else:
                    self.statusBar().showMessage(
                        f"Redo: moved {len(retrashed)} song(s) back to Trash.", 4000
                    )
            self._refresh_undo_buttons()
            self._drain_pending_undo_ops()
            return

        if isinstance(action, PlaylistFileAction):
            raw = action.before_bytes if is_undo else action.after_bytes
            try:
                tmp_path = action.path.with_name(f".{action.path.name}.undo.{os.getpid()}")
                with open(tmp_path, "wb") as fh:
                    fh.write(raw)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_path, action.path)
                self.statusBar().showMessage(f"{verb}: {action.label}", 3500)
            except Exception as exc:
                self._pending_undo_ops.clear()
                QMessageBox.critical(self, "Undo Error", f"Could not restore {action.path}:\n{exc}")
            self._refresh_undo_buttons()
            self._drain_pending_undo_ops()
            return

        if isinstance(action, FileOrganizeAction):
            if self._undo_organize_worker and self._undo_organize_worker.isRunning():
                QMessageBox.information(
                    self, "Busy", "Wait for the current file organize operation to finish."
                )
                return
            if is_undo:
                track_moves = [(new_p, old_p) for old_p, new_p in reversed(action.track_moves)]
                comp_moves = [(new_p, old_p) for old_p, new_p in reversed(action.companion_moves)]
            else:
                track_moves = list(action.track_moves)
                comp_moves = list(action.companion_moves)

            tracks_by_path_org: dict[str, Track] = {
                t.abs_path: t for t in self.model.active_tracks()
            }
            for t in self.crate_panel.tracks():
                tracks_by_path_org.setdefault(t.abs_path, t)
            affected_org = [
                tracks_by_path_org[src] for src, _dst in track_moves if src in tracks_by_path_org
            ]
            self._release_player_if_affected(affected_org)
            self._undo_organize_label = f"{verb}: {action.label}"
            self._undo_organize_worker = UndoOrganizeWorker(
                track_moves=track_moves,
                companion_moves=comp_moves,
                protected_roots=action.protected_roots,
                prune_empty=action.prune_empty,
            )
            self._undo_organize_worker.finished_undo.connect(self._on_undo_organize_finished)
            self._undo_organize_worker.start()
            self._refresh_undo_buttons()
            return

        if isinstance(action, FileCopyOrganizeAction):
            if self._undo_copy_worker and self._undo_copy_worker.isRunning():
                QMessageBox.information(
                    self, "Busy", "Wait for the current file copy undo/redo operation to finish."
                )
                return
            if is_undo:
                tracks_by_path_copy: dict[str, Track] = {
                    t.abs_path: t for t in self.model.active_tracks()
                }
                for t in self.crate_panel.tracks():
                    tracks_by_path_copy.setdefault(t.abs_path, t)
                affected_copy = [
                    tracks_by_path_copy[dst]
                    for _src, dst in action.copied_pairs
                    if dst in tracks_by_path_copy
                ]
                self._release_player_if_affected(affected_copy)
            self._undo_copy_action = action
            self._undo_copy_is_undo = is_undo
            self._undo_copy_label = f"{verb}: {action.label}"
            self._undo_copy_worker = UndoCopyOrganizeWorker(
                copied_pairs=action.copied_pairs,
                trashed_locs=action.trashed_locs,
                protected_roots=action.protected_roots,
                is_undo=is_undo,
            )
            self._undo_copy_worker.finished_undo_copy.connect(self._on_undo_copy_finished)
            self._undo_copy_worker.start()
            self._refresh_undo_buttons()
            return

        if (self.meta_worker and self.meta_worker.isRunning()) or (
            self._undo_meta_worker and self._undo_meta_worker.isRunning()
        ):
            QMessageBox.information(self, "Busy", "Wait for the current tag operation to finish.")
            return

        tracks_by_path: dict[str, Track] = {}
        for t in self.model.active_tracks():
            tracks_by_path[t.abs_path] = t
            try:
                tracks_by_path.setdefault(str(Path(t.abs_path).resolve()), t)
            except OSError:
                pass
        for t in self.crate_panel.tracks():
            tracks_by_path.setdefault(t.abs_path, t)
            try:
                tracks_by_path.setdefault(str(Path(t.abs_path).resolve()), t)
            except OSError:
                pass

        lib_path = Path(self.library_root) if self.library_root else None
        if isinstance(action, TagEditAction):
            tag_map = action.before_tags if is_undo else action.after_tags
            affected = [tracks_by_path[p] for p in tag_map if p in tracks_by_path]
            self._release_player_if_affected(affected)
            self._undo_meta_label = f"{verb}: {action.label}"
            self._undo_meta_before_tags = action.before_tags
            self._undo_meta_worker = UndoMetadataWorker(
                tracks_by_path=tracks_by_path,
                library_root=lib_path,
                tag_map=tag_map,
            )
        elif isinstance(action, ArtworkEditAction):
            art_map = action.before_art if is_undo else action.after_art
            affected = [tracks_by_path[p] for p in art_map if p in tracks_by_path]
            self._release_player_if_affected(affected)
            self._undo_meta_label = f"{verb}: {action.label}"
            self._undo_meta_before_tags = None
            self._undo_meta_worker = UndoMetadataWorker(
                tracks_by_path=tracks_by_path,
                library_root=lib_path,
                art_map=art_map,
            )
        elif isinstance(action, CompoundTagArtworkAction):
            tag_map = action.before_tags if is_undo else action.after_tags
            art_map = action.before_art if is_undo else action.after_art
            all_p = set(tag_map.keys()) | set(art_map.keys())
            affected = [tracks_by_path[p] for p in all_p if p in tracks_by_path]
            self._release_player_if_affected(affected)
            self._undo_meta_label = f"{verb}: {action.label}"
            self._undo_meta_before_tags = action.before_tags if tag_map else None
            self._undo_meta_worker = UndoMetadataWorker(
                tracks_by_path=tracks_by_path,
                library_root=lib_path,
                tag_map=tag_map or None,
                art_map=art_map or None,
            )
        elif isinstance(action, RawTagEditAction):
            set_tags = action.before_set if is_undo else action.after_set
            del_keys = action.before_delete if is_undo else action.after_delete
            trk = tracks_by_path.get(action.abs_path)
            if trk is not None:
                self._release_player_if_affected([trk])
                if action.before_core_tags:
                    self._undo_meta_before_tags = {action.abs_path: dict(action.before_core_tags)}
                else:
                    self._undo_meta_before_tags = {
                        action.abs_path: {
                            fn: TrackTableModel._field_value_for_track(trk, fn)
                            for fn in (
                                *TrackTableModel.COLUMN_TO_TAG_FIELD.values(),
                                *TrackTableModel.RG_COLUMN_TO_FIELD.values(),
                            )
                        }
                    }
            else:
                self._undo_meta_before_tags = None
            self._undo_meta_label = f"{verb}: {action.label}"
            self._undo_meta_worker = UndoMetadataWorker(
                tracks_by_path=tracks_by_path,
                library_root=lib_path,
                raw_ops=(action.abs_path, set_tags, del_keys),
            )
        else:
            return

        self._undo_meta_worker.finished_apply.connect(self._on_undo_meta_finished)
        self._undo_meta_worker.start()
        self._refresh_undo_buttons()

    def _on_undo_meta_finished(self, updated_pairs: list, errors: list):
        worker = self._undo_meta_worker
        self._undo_meta_worker = None
        if worker is not None:
            worker.wait(3000)
            worker.deleteLater()
        if updated_pairs:
            old_tracks_by_path: dict[str, Track] = {}
            for old_abs, _ in updated_pairs:
                r = self.model.row_for_path(old_abs)
                if r is not None:
                    trk = self.model.track_at(r)
                    if trk is not None:
                        old_tracks_by_path[old_abs] = trk
            before_tags = getattr(self, "_undo_meta_before_tags", None)
            self._undo_meta_before_tags = None
            if before_tags:
                self.model.record_session_tag_edits(before_tags, updated_pairs)
            self.model.apply_updated_tracks(updated_pairs)
            self.crate_panel.apply_updated_tracks(updated_pairs)
            self._update_path_sync_after_tag_edits(old_tracks_by_path, updated_pairs)
            self._refresh_filter_combos_from_model()
            self.proxy.invalidate()
            self.update_stats()
            self._refresh_artwork_panel()
        if errors:
            self._pending_undo_ops.clear()
            QMessageBox.warning(
                self, "Undo / Redo Warnings", "\n".join(errors[:10])
            )
        else:
            self.statusBar().showMessage(getattr(self, "_undo_meta_label", "Done"), 3500)
        self._refresh_undo_buttons()
        self._drain_pending_undo_ops()

    def _is_undo_worker_busy(self) -> bool:
        return (
            self._undo_meta_worker is not None
            or self._undo_organize_worker is not None
            or self._undo_copy_worker is not None
            or (self.scan_worker is not None and self.scan_worker.isRunning())
            or (self.drop_worker is not None and self.drop_worker.isRunning())
            or (self.meta_worker is not None and self.meta_worker.isRunning())
            or (self.organize_worker is not None and self.organize_worker.isRunning())
            or (self.trash_worker is not None and self.trash_worker.isRunning())
        )

    def _drain_pending_undo_ops(self):
        if not self._pending_undo_ops or self._is_undo_worker_busy():
            return
        is_undo = self._pending_undo_ops.pop(0)
        if is_undo:
            self.undo_last_action()
        else:
            self.redo_last_action()

    def _populate_undo_history_menu(self, is_undo: bool):
        menu = self.undo_menu if is_undo else self.redo_menu
        menu.clear()
        items = (
            self.undo_manager.undo_history(25)
            if is_undo
            else self.undo_manager.redo_history(25)
        )
        total = self.undo_manager.undo_count() if is_undo else self.undo_manager.redo_count()
        verb = "Undo" if is_undo else "Redo"
        if not items:
            empty_act = QAction(f"No {verb.lower()} history", menu)
            empty_act.setEnabled(False)
            menu.addAction(empty_act)
            return

        busy = self._is_undo_worker_busy()
        for idx, act_obj in enumerate(items, start=1):
            label = act_obj.label
            if len(label) > 54:
                label = label[:51] + "..."
            safe_label = label.replace("&", "&&")
            entry = QAction(f"{idx}. {safe_label}", menu)
            entry.setEnabled(not busy)
            entry.triggered.connect(
                lambda _chk=False, n=idx, u=is_undo: (
                    self.undo_steps(n) if u else self.redo_steps(n)
                )
            )
            menu.addAction(entry)

        menu.addSeparator()
        footer = QAction(
            f"{total} step(s) in {verb} history (max {self.undo_manager.max_steps})",
            menu,
        )
        footer.setEnabled(False)
        menu.addAction(footer)

    def _run_multi_step_history(self, count: int, is_undo: bool, confirm: bool = True):
        if count <= 0 or self._is_undo_worker_busy() or self._pending_undo_ops:
            return
        avail = self.undo_manager.undo_count() if is_undo else self.undo_manager.redo_count()
        steps = min(count, avail)
        if steps <= 0:
            return
        if steps >= 2 and confirm:
            targets = (
                self.undo_manager.undo_history(steps)
                if is_undo
                else self.undo_manager.redo_history(steps)
            )
            touches_disk = any(
                not isinstance(a, (CrateSnapshotAction, MainListSnapshotAction))
                for a in targets
            )
            if touches_disk:
                verb = "Undo" if is_undo else "Redo"
                preview = "\n".join(f"• {a.label}" for a in targets[:6])
                if len(targets) > 6:
                    preview += f"\n… and {len(targets) - 6} more"
                ans = QMessageBox.question(
                    self,
                    f"{verb} {steps} Actions",
                    f"{verb} the following {steps} actions in order?\n\n{preview}",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if ans != QMessageBox.StandardButton.Yes:
                    return
                if self._is_undo_worker_busy() or self._pending_undo_ops:
                    return
        for _ in range(steps - 1):
            self._pending_undo_ops.append(is_undo)
        if is_undo:
            self.undo_last_action()
        else:
            self.redo_last_action()

    def undo_steps(self, count: int, confirm: bool = True):
        self._run_multi_step_history(count, is_undo=True, confirm=confirm)

    def redo_steps(self, count: int, confirm: bool = True):
        self._run_multi_step_history(count, is_undo=False, confirm=confirm)

    def undo_last_action(self):
        if (self.scan_worker is not None and self.scan_worker.isRunning()) or (
            self.drop_worker is not None and self.drop_worker.isRunning()
        ):
            self.statusBar().showMessage("Wait for the current scan to finish before undoing.", 3000)
            return
        if self._is_undo_worker_busy():
            self._pending_undo_ops.append(True)
            return
        action = self.undo_manager.pop_undo()
        if action is None:
            self._pending_undo_ops.clear()
            return
        self._apply_undo_or_redo(action, is_undo=True)

    def redo_last_action(self):
        if (self.scan_worker is not None and self.scan_worker.isRunning()) or (
            self.drop_worker is not None and self.drop_worker.isRunning()
        ):
            self.statusBar().showMessage("Wait for the current scan to finish before redoing.", 3000)
            return
        if self._is_undo_worker_busy():
            self._pending_undo_ops.append(False)
            return
        action = self.undo_manager.pop_redo()
        if action is None:
            self._pending_undo_ops.clear()
            return
        self._apply_undo_or_redo(action, is_undo=False)

    def _load_tracks_into_crate_with_prompt(
        self,
        tracks: list[Track],
        source_label: str,
        preserve_duplicates_if_empty: bool = False,
    ) -> tuple[int, int]:
        if not tracks:
            return 0, 0
        before = self.crate_panel.tracks()
        was_empty = len(before) == 0
        replace = False
        if not was_empty:
            ans = QMessageBox.question(
                self,
                "Load into Crate",
                f"Loaded {len(tracks)} song(s) from '{source_label}'.\n\n"
                "Click Yes to replace current Crate items, or No to append to existing Crate.",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.No,
            )
            if ans == QMessageBox.StandardButton.Cancel:
                return 0, 0
            replace = ans == QMessageBox.StandardButton.Yes

        if replace:
            self.crate_panel.set_tracks_snapshot(tracks)
            self._last_crate_load_replaced = True
            self._record_undo(
                CrateSnapshotAction(
                    label=f"Load '{source_label}' into Crate",
                    before=before,
                    after=list(tracks),
                )
            )
            return len(tracks), 0
        self._last_crate_load_replaced = False
        return self.crate_panel.add_tracks(
            tracks,
            undo_label=f"Load '{source_label}' into Crate",
            allow_duplicates_override=True if (was_empty and preserve_duplicates_if_empty) else None,
        )

    def _on_playlist_files_dropped_to_crate(self, pl_paths: list[Path]):
        for pl_path in pl_paths:
            self.load_playlist_file_into_crate(pl_path)

    def load_playlist_file_into_crate(self, pl_path: Path):
        self.settings.setValue("last_playlist_dir", str(pl_path.parent))
        try:
            res = self._load_playlist_with_foreign_notice(pl_path)
            if res is None:
                return
            loaded_tracks, disk_n, offline_n = res
        except Exception as exc:
            QMessageBox.critical(self, "Load Error", f"Could not read playlist:\n{exc}")
            return

        if not loaded_tracks:
            QMessageBox.warning(
                self,
                "Empty Playlist",
                f"No playable entries were found in '{pl_path.name}'.",
            )
            return

        was_empty = self.crate_panel.count() == 0
        prev_pl_path = self._loaded_crate_playlist_path
        added, skipped = self._load_tracks_into_crate_with_prompt(
            loaded_tracks, pl_path.name, preserve_duplicates_if_empty=True
        )
        if added == 0 and skipped == 0:
            return
        if was_empty or getattr(self, "_last_crate_load_replaced", False):
            self._set_loaded_crate_playlist(pl_path)
            if self.undo_manager._undo_stack and isinstance(
                self.undo_manager._undo_stack[-1], CrateSnapshotAction
            ):
                act = self.undo_manager._undo_stack[-1]
                act.before_playlist_path = prev_pl_path
                act.after_playlist_path = pl_path
                act.track_playlist_path = True
        parts = [f"Loaded {added} song(s) into Crate"]
        if disk_n:
            parts.append(f"{disk_n} read from disk")
        if offline_n:
            parts.append(f"{offline_n} external/offline entries")
        if skipped:
            parts.append(f"{skipped} duplicates skipped")
        self.statusBar().showMessage(" · ".join(parts), 4500)

    def load_playlist_into_crate(self):
        last_dir = self.settings.value("last_playlist_dir", str(Path.home()), type=str)
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Load Playlist into Crate",
            last_dir,
            "Playlists (*.m3u8 *.m3u);;All Files (*)",
        )
        if not path_str:
            return
        self.load_playlist_file_into_crate(Path(path_str))

    def import_spotify_into_crate(self):
        all_tracks = self.model.active_tracks()
        if not all_tracks:
            folder_txt = self.folder_edit.text().strip()
            has_valid_folder = bool(folder_txt and Path(folder_txt).expanduser().is_dir())
            box = QMessageBox(self)
            box.setWindowTitle("Scan Music Folder First")
            box.setIcon(QMessageBox.Icon.Information)
            box.setText(
                "Spotify playlists only contain song titles and artists.\n\n"
                "Riffle needs a scanned local music folder to match those songs to real "
                "audio file paths for your .m3u / .m3u8 playlist."
            )
            scan_btn = box.addButton(
                "Scan Folder Now" if has_valid_folder else "Choose Folder & Scan...",
                QMessageBox.ButtonRole.AcceptRole,
            )
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() != scan_btn:
                return
            if not has_valid_folder:
                self.choose_folder()
                folder_txt = self.folder_edit.text().strip()
                if not folder_txt or not Path(folder_txt).expanduser().is_dir():
                    return
            self._open_spotify_after_scan = True
            self.start_scan()
            return

        dlg = SpotifyImportDialog(all_tracks, self.settings, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        matched_tracks = dlg.selected_matched_tracks()
        if not matched_tracks:
            return
        pl_name = dlg.playlist_result.name if dlg.playlist_result else "Spotify Playlist"
        if dlg.chosen_action == "crate":
            added, skipped = self._load_tracks_into_crate_with_prompt(matched_tracks, pl_name)
            if added or skipped:
                msg = f"Loaded {added} Spotify match(es) into Crate"
                if skipped:
                    msg += f" ({skipped} duplicates skipped)"
                self.statusBar().showMessage(msg, 4000)
        elif dlg.chosen_action == "playlist":
            self._open_playlist_for_tracks("create", matched_tracks)

    # --- Copy, Verified Move, Move to Trash & Playlist Triggers ---

    def _on_tracks_moved(
        self,
        moved_pairs: list[tuple[str, Path]],
        keep_outside_root: bool = False,
        fallback_root: Optional[Path] = None,
    ):
        moved_lookup: dict[str, str] = {}
        for old_abs, new_dst in moved_pairs:
            new_str = str(new_dst.resolve())
            moved_lookup[old_abs] = new_str
            if old_abs != new_str:
                self._session_move_map[old_abs] = new_str
            # Chain earlier moves (A -> B then B -> C becomes A -> C; drop A -> A after undo)
            for orig_k, cur_v in list(self._session_move_map.items()):
                if cur_v == old_abs:
                    if orig_k == new_str:
                        del self._session_move_map[orig_k]
                    else:
                        self._session_move_map[orig_k] = new_str
        if self._selection_order and moved_lookup:
            remapped_order: list[str] = []
            seen_order: set[str] = set()
            for p in self._selection_order:
                np = moved_lookup.get(p, p)
                if np not in seen_order:
                    seen_order.add(np)
                    remapped_order.append(np)
            self._selection_order = remapped_order
        lib_path = Path(self.library_root) if self.library_root else None
        self.model.apply_moved_paths(
            moved_pairs,
            lib_path,
            keep_outside_root=keep_outside_root,
            fallback_root=fallback_root,
        )
        self.crate_panel.apply_moved_paths(moved_pairs, lib_path)
        if moved_lookup and self._isolate_field == "paths" and self._isolate_value:
            remapped_iso = [
                moved_lookup.get(line.strip(), line.strip())
                for line in self._isolate_value.splitlines()
                if line.strip()
            ]
            self._isolate_value = "\n".join(sorted(set(remapped_iso)))
        if moved_lookup and self._pending_path_sync:
            org_pat = self.settings.value("organize_pattern", "", type=str).strip() or (
                self._inferred_sync_pattern or ""
            )
            org_base = resolve_effective_organize_base(
                self.settings.value("organize_base_dir", "", type=str).strip(),
                self.library_root,
            )
            remapped_sync: set[str] = set()
            for p in self._pending_path_sync:
                np = moved_lookup.get(p, p)
                if org_pat:
                    r = self.model.row_for_path(np)
                    trk = self.model.track_at(r) if r is not None else None
                    if trk is not None and not is_track_path_out_of_sync(
                        trk, org_base, org_pat, require_inside_base=True
                    ):
                        continue
                remapped_sync.add(np)
            self._pending_path_sync = remapped_sync
            self._refresh_tag_to_file_sync_badge()
        self._refresh_filter_combos_from_model()
        self.apply_filters()
        self._refresh_artwork_panel()

    def _on_undo_organize_finished(
        self,
        moved_pairs: list,
        companion_ok: list,
        pruned_dirs: list,
        errors: list,
    ):
        worker = self._undo_organize_worker
        self._undo_organize_worker = None
        if worker is not None:
            worker.wait(3000)
            worker.deleteLater()
        if moved_pairs:
            saved_base = self.settings.value("organize_base_dir", "", type=str).strip()
            fb = Path(saved_base) if saved_base else None
            self._on_tracks_moved(moved_pairs, keep_outside_root=True, fallback_root=fb)
        label = getattr(self, "_undo_organize_label", "Tag → File")
        if errors:
            self._pending_undo_ops.clear()
            QMessageBox.warning(
                self,
                "Undo/Redo Completed with Warnings",
                f"{label}\n\n" + "\n".join(errors[:10]),
            )
        else:
            self.statusBar().showMessage(label, 4000)
        self._refresh_undo_buttons()
        self._drain_pending_undo_ops()

    def _on_undo_copy_finished(
        self,
        trashed_locs_update: dict,
        pruned_dirs: list,
        errors: list,
    ):
        worker = self._undo_copy_worker
        self._undo_copy_worker = None
        if worker is not None:
            worker.wait(3000)
            worker.deleteLater()
        action = self._undo_copy_action
        self._undo_copy_action = None
        was_undo = getattr(self, "_undo_copy_is_undo", True)
        if action is not None and trashed_locs_update:
            action.trashed_locs.update(trashed_locs_update)
        affected_paths = set(trashed_locs_update.keys())
        if affected_paths:
            if was_undo:
                self.proxy.unpin_paths(affected_paths)
                self.model.mark_trashed_paths(affected_paths)
                self.crate_panel.remove_by_paths(affected_paths)
                self._update_refresh_filters_button()
            else:
                self.model.unmark_trashed_paths(affected_paths)
            self.table.viewport().update()
            self.update_stats()
            self._refresh_artwork_panel()
        label = getattr(self, "_undo_copy_label", "Tag → File Copy")
        if errors:
            self._pending_undo_ops.clear()
            QMessageBox.warning(
                self,
                "Undo/Redo Completed with Warnings",
                f"{label}\n\n" + "\n".join(errors[:10]),
            )
        else:
            msg = label
            if pruned_dirs:
                msg += f" ({len(pruned_dirs)} empty folder(s) removed)"
            self.statusBar().showMessage(msg, 4000)
        self._refresh_undo_buttons()
        self._drain_pending_undo_ops()

    def _on_organize_finished(
        self,
        result: OrganizeResult,
        mode: str,
        base_dir: str,
        prune_empty: bool,
        protected_roots: list[str],
    ):
        if result.moved_pairs:
            fb = Path(base_dir) if base_dir else None
            self._on_tracks_moved(result.moved_pairs, keep_outside_root=True, fallback_root=fb)
            if mode == "move":
                for old_abs, new_dst in result.moved_pairs:
                    self._pending_path_sync.discard(old_abs)
                    self._pending_path_sync.discard(str(new_dst.resolve()))
        saved_pat = self.settings.value("organize_pattern", "", type=str).strip()
        if saved_pat:
            self._inferred_sync_pattern = None
            if self._pending_path_sync:
                saved_base = resolve_effective_organize_base(
                    self.settings.value("organize_base_dir", "", type=str).strip(),
                    self.library_root,
                )
                for p in list(self._pending_path_sync):
                    r = self.model.row_for_path(p)
                    trk = self.model.track_at(r) if r is not None else None
                    if trk is not None and not is_track_path_out_of_sync(
                        trk, saved_base, saved_pat, require_inside_base=True
                    ):
                        self._pending_path_sync.discard(p)
        self._refresh_tag_to_file_sync_badge()
        if self.proxy.criteria.audit == "Path Out of Sync (Tag → File)":
            self.apply_filters()
        if mode == "move" and (result.moved_pairs or result.companion_moves):
            track_moves = [(old_abs, str(new_dst.resolve())) for old_abs, new_dst in result.moved_pairs]
            action = FileOrganizeAction(
                label=f"Tag → File ({len(track_moves)} track(s))",
                track_moves=track_moves,
                companion_moves=list(result.companion_moves),
                protected_roots=list(protected_roots),
                prune_empty=prune_empty,
            )
            self._record_undo(action)
        elif mode == "copy" and result.copied_pairs:
            action = FileCopyOrganizeAction(
                label=f"Tag → File Copy ({len(result.copied_pairs)} track(s))",
                copied_pairs=list(result.copied_pairs),
                protected_roots=list(protected_roots),
            )
            self._record_undo(action)

        msg = f"Tag → File: {result.succeeded} organized"
        if result.companion_moves:
            msg += f", {len(result.companion_moves)} companion(s)"
        if result.pruned_dirs:
            msg += f", {len(result.pruned_dirs)} empty folder(s) removed"
        if result.failed:
            msg += f", {result.failed} failed"
        self.statusBar().showMessage(msg, 5000)

    def open_shortcuts_cheatsheet(self):
        dlg = ShortcutCheatsheetDialog(parent=self)
        dlg.exec()

    def open_all_tags_dialog(self, track: Optional[Track] = None, initial_tab: str = "tags"):
        if self._is_undo_worker_busy():
            QMessageBox.information(
                self, "Busy", "Wait for the current tag or file operation to finish."
            )
            return
        if isinstance(track, Track):
            target = track
        elif (
            self._last_active_list == "crate"
            and self.crate_panel.isVisible()
            and self._selected_crate_track() is not None
        ):
            target = self._selected_crate_track()
        else:
            target = self.current_or_first_selected_track()
        if target is None or self.model.is_trashed(target.abs_path):
            QMessageBox.information(
                self, "No Song Selected", "Select a song first to view properties or edit tags."
            )
            return
        lib_path = Path(self.library_root) if self.library_root else None
        if self._last_active_list == "crate" and self.crate_panel.isVisible() and track is None:
            nav_tracks = self.crate_panel.tracks() or [target]
        else:
            sel = self.selected_tracks()
            if len(sel) > 1 and any(t.abs_path == target.abs_path for t in sel):
                nav_tracks = sel
            else:
                nav_tracks = []
                for r in range(self.proxy.rowCount()):
                    trk = self._track_from_proxy_index(self.proxy.index(r, 0))
                    if trk is not None and not self.model.is_trashed(trk.abs_path):
                        nav_tracks.append(trk)
                if not nav_tracks or not any(t.abs_path == target.abs_path for t in nav_tracks):
                    nav_tracks = [target]
        start_idx = next(
            (i for i, t in enumerate(nav_tracks) if t.abs_path == target.abs_path), 0
        )
        try:
            dlg = AllTagsDialog(
                track=target,
                library_root=lib_path,
                before_start_cb=self._release_player_if_affected,
                on_saved_cb=self._on_all_tags_saved,
                track_list=nav_tracks,
                current_index=start_idx,
                initial_tab=initial_tab,
                on_open_folder_cb=self.open_containing_folder,
                parent=self,
            )
        except Exception as exc:
            QMessageBox.critical(self, "Could Not Read Tags", str(exc))
            return
        dlg.exec()

    def _on_all_tags_saved(self, old_track: Track, updated_track: Track, action: RawTagEditAction):
        # Record core field diffs into Edited This Session markers
        core_before: dict[str, str] = {}
        for field_name in (
            *TrackTableModel.COLUMN_TO_TAG_FIELD.values(),
            *TrackTableModel.RG_COLUMN_TO_FIELD.values(),
        ):
            old_v = TrackTableModel._field_value_for_track(old_track, field_name)
            new_v = TrackTableModel._field_value_for_track(updated_track, field_name)
            if old_v != new_v:
                core_before[field_name] = old_v
        if core_before:
            action.before_core_tags = dict(core_before)
            self.model.record_session_tag_edits(
                {old_track.abs_path: core_before}, [(old_track.abs_path, updated_track)]
            )
        self._record_undo(action)
        self._pin_edited_tracks_if_filtered([(old_track.abs_path, updated_track)])
        self.model.apply_updated_tracks([(old_track.abs_path, updated_track)])
        self.crate_panel.apply_updated_tracks([(old_track.abs_path, updated_track)])
        self._update_path_sync_after_tag_edits(
            {old_track.abs_path: old_track}, [(old_track.abs_path, updated_track)]
        )
        self._refresh_filter_combos_from_model()
        self.proxy.invalidate()
        self.update_stats()
        self._refresh_artwork_panel()
        self.statusBar().showMessage(f"Saved tags for {Path(updated_track.abs_path).name}", 3500)

    def _candidate_organize_patterns(self) -> list[str]:
        raw = self.settings.value("organize_presets", [])
        presets: list[str] = []
        if isinstance(raw, list):
            presets = [str(p).strip() for p in raw if str(p).strip()]
        elif isinstance(raw, str) and raw.strip():
            presets = [raw.strip()]
        for dp in DEFAULT_PATTERNS:
            if dp not in presets:
                presets.append(dp)
        return presets

    def _live_pending_path_sync_tracks(self) -> list[Track]:
        if not self._pending_path_sync:
            return []
        live: list[Track] = []
        stale: list[str] = []
        for p in list(self._pending_path_sync):
            r = self.model.row_for_path(p)
            if r is None or self.model.is_trashed(p):
                stale.append(p)
                continue
            trk = self.model.track_at(r)
            if trk is None:
                stale.append(p)
            else:
                live.append(trk)
        for p in stale:
            self._pending_path_sync.discard(p)
        return live

    def _refresh_tag_to_file_sync_badge(self):
        pending = self._live_pending_path_sync_tracks()
        n = len(pending)
        if n > 0:
            self.tag_to_file_btn.setText(f"Tag → File ({n})")
            pal = self.palette()
            pal.setColor(QPalette.ColorRole.ButtonText, QColor(217, 119, 6))
            self.tag_to_file_btn.setPalette(pal)
            f = self.tag_to_file_btn.font()
            f.setBold(True)
            self.tag_to_file_btn.setFont(f)
            self.tag_to_file_btn.setToolTip(
                f"{n} edited track(s) no longer match your Tag → File pattern.\n"
                "Click to review & organize them, or use the arrow menu.\n\n"
                + self._ttf_default_tooltip
            )
            self.ttf_sync_out_of_sync_act.setText(
                f"Organize {n} Out-of-Sync Edited Track(s)..."
            )
            self.ttf_sync_out_of_sync_act.setVisible(True)
            self.ttf_dismiss_sync_act.setVisible(True)
            self.ttf_sync_sep.setVisible(True)
        else:
            self.tag_to_file_btn.setText("Tag → File")
            self.tag_to_file_btn.setPalette(QPalette())
            f = self.tag_to_file_btn.font()
            f.setBold(False)
            self.tag_to_file_btn.setFont(f)
            self.tag_to_file_btn.setToolTip(self._ttf_default_tooltip)
            self.ttf_sync_out_of_sync_act.setVisible(False)
            self.ttf_dismiss_sync_act.setVisible(False)
            self.ttf_sync_sep.setVisible(False)
            self._inferred_sync_pattern = None

    def _update_path_sync_after_tag_edits(
        self,
        old_tracks_by_path: dict[str, Track],
        updated_pairs: list[tuple[str, Track]],
    ):
        org_pattern = self.settings.value("organize_pattern", "", type=str).strip()
        org_base = self.settings.value("organize_base_dir", "", type=str).strip()
        candidates = self._candidate_organize_patterns() if not org_pattern else DEFAULT_PATTERNS
        eff_pat = org_pattern or (self._inferred_sync_pattern or "")
        eff_base = resolve_effective_organize_base(org_base, self.library_root)

        for old_abs, new_trk in updated_pairs:
            old_trk = old_tracks_by_path.get(old_abs)
            out_of_sync, detected = check_edited_track_path_sync(
                old_trk,
                new_trk,
                organize_pattern=org_pattern,
                organize_base_dir=org_base,
                library_root=self.library_root,
                candidate_patterns=candidates,
            )
            if out_of_sync:
                self._pending_path_sync.add(new_trk.abs_path)
                if detected and not org_pattern:
                    self._inferred_sync_pattern = detected
                    eff_pat = detected
            elif new_trk.abs_path in self._pending_path_sync:
                # Only clear an already-pending track if its path is actually back in sync
                if not eff_pat or not is_track_path_out_of_sync(
                    new_trk, eff_base, eff_pat, require_inside_base=True
                ):
                    self._pending_path_sync.discard(new_trk.abs_path)

        self._refresh_tag_to_file_sync_badge()

    def dismiss_path_sync_reminder(self):
        self._pending_path_sync.clear()
        self._inferred_sync_pattern = None
        self._refresh_tag_to_file_sync_badge()
        self.statusBar().showMessage("Dismissed Tag → File path-sync reminder.", 3000)

    def open_tag_to_file_for_out_of_sync(self, _checked: bool = False, *, warning_banner: str = ""):
        if self._is_undo_worker_busy():
            QMessageBox.information(
                self, "Busy", "Wait for the current tag or file operation to finish."
            )
            return
        pending = self._live_pending_path_sync_tracks()
        if not pending:
            self._refresh_tag_to_file_sync_badge()
            QMessageBox.information(
                self,
                "All Synced",
                "All edited tracks currently match your Tag → File pattern.",
            )
            return
        org_pattern = self.settings.value("organize_pattern", "", type=str).strip()
        eff_base = resolve_effective_organize_base(
            self.settings.value("organize_base_dir", "", type=str).strip(),
            self.library_root,
        )
        init_pat = self._inferred_sync_pattern if not org_pattern else None
        if warning_banner:
            banner = warning_banner
        elif init_pat:
            banner = (
                f"Showing {len(pending)} edited track(s). Detected naming pattern from "
                "existing paths — review before applying."
            )
        else:
            banner = (
                f"Showing {len(pending)} edited track(s) whose folders or filenames no longer "
                "match your Tag → File pattern."
            )
        dlg = TagToFileDialog(
            tracks=pending,
            settings=self.settings,
            library_root=self.library_root,
            warning_banner=banner,
            initial_pattern=init_pat,
            initial_base_dir=eff_base,
            before_start_cb=self._release_player_if_affected,
            on_organized_cb=self._on_organize_finished,
            parent=self,
        )
        dlg.exec()

    def open_tag_to_file_dialog(self, warning_banner: str = ""):
        if self._is_undo_worker_busy():
            QMessageBox.information(
                self, "Busy", "Wait for the current tag or file operation to finish."
            )
            return
        tracks = self.selected_tracks()
        if not tracks:
            QMessageBox.information(self, "No Selection", "Select one or more songs first.")
            return
        dlg = TagToFileDialog(
            tracks=tracks,
            settings=self.settings,
            library_root=self.library_root,
            warning_banner=warning_banner,
            before_start_cb=self._release_player_if_affected,
            on_organized_cb=self._on_organize_finished,
            parent=self,
        )
        dlg.exec()

    def _prompt_tag_to_file_scope(self, n_pending: int, n_selected: int) -> str:
        """Asks whether to organize out-of-sync edited songs or currently selected songs.

        Returns 'pending', 'selected', or '' if dismissed via Esc / window close.
        """
        dlg = QDialog(self)
        dlg.setWindowTitle("Tag → File")
        dlg.setModal(True)
        choice = [""]

        root = QVBoxLayout(dlg)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        body = QHBoxLayout()
        body.setSpacing(12)
        icon_lbl = QLabel(dlg)
        icon_lbl.setPixmap(
            self.style()
            .standardIcon(QStyle.StandardPixmap.SP_MessageBoxQuestion)
            .pixmap(32, 32)
        )
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignTop)
        body.addWidget(icon_lbl)

        msg_lbl = QLabel(
            f"You have {n_pending} out-of-sync edited song{'s' if n_pending != 1 else ''}, "
            f"and {n_selected} song{'s' if n_selected != 1 else ''} selected.\n\n"
            "Which songs would you like to organize?",
            dlg,
        )
        msg_lbl.setWordWrap(True)
        body.addWidget(msg_lbl, 1)
        root.addLayout(body)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        pending_btn = QPushButton(f"Out-of-Sync Edited ({n_pending})", dlg)
        pending_btn.setDefault(True)
        selected_btn = QPushButton(f"Selected Songs ({n_selected})", dlg)

        def _pick(val: str):
            choice[0] = val
            dlg.accept()

        pending_btn.clicked.connect(lambda: _pick("pending"))
        selected_btn.clicked.connect(lambda: _pick("selected"))
        btn_row.addWidget(pending_btn)
        btn_row.addWidget(selected_btn)
        root.addLayout(btn_row)

        dlg.exec()
        return choice[0]

    def run_quick_tag_to_file(self, _checked: bool = False, *, confirm: bool = True):
        tracks = self.selected_tracks()
        pending = self._live_pending_path_sync_tracks()
        if not tracks and not pending:
            QMessageBox.information(self, "No Selection", "Select one or more songs first.")
            return
        if self._is_undo_worker_busy():
            QMessageBox.information(
                self, "Busy", "Wait for the current tag or file operation to finish."
            )
            return

        pattern = self.settings.value("organize_pattern", "", type=str).strip()
        org_base = self.settings.value("organize_base_dir", "", type=str).strip()
        selected_base_dir = org_base or self.library_root
        pending_base_dir = resolve_effective_organize_base(org_base, self.library_root)
        always_preview = self.settings.value("organize_always_preview", False, type=bool)

        if not pattern or (
            not is_absolute_pattern(pattern) and not (selected_base_dir or pending_base_dir)
        ):
            if pending:
                if not tracks or {t.abs_path for t in tracks} == {t.abs_path for t in pending}:
                    self.open_tag_to_file_for_out_of_sync()
                    return
                if confirm:
                    choice = self._prompt_tag_to_file_scope(len(pending), len(tracks))
                    if choice == "pending":
                        self.open_tag_to_file_for_out_of_sync()
                        return
                    if choice != "selected":
                        return
            self.open_tag_to_file_dialog(
                warning_banner="Set your Library Folder and Naming Pattern first, then click Apply."
            )
            return

        collision = self.settings.value("organize_collision_policy", "skip", type=str)
        move_comp = self.settings.value("organize_move_companions", True, type=bool)
        prune_empty = self.settings.value("organize_prune_empty", True, type=bool)

        using_pending = False
        base_dir = selected_base_dir
        plan = None

        if not tracks:
            using_pending = True
            tracks = pending
            base_dir = pending_base_dir
        else:
            plan = build_organize_plan(
                tracks=tracks,
                base_dir=selected_base_dir,
                pattern=pattern,
                mode="move",
                collision_policy=collision,
                move_companions=move_comp,
            )
            if pending:
                sel_paths = {t.abs_path for t in tracks}
                pend_paths = {t.abs_path for t in pending}
                if sel_paths == pend_paths:
                    using_pending = True
                    base_dir = pending_base_dir
                    if base_dir != selected_base_dir:
                        plan = None
                elif plan.actionable_count == 0 and not plan.has_warnings:
                    using_pending = True
                    tracks = pending
                    base_dir = pending_base_dir
                    plan = None
                elif confirm:
                    choice = self._prompt_tag_to_file_scope(len(pending), len(tracks))
                    if choice == "pending":
                        using_pending = True
                        tracks = pending
                        base_dir = pending_base_dir
                        plan = None
                    elif choice != "selected":
                        return

        if always_preview:
            if using_pending:
                self.open_tag_to_file_for_out_of_sync()
            else:
                self.open_tag_to_file_dialog()
            return

        if plan is None:
            plan = build_organize_plan(
                tracks=tracks,
                base_dir=base_dir,
                pattern=pattern,
                mode="move",
                collision_policy=collision,
                move_companions=move_comp,
            )

        if plan.has_warnings:
            n_missing = sum(1 for it in plan.items if it.status == "missing_tag")
            n_conflict = sum(1 for it in plan.items if it.status == "conflict")
            n_err = sum(1 for it in plan.items if it.status == "error")
            reasons: list[str] = []
            if n_missing:
                reasons.append(f"{n_missing} track(s) with missing tags")
            if n_conflict:
                reasons.append(f"{n_conflict} filename conflict(s)")
            if n_err:
                reasons.append(f"{n_err} error(s)")
            warn_msg = (
                "Quick Tag → File paused for review: "
                + ", ".join(reasons)
                + ". Fix tags or review unchecked rows before applying."
            )
            if using_pending:
                self.open_tag_to_file_for_out_of_sync(warning_banner=warn_msg)
            else:
                self.open_tag_to_file_dialog(warning_banner=warn_msg)
            return

        if plan.actionable_count == 0:
            self.statusBar().showMessage(
                "All selected tracks already match your Tag → File pattern.", 4000
            )
            return

        has_space, req_b, free_b = check_organize_disk_space(plan, "move")
        if not has_space:
            QMessageBox.warning(
                self,
                "Insufficient Disk Space",
                f"Not enough free disk space at destination.\n\n"
                f"Required: {format_size(req_b)}\nAvailable: {format_size(free_b)}",
            )
            return

        active_tracks = [
            it.track
            for it in plan.items
            if it.enabled and it.status in {"move", "rename"}
        ]
        if confirm:
            n_move = sum(1 for it in plan.items if it.enabled and it.status == "move")
            n_rename = sum(1 for it in plan.items if it.enabled and it.status == "rename")
            action_parts: list[str] = []
            if n_move:
                action_parts.append(f"Move <b>{n_move}</b>")
            if n_rename:
                action_parts.append(f"Rename <b>{n_rename}</b>")
            action_summary = " &amp; ".join(action_parts) + " track(s)"
            dest_display = base_dir if not is_absolute_pattern(pattern) else pattern

            extras: list[str] = []
            if move_comp:
                extras.append("Move companion files")
            if prune_empty:
                extras.append("Remove emptied source folders")
            extras_html = (
                "<br>Options: " + " · ".join(extras)
                if extras
                else ""
            )

            actionable_items = [
                it for it in plan.items if it.enabled and it.status in {"move", "rename"}
            ]
            preview_base = "" if is_absolute_pattern(pattern) else _resolve_base_dir(base_dir)
            preview_lines: list[str] = []
            for it in actionable_items[:5]:
                src_d = format_display_path(it.src, preview_base)
                dst_d = format_display_path(it.dst, preview_base) if it.dst is not None else "—"
                b_html, a_html = build_path_diff_html(src_d, dst_d)
                preview_lines.append(f"• {b_html}<br>&nbsp;&nbsp;→ {a_html}")
            if len(actionable_items) > 5:
                preview_lines.append(f"<i>… and {len(actionable_items) - 5} more (click Open Preview to inspect all)</i>")
            preview_html = (
                "<br><br><div style='font-size:12px;'>" + "<br>".join(preview_lines) + "</div>"
                if preview_lines
                else ""
            )

            confirm_box = QMessageBox(self)
            confirm_box.setIcon(QMessageBox.Icon.Information)
            confirm_box.setWindowTitle("Quick Tag → File")
            confirm_box.setTextFormat(Qt.TextFormat.RichText)
            confirm_box.setText(
                f"{action_summary} into:<br>"
                f"<b style='color:#935dc9; font-size:13px;'>{html.escape(dest_display)}</b>"
                f"<br><br>Pattern: <code>{html.escape(pattern)}</code>"
                f"{extras_html}"
                f"{preview_html}"
            )
            proceed_btn = confirm_box.addButton("Proceed", QMessageBox.ButtonRole.AcceptRole)
            preview_btn = confirm_box.addButton("Open Preview...", QMessageBox.ButtonRole.ActionRole)
            cancel_btn = confirm_box.addButton(QMessageBox.StandardButton.Cancel)
            confirm_box.setDefaultButton(proceed_btn)
            confirm_box.exec()

            clicked = confirm_box.clickedButton()
            if clicked == preview_btn:
                if using_pending:
                    self.open_tag_to_file_for_out_of_sync()
                else:
                    self.open_tag_to_file_dialog()
                return
            if clicked != proceed_btn:
                return

        self._release_player_if_affected(active_tracks)

        protected: list[Path] = []
        if self.library_root:
            protected.append(Path(self.library_root))
        if base_dir:
            protected.append(Path(base_dir))

        self._quick_org_base_dir = base_dir
        self._quick_org_prune = prune_empty
        self._quick_org_protected = [str(p) for p in protected]

        self._organize_prog = self._make_progress_dialog(
            "Tag → File", "Organizing files from tags...", max(1, len(active_tracks)), auto_close=False
        )

        self.organize_worker = OrganizeWorker(
            plan=plan,
            mode="move",
            prune_empty=prune_empty,
            protected_roots=protected,
        )
        self.organize_worker.progress.connect(self._on_quick_organize_progress)
        self._organize_prog.canceled.connect(self.organize_worker.cancel)
        self.organize_worker.finished_organize.connect(self._on_quick_organize_finished)
        self.organize_worker.start()

    def _on_quick_organize_progress(self, current: int, _total: int, stage: str, filename: str):
        if self._organize_prog is not None:
            self._organize_prog.setValue(current)
            self._organize_prog.setLabelText(f"{stage}: {filename}")

    def _on_quick_organize_finished(self, result: OrganizeResult):
        worker = self.organize_worker
        self.organize_worker = None
        if worker is not None:
            worker.wait(3000)
            worker.deleteLater()
        if self._organize_prog is not None:
            try:
                self._organize_prog.canceled.disconnect()
            except TypeError:
                pass
            self._organize_prog.close()
            self._organize_prog.deleteLater()
            self._organize_prog = None

        self._on_organize_finished(
            result=result,
            mode="move",
            base_dir=getattr(self, "_quick_org_base_dir", ""),
            prune_empty=getattr(self, "_quick_org_prune", True),
            protected_roots=getattr(self, "_quick_org_protected", []),
        )
        if result.errors:
            QMessageBox.warning(
                self,
                "Tag → File Completed with Warnings",
                "\n".join(result.errors[:10]),
            )
        self._drain_pending_undo_ops()

    def _update_select_all_label(self, alt_held: bool):
        want = "Deselect All" if alt_held else "Select All"
        if self.select_all_btn.text() != want:
            self.select_all_btn.setText(want)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Alt:
            self._update_select_all_label(True)
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Alt:
            self._update_select_all_label(False)
        super().keyReleaseEvent(event)

    def _on_select_all_clicked(self):
        if QApplication.keyboardModifiers() & Qt.KeyboardModifier.AltModifier:
            self.deselect_all_tracks()
        else:
            self.table.selectAll()

    def deselect_all_tracks(self):
        self.table.clearSelection()
        self.table.setCurrentIndex(QModelIndex())
        self.update_stats()
        self._refresh_artwork_panel()

    def _on_tracks_trashed(self, trashed_paths: list[str]):
        removed = set(trashed_paths)
        self.proxy.unpin_paths(removed)
        self.model.mark_trashed_paths(removed)
        self.crate_panel.remove_by_paths(removed)
        self._update_refresh_filters_button()
        self.table.clearSelection()
        self.table.setCurrentIndex(QModelIndex())
        self.table.viewport().update()
        self.update_stats()
        self._refresh_artwork_panel()

    def _open_transfer_for_tracks(self, mode: str, tracks: list[Track]):
        if self._is_undo_worker_busy():
            QMessageBox.information(
                self, "Busy", "Please wait for the current file or tag operation to finish."
            )
            return
        if not tracks:
            QMessageBox.information(self, "No Selection", "Select one or more songs first.")
            return
        dlg = TransferDialog(
            tracks=tracks,
            settings=self.settings,
            mode=mode,
            before_start_cb=self._release_player_if_affected,
            on_moved_cb=self._on_tracks_moved if mode == "move" else None,
            parent=self,
        )
        dlg.exec()

    def _open_playlist_for_tracks(
        self,
        mode: str,
        tracks: list[Track],
        loaded_playlist_path: Optional[Path] = None,
        default_update_action: str = "append",
    ):
        if not tracks:
            QMessageBox.information(self, "No Selection", "Select one or more songs first.")
            return
        dlg = PlaylistDialog(
            mode=mode,
            selected_tracks=tracks,
            all_tracks=self.model.active_tracks(),
            library_root=self.library_root,
            settings=self.settings,
            parent=self,
            loaded_playlist_path=loaded_playlist_path,
            default_update_action=default_update_action,
        )
        action_verb = "Update Playlist" if mode == "update" else "Overwrite Playlist"
        dlg.file_overwritten.connect(
            lambda p, before_b, after_b: self._record_undo(
                PlaylistFileAction(
                    label=f"{action_verb} {p.name}",
                    path=p,
                    before_bytes=before_b,
                    after_bytes=after_b,
                )
            )
        )
        dlg.exec()

    def open_transfer_dialog(self, mode: str = "copy"):
        tracks = self.selected_tracks()
        if not tracks:
            QMessageBox.information(self, "No Selection", "Select one or more songs in the table first.")
            return
        self._open_transfer_for_tracks(mode, tracks)

    def open_copy_dialog(self):
        self.open_transfer_dialog("copy")

    def open_playlist_dialog(self, mode: str):
        tracks = self.selected_tracks()
        if not tracks:
            QMessageBox.information(self, "No Selection", "Select one or more songs in the table first.")
            return
        self._open_playlist_for_tracks(mode, tracks)

    def open_playlist_path_editor(self):
        dlg = PlaylistPathEditorDialog(self.settings, self)
        dlg.file_overwritten.connect(
            lambda p, before_b, after_b: self._record_undo(
                PlaylistFileAction(
                    label=f"Edit Paths in {p.name}",
                    path=p,
                    before_bytes=before_b,
                    after_bytes=after_b,
                )
            )
        )
        dlg.exec()

    def open_playlist_repair_dialog(self):
        dlg = RefreshPlaylistDialog(
            library_tracks=self.model.active_tracks(),
            library_root=self.library_root or None,
            settings=self.settings,
            move_map=self._session_move_map,
            initial_playlist_path=self._loaded_crate_playlist_path,
            parent=self,
        )
        dlg.file_overwritten.connect(
            lambda p, before_b, after_b: self._record_undo(
                PlaylistFileAction(
                    label=f"Repair Paths in {p.name}",
                    path=p,
                    before_bytes=before_b,
                    after_bytes=after_b,
                )
            )
        )
        dlg.exec()

    def trash_selected_tracks(self):
        if self._is_undo_worker_busy():
            QMessageBox.information(
                self, "Busy", "Please wait for the current file or tag operation to finish."
            )
            return
        tracks = self.selected_tracks()
        if not tracks:
            QMessageBox.information(self, "No Selection", "Select one or more songs in the table first.")
            return

        total_bytes = sum(t.size for t in tracks)
        preview_names = "\n".join(f"• {Path(t.abs_path).name}" for t in tracks[:6])
        if len(tracks) > 6:
            preview_names += f"\n… and {len(tracks) - 6} more"

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Move Songs to Trash")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(
            f"Move <b>{len(tracks)}</b> song(s) (<b>{format_size(total_bytes)}</b>) to Trash?<br><br>"
            f"{html.escape(preview_names).replace(chr(10), '<br>')}<br><br>"
            "You can undo this with <b>Ctrl+Z</b> (restores files and any deleted empty folders) "
            "or restore manually from your system Trash."
        )
        prune_cb = QCheckBox("Delete parent folders if they become 100% empty")
        prune_cb.setToolTip(
            "Strictly removes only 100% empty folders — never touches your library root, "
            "home folder, mount points, or folders with remaining files."
        )
        prune_cb.setChecked(self.settings.value("trash_prune_empty", False, type=bool))
        box.setCheckBox(prune_cb)
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return

        self._pending_trash_prune_empty = prune_cb.isChecked()
        self.settings.setValue("trash_prune_empty", self._pending_trash_prune_empty)
        self.settings.sync()

        if self.trash_worker and self.trash_worker.isRunning():
            return

        self._release_player_if_affected(tracks)

        self._trash_prog = self._make_progress_dialog(
            "Moving to Trash", "Moving songs to Trash...", len(tracks), auto_close=False
        )

        self.trash_worker = TrashWorker(tracks)
        self.trash_worker.progress.connect(self._on_trash_worker_progress)
        self._trash_prog.canceled.connect(self.trash_worker.cancel)
        self.trash_worker.finished_trash.connect(self._on_trash_worker_finished)
        self.trash_worker.start()

    def _on_trash_worker_progress(self, current: int, _total: int, filename: str):
        if hasattr(self, "_trash_prog") and self._trash_prog is not None:
            self._trash_prog.setValue(current)
            self._trash_prog.setLabelText(f"Moving to Trash: {filename}")

    def _on_trash_worker_finished(
        self,
        trashed: int,
        failed: int,
        errors: list,
        trashed_paths: list,
    ):
        if hasattr(self, "_trash_prog") and self._trash_prog is not None:
            self._trash_prog.canceled.disconnect()
            self._trash_prog.close()
            self._trash_prog.deleteLater()
            self._trash_prog = None

        worker = self.trash_worker
        self.trash_worker = None
        trashed_pairs = list(worker.trashed_pairs) if worker is not None else []
        if worker is not None:
            worker.wait(3000)
            worker.deleteLater()
        prune_empty = bool(getattr(self, "_pending_trash_prune_empty", False))
        protected = [Path(self.library_root)] if self.library_root else []
        pruned_dirs: list[Path] = []
        if trashed_paths:
            removed_set = set(trashed_paths)
            crate_before = self.crate_panel.tracks()
            crate_affected = any(t.abs_path in removed_set for t in crate_before)
            self._on_tracks_trashed(trashed_paths)
            if prune_empty:
                pruned_dirs = prune_empty_dirs(
                    [Path(p).parent for p in trashed_paths],
                    protected_roots=protected,
                )
            if trashed_pairs:
                self._record_undo(
                    TrashFilesAction(
                        label=f"Move {len(trashed_pairs)} song(s) to Trash",
                        trashed_pairs=trashed_pairs,
                        prune_empty=prune_empty,
                        protected_roots=[str(p) for p in protected],
                        crate_before=crate_before if crate_affected else None,
                    )
                )

        summary = f"Moved to Trash: {trashed}"
        if pruned_dirs:
            summary += f"  |  Removed {len(pruned_dirs)} empty folder(s)"
        if failed:
            summary += f"  |  Failed: {failed}"
        if errors:
            QMessageBox.warning(
                self,
                "Trash Completed with Warnings",
                summary + "\n\n" + "\n".join(errors[:10]),
            )
        else:
            self.statusBar().showMessage(summary, 4000)
        self._drain_pending_undo_ops()


def load_app_icon() -> QIcon:
    app_root = Path(__file__).resolve().parent.parent
    for folder in (app_root / "assets", app_root):
        for name in ("Riffle_Icon.png", "Riffle_Icon.jpg", "Riffle_Icon.jpeg"):
            icon_path = folder / name
            if icon_path.is_file():
                return QIcon(str(icon_path))
    return QIcon.fromTheme("riffle")


def _apply_breeze_light_theme(app: QApplication) -> None:
    """Apply KDE Plasma's Breeze Light palette on non-Linux platforms and Linux AppImages."""
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#eff0f1"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#232629"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#f7f7f7"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#fcfcfc"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#232629"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#7f8c8d"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#232629"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#fcfcfc"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#232629"))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Link, QColor("#2980b9"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#3daee9"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#fcfcfc"))
    pal.setColor(QPalette.ColorRole.Light, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Midlight, QColor("#dfe2e5"))
    pal.setColor(QPalette.ColorRole.Mid, QColor("#bdc3c7"))
    pal.setColor(QPalette.ColorRole.Dark, QColor("#95a5a6"))
    pal.setColor(QPalette.ColorRole.Shadow, QColor("#7f8c8d"))

    disabled_text = QColor("#9da4ab")
    disabled_bg = QColor("#e3e5e7")
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, disabled_text)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, disabled_text)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, disabled_text)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Base, disabled_bg)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button, disabled_bg)

    app.setPalette(pal)


_APPIMAGE_BREEZE_QSS = """
QPushButton {
    background-color: #fcfcfc;
    border: 1px solid #bdc3c7;
    border-radius: 4px;
    padding: 3px 7px;
}
QPushButton:hover {
    border-color: #3daee9;
    background-color: #f4fafe;
}
QPushButton:pressed, QPushButton:checked {
    background-color: #d8effb;
    border-color: #2980b9;
}
QPushButton:focus {
    border-color: #3daee9;
}
QPushButton:disabled {
    background-color: #e6e8ea;
    border-color: #d0d4d8;
    color: #9da4ab;
}

QToolButton {
    background-color: #fcfcfc;
    border: 1px solid #bdc3c7;
    border-radius: 4px;
    padding: 3px 5px;
}
QToolButton:hover {
    border-color: #3daee9;
    background-color: #f4fafe;
}
QToolButton:pressed, QToolButton:checked {
    background-color: #d8effb;
    border-color: #2980b9;
}
QToolButton:disabled {
    background-color: #e6e8ea;
    border-color: #d0d4d8;
    color: #9da4ab;
}
QToolButton[popupMode="1"] {
    padding: 3px 20px 3px 7px;
}
QToolButton::menu-button {
    border: none;
    border-left: 1px solid #d5d9dd;
    border-top-right-radius: 3px;
    border-bottom-right-radius: 3px;
    width: 16px;
}
QToolButton::menu-button:hover {
    background-color: rgba(61, 174, 233, 0.16);
}
QToolButton[autoRaise="true"] {
    background-color: transparent;
    border: 1px solid transparent;
}
QToolButton[autoRaise="true"]:hover {
    background-color: rgba(61, 174, 233, 0.14);
    border-color: #3daee9;
}
QToolButton[autoRaise="true"]:pressed, QToolButton[autoRaise="true"]:checked {
    background-color: rgba(61, 174, 233, 0.24);
    border-color: #3daee9;
}
QToolButton[autoRaise="true"]:disabled {
    background-color: transparent;
    border-color: transparent;
    color: #9da4ab;
}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {
    background-color: #ffffff;
    border: 1px solid #bdc3c7;
    border-radius: 4px;
    padding: 3px 6px;
    selection-background-color: #3daee9;
    selection-color: #ffffff;
}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover,
QPlainTextEdit:hover, QTextEdit:hover {
    border-color: #93cee9;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QPlainTextEdit:focus, QTextEdit:focus {
    border-color: #3daee9;
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QPlainTextEdit:disabled, QTextEdit:disabled {
    background-color: #e6e8ea;
    color: #9da4ab;
}
QComboBox {
    padding-right: 20px;
}

QTableView, QTreeView, QListView {
    background-color: #ffffff;
    alternate-background-color: #f7f8f9;
    border: 1px solid #cfd5d9;
    border-radius: 3px;
    selection-background-color: #3daee9;
    selection-color: #ffffff;
    gridline-color: #e6e9ec;
}
QHeaderView::section {
    background-color: #eff0f1;
    color: #232629;
    border: none;
    border-right: 1px solid #d5d9dd;
    border-bottom: 1px solid #c5cbd0;
    padding: 4px 6px;
}
QHeaderView::section:hover {
    background-color: #e3e6e9;
}

QTabWidget::pane {
    border: 1px solid #cfd5d9;
    border-radius: 3px;
    background-color: #eff0f1;
}
QTabBar::tab {
    background-color: #e5e7e9;
    color: #4d5359;
    border: 1px solid #cfd5d9;
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    padding: 5px 12px;
    margin-right: 2px;
}
QTabBar::tab:selected {
    background-color: #fcfcfc;
    color: #232629;
    border-top: 2px solid #3daee9;
}
QTabBar::tab:hover:!selected {
    background-color: #eef5fa;
}

QMenuBar {
    background-color: #eff0f1;
    border-bottom: 1px solid #d5d9dd;
}
QMenuBar::item {
    padding: 4px 8px;
    border-radius: 3px;
}
QMenuBar::item:selected {
    background-color: rgba(61, 174, 233, 0.20);
}
QMenu {
    background-color: #fcfcfc;
    border: 1px solid #bdc3c7;
    border-radius: 4px;
    padding: 4px 4px;
}
QMenu::icon {
    padding-left: 8px;
}
QMenu::item {
    padding: 5px 24px 5px 28px;
    border-radius: 3px;
}
QMenu::item:selected {
    background-color: #3daee9;
    color: #ffffff;
}
QMenu::item:disabled {
    color: #9da4ab;
}
QMenu::separator {
    height: 1px;
    background-color: #dfe2e5;
    margin: 4px 8px;
}

QGroupBox {
    border: 1px solid #cfd5d9;
    border-radius: 4px;
    margin-top: 8px;
    padding-top: 6px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
    color: #4d5359;
}

QProgressBar {
    border: 1px solid #bdc3c7;
    border-radius: 4px;
    background-color: #e5e7e9;
    text-align: center;
    min-height: 14px;
}
QProgressBar::chunk {
    background-color: #3daee9;
    border-radius: 3px;
}

QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #c0c6cc;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #3daee9;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
    height: 0px;
}

QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: #c0c6cc;
    border-radius: 4px;
    min-width: 24px;
}
QScrollBar::handle:horizontal:hover {
    background: #3daee9;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: transparent;
    width: 0px;
}

QSplitter::handle {
    background-color: #dfe2e5;
}
QSplitter::handle:hover {
    background-color: #3daee9;
}

QToolTip {
    background-color: #fcfcfc;
    color: #232629;
    border: 1px solid #bdc3c7;
    border-radius: 3px;
    padding: 3px 6px;
}
"""


def _apply_appimage_breeze_style(app: QApplication) -> None:
    """Apply a modern KDE Breeze Light look when running inside a Linux AppImage."""
    app.setStyle("Fusion")
    _apply_breeze_light_theme(app)
    app.setStyleSheet(_APPIMAGE_BREEZE_QSS)
    if not QIcon.themeName() and Path("/usr/share/icons/breeze").is_dir():
        paths = list(QIcon.themeSearchPaths())
        if "/usr/share/icons" not in paths:
            paths.insert(0, "/usr/share/icons")
        QIcon.setThemeSearchPaths(paths)
        QIcon.setThemeName("breeze")


def main():
    app = QApplication(sys.argv)
    if sys.platform != "linux":
        app.setStyle("Fusion")
        _apply_breeze_light_theme(app)
    elif os.environ.get("APPIMAGE"):
        _apply_appimage_breeze_style(app)
    app.setDesktopFileName("Riffle")

    icon = load_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    window = MainWindow()
    if not icon.isNull():
        window.setWindowIcon(icon)
    app.aboutToQuit.connect(window._save_ui_state)

    # Allow clean Ctrl+C exit from terminal while flushing UI settings & stopping workers
    signal.signal(signal.SIGINT, lambda *_: window.close())
    sig_timer = QTimer()
    sig_timer.start(400)
    sig_timer.timeout.connect(lambda: None)

    window.show_with_saved_state()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
