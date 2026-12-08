import sys

sys.dont_write_bytecode = True

import dataclasses
import html
import re
import signal
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlencode

from PyQt6.QtCore import (
    QAbstractTableModel,
    QByteArray,
    QDir,
    QEvent,
    QModelIndex,
    QObject,
    QRect,
    QSettings,
    QSize,
    QSortFilterProxyModel,
    QStringListModel,
    Qt,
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
    QDragEnterEvent,
    QDropEvent,
    QFileSystemModel,
    QIcon,
    QImage,
    QIntValidator,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPalette,
    QPixmap,
    QResizeEvent,
    QShortcut,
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
    QTableView,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from riffle.file_ops import TransferWorker, TrashWorker, check_disk_space, is_inside_folder
from riffle.player import ElidedLabel, PreviewPlayerBar
from riffle.playlist import (
    analyze_playlist_update,
    append_to_playlist,
    create_playlist,
    detect_playlist_settings,
    format_track_path,
    inspect_playlist_entries,
    resolve_playlist_tracks,
    rewrite_playlist_lines,
    save_rewritten_playlist,
)
from riffle.scanner import ScanWorker, Track
from riffle.tag_editor import (
    ArtworkPayload,
    MetadataWriteWorker,
    extract_track_artwork,
    prepare_artwork_payload,
)

UNTAGGED_FILTER = "<Untagged>"
QUERY_TOKEN_RE = re.compile(r'(-?)"([^"]*)"|(\S+)')

ARTWORK_MIN_RECOMMENDED_PX = 500
ARTWORK_MAX_RECOMMENDED_PX = 3000
ARTWORK_MAX_RECOMMENDED_BYTES = 2 * 1024 * 1024  # 2 MiB

KNOWN_LANGUAGES: tuple[str, ...] = (
    "English",
    "Bangla",
    "Hindi",
    "Urdu",
    "Instrumental",
    "Arabic",
    "Persian",
    "Punjabi",
    "Tamil",
    "Telugu",
    "Malayalam",
    "Kannada",
    "Marathi",
    "Gujarati",
    "Assamese",
    "Odia",
    "Nepali",
    "Sinhala",
    "Spanish",
    "French",
    "German",
    "Italian",
    "Portuguese",
    "Russian",
    "Japanese",
    "Korean",
    "Chinese",
    "Mandarin",
    "Cantonese",
    "Turkish",
    "Afrikaans",
    "Albanian",
    "Amharic",
    "Armenian",
    "Azerbaijani",
    "Basque",
    "Belarusian",
    "Bhojpuri",
    "Bosnian",
    "Bulgarian",
    "Burmese",
    "Catalan",
    "Chakma",
    "Chittagonian",
    "Croatian",
    "Czech",
    "Danish",
    "Dogri",
    "Dutch",
    "Estonian",
    "Filipino",
    "Finnish",
    "Galician",
    "Garhwali",
    "Garo",
    "Georgian",
    "Greek",
    "Haitian Creole",
    "Haryanvi",
    "Hausa",
    "Hawaiian",
    "Hebrew",
    "Hungarian",
    "Icelandic",
    "Igbo",
    "Indonesian",
    "Irish",
    "Javanese",
    "Kashmiri",
    "Kazakh",
    "Khasi",
    "Khmer",
    "Kinyarwanda",
    "Konkani",
    "Kurdish",
    "Kyrgyz",
    "Lao",
    "Latin",
    "Latvian",
    "Lithuanian",
    "Luxembourgish",
    "Macedonian",
    "Maithili",
    "Malagasy",
    "Malay",
    "Maltese",
    "Manipuri",
    "Maori",
    "Marwari",
    "Mizo",
    "Mongolian",
    "Multilingual",
    "Nagamese",
    "Norwegian",
    "Pashto",
    "Polish",
    "Rajasthani",
    "Romani",
    "Romanian",
    "Samoan",
    "Sanskrit",
    "Santali",
    "Scots",
    "Scottish Gaelic",
    "Serbian",
    "Shona",
    "Sindhi",
    "Slovak",
    "Slovenian",
    "Somali",
    "Sundanese",
    "Swahili",
    "Swedish",
    "Sylheti",
    "Tagalog",
    "Tajik",
    "Tatar",
    "Thai",
    "Tibetan",
    "Tigrinya",
    "Tulu",
    "Turkmen",
    "Ukrainian",
    "Uyghur",
    "Uzbek",
    "Vietnamese",
    "Welsh",
    "Xhosa",
    "Yiddish",
    "Yoruba",
    "Zulu",
)


def _warning_theme_color() -> QColor:
    base_lightness = QApplication.palette().color(QPalette.ColorRole.Base).lightness()
    return QColor(255, 183, 77) if base_lightness < 128 else QColor(180, 83, 9)


def audit_artwork_warnings(payload: ArtworkPayload) -> list[str]:
    """Returns human-readable warnings for inappropriate cover dimensions, size, or format."""
    warnings: list[str] = []
    w, h = payload.width, payload.height
    mime = (payload.mime or "").lower()

    if mime not in {"image/jpeg", "image/png"}:
        warnings.append(f"Non-standard format ({payload.format_label}; use JPEG/PNG)")

    if w > 0 and h > 0:
        tol = max(2, round(max(w, h) * 0.01))
        if abs(w - h) > tol:
            warnings.append(f"Not 1:1 square ({w}×{h})")
        if min(w, h) < ARTWORK_MIN_RECOMMENDED_PX:
            warnings.append(
                f"Low resolution (<{ARTWORK_MIN_RECOMMENDED_PX}×{ARTWORK_MIN_RECOMMENDED_PX} px)"
            )
        elif max(w, h) > ARTWORK_MAX_RECOMMENDED_PX:
            warnings.append(f"Oversized resolution (>{ARTWORK_MAX_RECOMMENDED_PX} px)")

    if len(payload.data) > ARTWORK_MAX_RECOMMENDED_BYTES:
        warnings.append(f"Large image size ({format_size(len(payload.data))}, >2 MB)")

    return warnings


def ui_icon(theme_name: str, fallback: Optional[QStyle.StandardPixmap] = None) -> QIcon:
    icon = QIcon.fromTheme(theme_name)
    if not icon.isNull():
        return icon
    if fallback is not None:
        style = QApplication.style()
        if style is not None:
            return style.standardIcon(fallback)
    return QIcon()


def _rlabel(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return lbl


def _range_box(min_edit: QLineEdit, max_edit: QLineEdit) -> QWidget:
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    row.addWidget(min_edit, 1)
    row.addWidget(QLabel("–"))
    row.addWidget(max_edit, 1)
    return box


def format_duration(seconds: int) -> str:
    if seconds <= 0:
        return ""
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def format_total_duration(seconds: int) -> str:
    if seconds <= 0:
        return "0m"
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours}h {mins:02d}m"
    if mins:
        return f"{mins}m {secs:02d}s"
    return f"{secs}s"


def format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    kb = num_bytes / 1024
    if kb < 1024:
        return f"{kb:.1f} KB"
    mb = kb / 1024
    if mb < 1024:
        return f"{mb:.1f} MB"
    return f"{mb / 1024:.2f} GB"


def format_sample_spec(track: Track) -> str:
    parts: list[str] = []
    if track.sample_rate > 0:
        khz = track.sample_rate / 1000.0
        khz_str = f"{khz:.1f}".rstrip("0").rstrip(".")
        parts.append(f"{khz_str} kHz")
    if track.fmt in {"DSF", "DFF"}:
        parts.append("DSD")
    elif track.bit_depth > 0:
        parts.append(f"{track.bit_depth}-bit")
    return " / ".join(parts)


def parse_duration_input(text: str) -> Optional[int]:
    """Parses either raw seconds ('90') or mm:ss / hh:mm:ss ('3:30') into seconds."""
    raw = text.strip()
    if not raw:
        return None
    if ":" in raw:
        parts = raw.split(":")
        if not all(p.isdigit() for p in parts) or len(parts) not in (2, 3):
            return None
        nums = [int(p) for p in parts]
        if len(nums) == 2:
            return nums[0] * 60 + nums[1]
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    if raw.isdigit():
        return int(raw)
    return None


def parse_search_query(query: str) -> tuple[list[str], list[str]]:
    """Splits a query into (must_include, must_exclude), supporting quotes and -negation."""
    must_include: list[str] = []
    must_exclude: list[str] = []
    for match in QUERY_TOKEN_RE.finditer(query.strip().lower()):
        neg_quote, quoted_body, bare_token = match.groups()
        if quoted_body is not None:
            term = quoted_body.strip()
            if not term:
                continue
            if neg_quote == "-":
                must_exclude.append(term)
            else:
                must_include.append(term)
        elif bare_token:
            if bare_token.startswith("-") and len(bare_token) > 1:
                term = bare_token[1:].strip('"')
                if term:
                    must_exclude.append(term)
            else:
                term = bare_token.strip('"')
                if term:
                    must_include.append(term)
    return must_include, must_exclude


def build_artist_album_text(track: Track) -> str:
    artist = track.artist.strip() or track.album_artist.strip()
    album_or_title = track.album.strip() or track.title.strip()
    if artist and album_or_title:
        return f"{artist} - {album_or_title}"
    return album_or_title or artist


def build_release_date_query(track: Track) -> str:
    base = build_artist_album_text(track)
    return f"{base} full release date".strip()


def build_web_lookup_url(track: Track, provider: str = "google") -> QUrl:
    if provider == "musicbrainz":
        artist = track.artist.strip() or track.album_artist.strip()
        target = track.album.strip() or track.title.strip()
        q = f"{artist} {target}".strip()
        return QUrl(f"https://musicbrainz.org/search?{urlencode({'query': q, 'type': 'release'})}")
    if provider == "discogs":
        artist = track.artist.strip() or track.album_artist.strip()
        target = track.album.strip() or track.title.strip()
        q = f"{artist} {target}".strip()
        return QUrl(f"https://www.discogs.com/search/?{urlencode({'q': q, 'type': 'master'})}")
    q = build_release_date_query(track)
    return QUrl(f"https://www.google.com/search?{urlencode({'q': q})}")


def init_app_settings() -> QSettings:
    """Initializes QSettings('Riffle', 'Riffle') and migrates MusicTagFinder keys once."""
    settings = QSettings("Riffle", "Riffle")
    if not settings.value("migrated_from_mtf", False, type=bool):
        legacy = QSettings("MusicTagFinder", "MusicTagFinder")
        for key in ("last_folder", "recent_prefixes"):
            if legacy.contains(key) and not settings.contains(key):
                settings.setValue(key, legacy.value(key))
        settings.setValue("migrated_from_mtf", True)
    return settings


def _split_tag_tokens(raw_tag: str) -> list[str]:
    if not raw_tag:
        return []
    return [part.strip() for part in raw_tag.split(";") if part.strip()]


@dataclass
class FilterCriteria:
    general: str = ""
    artist: str = ""
    album: str = ""
    title: str = ""
    composer: str = ""
    comment: str = ""
    path_sub: str = ""
    genre: str = "ALL"
    language: str = "ALL"
    fmt: str = "ALL"
    year_from: Optional[int] = None
    year_to: Optional[int] = None
    audio_spec: str = "ALL"
    bitrate_min: Optional[int] = None
    bitrate_max: Optional[int] = None
    dur_min: Optional[int] = None
    dur_max: Optional[int] = None
    audit: str = "ALL"


class TrackTableModel(QAbstractTableModel):
    COLUMNS = [
        "#",
        "Title",
        "Artist",
        "Album",
        "Genre",
        "Language",
        "Year",
        "Format",
        "Bitrate",
        "Duration",
        "Size",
        "Composer",
        "Sample Rate",
        "Comment",
        "Album Artist",
        "Disc #",
        "Cover",
        "Relative Path",
    ]
    DEFAULT_HIDDEN_COLS = {11, 12, 13, 14, 15, 16}
    RIGHT_ALIGNED_COLS = {0, 6, 7, 8, 9, 10, 12, 15}
    CENTER_ALIGNED_COLS = {16}
    COLUMN_TO_TAG_FIELD = {
        0: "track_num",
        1: "title",
        2: "artist",
        3: "album",
        4: "genre",
        5: "language",
        6: "date",
        11: "composer",
        13: "comment",
        14: "album_artist",
        15: "disc_num",
    }
    BATCHABLE_TAG_FIELDS = {
        "artist",
        "album_artist",
        "album",
        "genre",
        "language",
        "date",
        "composer",
        "comment",
        "disc_num",
    }

    # source_row, column_label, tag_field, new_value
    tag_edit_requested = pyqtSignal(int, str, str, str)

    def __init__(self):
        super().__init__()
        self._tracks: list[Track] = []
        self._trashed_paths: set[str] = set()

    def set_tracks(self, tracks: list[Track]):
        self.beginResetModel()
        self._tracks = tracks
        self._trashed_paths.clear()
        self.endResetModel()

    def apply_updated_tracks(self, updated_pairs: list[tuple[str, Track]]):
        if not updated_pairs:
            return
        upd_map = {old_abs: new_trk for old_abs, new_trk in updated_pairs}
        min_row: Optional[int] = None
        max_row: Optional[int] = None
        for idx, trk in enumerate(self._tracks):
            replacement = upd_map.get(trk.abs_path)
            if replacement is not None:
                self._tracks[idx] = replacement
                min_row = idx if min_row is None else min(min_row, idx)
                max_row = idx if max_row is None else max(max_row, idx)
        if min_row is not None and max_row is not None:
            self.dataChanged.emit(
                self.index(min_row, 0),
                self.index(max_row, len(self.COLUMNS) - 1),
            )

    def mark_trashed_paths(self, abs_paths: set[str]):
        if not abs_paths:
            return
        self._trashed_paths.update(abs_paths)
        if self._tracks:
            top_left = self.index(0, 0)
            bottom_right = self.index(len(self._tracks) - 1, len(self.COLUMNS) - 1)
            self.dataChanged.emit(top_left, bottom_right)

    def is_trashed(self, abs_path: str) -> bool:
        return abs_path in self._trashed_paths

    def trashed_count(self) -> int:
        return len(self._trashed_paths)

    def active_tracks(self) -> list[Track]:
        if not self._trashed_paths:
            return self._tracks
        return [t for t in self._tracks if t.abs_path not in self._trashed_paths]

    def remove_by_paths(self, abs_paths: set[str]):
        if not abs_paths:
            return
        self.beginResetModel()
        self._tracks = [t for t in self._tracks if t.abs_path not in abs_paths]
        self.endResetModel()

    def apply_moved_paths(
        self,
        moved_pairs: list[tuple[str, Path]],
        library_root: Optional[Path],
    ):
        if not moved_pairs:
            return
        move_map = {old: new_dst for old, new_dst in moved_pairs}
        lib_resolved = library_root.resolve() if library_root and library_root.exists() else None
        updated: list[Track] = []
        self.beginResetModel()
        for t in self._tracks:
            new_dst = move_map.get(t.abs_path)
            if new_dst is None:
                updated.append(t)
                continue
            if lib_resolved is not None and is_inside_folder(new_dst, lib_resolved):
                rel = new_dst.resolve().relative_to(lib_resolved).as_posix()
                updated.append(
                    dataclasses.replace(t, abs_path=str(new_dst.resolve()), rel_path=rel)
                )
            # Else moved outside current library folder: omit from table
        self._tracks = updated
        self.endResetModel()

    def track_at(self, row: int) -> Optional[Track]:
        if 0 <= row < len(self._tracks):
            return self._tracks[row]
        return None

    def all_tracks(self) -> list[Track]:
        return self._tracks

    def rowCount(self, parent=QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._tracks)

    def columnCount(self, parent=QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self.COLUMNS)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role=Qt.ItemDataRole.DisplayRole,
    ):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            if 0 <= section < len(self.COLUMNS):
                return self.COLUMNS[section]
        return None

    def flags(self, index: QModelIndex):
        base = super().flags(index)
        if not index.isValid():
            return base
        if index.column() in self.COLUMN_TO_TAG_FIELD:
            track = self._tracks[index.row()]
            if track.abs_path not in self._trashed_paths:
                return base | Qt.ItemFlag.ItemIsEditable
        return base

    def setData(self, index: QModelIndex, value, role=Qt.ItemDataRole.EditRole) -> bool:
        if role != Qt.ItemDataRole.EditRole or not index.isValid():
            return False
        col = index.column()
        field = self.COLUMN_TO_TAG_FIELD.get(col)
        if field is None:
            return False
        track = self._tracks[index.row()]
        if track.abs_path in self._trashed_paths:
            return False

        new_val = str(value).strip() if value is not None else ""
        cur_val = str(self.data(index, Qt.ItemDataRole.EditRole) or "").strip()
        if new_val == cur_val:
            return False

        row = index.row()
        col_label = self.COLUMNS[col]
        QTimer.singleShot(
            0,
            lambda r=row, lbl=col_label, f=field, v=new_val: self.tag_edit_requested.emit(
                r, lbl, f, v
            ),
        )
        return True

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        track = self._tracks[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.EditRole:
            if col == 0:
                return str(track.track_num) if track.track_num is not None else ""
            if col == 1:
                return track.title
            if col == 2:
                return track.artist
            if col == 3:
                return track.album
            if col == 4:
                return track.genre
            if col == 5:
                return track.language
            if col == 6:
                return track.raw_date or (str(track.year) if track.year is not None else "")
            if col == 11:
                return track.composer
            if col == 13:
                return track.comment
            if col == 14:
                return track.album_artist
            if col == 15:
                return str(track.disc_num) if track.disc_num is not None else ""
            return None

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                if track.track_num is None:
                    return ""
                if track.disc_num and track.disc_num > 1:
                    return f"{track.disc_num}-{track.track_num:02d}"
                return str(track.track_num)
            if col == 1:
                return track.title
            if col == 2:
                return track.artist
            if col == 3:
                return track.album
            if col == 4:
                return track.genre
            if col == 5:
                return track.language
            if col == 6:
                return track.raw_date or (str(track.year) if track.year is not None else "")
            if col == 7:
                return track.fmt
            if col == 8:
                return f"{track.bitrate} kbps" if track.bitrate > 0 else ""
            if col == 9:
                return format_duration(track.duration)
            if col == 10:
                return format_size(track.size)
            if col == 11:
                return track.composer
            if col == 12:
                return format_sample_spec(track)
            if col == 13:
                return track.comment
            if col == 14:
                return track.album_artist
            if col == 15:
                return str(track.disc_num) if track.disc_num is not None else ""
            if col == 16:
                return "✓" if track.has_cover else "—"
            if col == 17:
                return track.rel_path

        is_del = track.abs_path in self._trashed_paths

        if role == Qt.ItemDataRole.BackgroundRole and is_del:
            base_lightness = QApplication.palette().color(QPalette.ColorRole.Base).lightness()
            bg_color = QColor(96, 30, 36) if base_lightness < 128 else QColor(255, 210, 214)
            return QBrush(bg_color)

        if role == Qt.ItemDataRole.ForegroundRole and is_del:
            base_lightness = QApplication.palette().color(QPalette.ColorRole.Base).lightness()
            fg_color = QColor(255, 168, 168) if base_lightness < 128 else QColor(155, 18, 30)
            return QBrush(fg_color)

        if role == Qt.ItemDataRole.ToolTipRole:
            prefix = "[Moved to Trash — Rescan to clear] " if is_del else ""
            edit_hint = (
                "  (Press F2 to edit)"
                if (col in self.COLUMN_TO_TAG_FIELD and not is_del)
                else ""
            )
            if col == 8:
                spec = format_sample_spec(track)
                tier = "Hi-Res" if track.is_hires else ("Lossless" if track.is_lossless else "Lossy")
                body = " · ".join(p for p in (tier, spec, f"{track.bitrate} kbps") if p)
                return prefix + body
            if col in (0, 1, 2, 3, 4, 5, 6, 11, 13, 14, 15, 17):
                val = str(self.data(index, Qt.ItemDataRole.DisplayRole) or "")
                text = (prefix + val + edit_hint).strip()
                return text if text else None
            if is_del:
                return prefix.strip()

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col in self.RIGHT_ALIGNED_COLS:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if col in self.CENTER_ALIGNED_COLS:
                return int(Qt.AlignmentFlag.AlignCenter)

        return None


class TrackFilterProxyModel(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.criteria = FilterCriteria()
        self._inc_terms: list[str] = []
        self._exc_terms: list[str] = []

    def set_criteria(self, criteria: FilterCriteria):
        self.criteria = criteria
        self._inc_terms, self._exc_terms = parse_search_query(criteria.general)
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model: TrackTableModel = self.sourceModel()
        track = model.track_at(source_row)
        if track is None:
            return False

        c = self.criteria

        # 1. Format
        if c.fmt != "ALL" and track.fmt != c.fmt:
            return False

        # 2. Language
        if c.language != "ALL":
            if c.language == UNTAGGED_FILTER:
                if track.language.strip():
                    return False
            else:
                target_lang = c.language.lower()
                tokens = [t.lower() for t in _split_tag_tokens(track.language)]
                if target_lang not in tokens and track.language.strip().lower() != target_lang:
                    return False

        # 3. Genre
        if c.genre != "ALL":
            if c.genre == UNTAGGED_FILTER:
                if track.genre.strip():
                    return False
            else:
                target_genre = c.genre.lower()
                tokens = [t.lower() for t in _split_tag_tokens(track.genre)]
                if target_genre not in tokens and track.genre.strip().lower() != target_genre:
                    return False

        # 4. Year range
        if c.year_from is not None:
            if track.year is None or track.year < c.year_from:
                return False
        if c.year_to is not None:
            if track.year is None or track.year > c.year_to:
                return False

        # 5. Audio Quality & Resolution Spec
        spec = c.audio_spec
        if spec != "ALL":
            if spec == "Lossless Only" and not track.is_lossless:
                return False
            elif spec == "Hi-Res / DSD Only" and not track.is_hires:
                return False
            elif spec == "Lossy Only" and track.is_lossless:
                return False
            elif spec == "DSD (.dsf / .dff)" and track.fmt not in {"DSF", "DFF"}:
                return False
            elif spec == "24-bit+" and (track.bit_depth < 24 or track.fmt in {"DSF", "DFF"}):
                return False
            elif spec == "16-bit" and track.bit_depth != 16:
                return False
            elif spec == "88.2+ kHz (Hi-Res)" and (
                track.sample_rate < 88200 or track.fmt in {"DSF", "DFF"}
            ):
                return False
            elif spec == "48 kHz" and track.sample_rate != 48000:
                return False
            elif spec == "44.1 kHz" and track.sample_rate != 44100:
                return False

        # 6. Bitrate range
        if c.bitrate_min is not None and track.bitrate < c.bitrate_min:
            return False
        if c.bitrate_max is not None and (track.bitrate <= 0 or track.bitrate > c.bitrate_max):
            return False

        # 7. Duration range
        if c.dur_min is not None and track.duration < c.dur_min:
            return False
        if c.dur_max is not None and track.duration > c.dur_max:
            return False

        # 8. Missing Tag / Library Audit
        if c.audit != "ALL":
            if c.audit == "Missing Year" and track.year is not None:
                return False
            elif c.audit == "Missing Language" and track.language.strip():
                return False
            elif c.audit == "Missing Genre" and track.genre.strip():
                return False
            elif c.audit == "Missing Album" and track.album.strip():
                return False
            elif c.audit == "Missing Artist" and track.artist.strip():
                return False
            elif c.audit == "Missing Composer" and track.composer.strip():
                return False
            elif c.audit == "Missing Track #" and track.track_num is not None:
                return False
            elif c.audit == "Missing Cover Art" and track.has_cover:
                return False
            elif c.audit == "Has Cover Art" and not track.has_cover:
                return False
            elif c.audit == "Missing Any Core Tag" and (
                track.year is not None
                and bool(track.language.strip())
                and bool(track.genre.strip())
                and bool(track.album.strip())
                and bool(track.artist.strip())
            ):
                return False

        # 9. Field-specific substring filters
        if c.artist:
            q_art = c.artist.lower()
            if q_art not in track.artist.lower() and q_art not in track.album_artist.lower():
                return False
        if c.album and c.album.lower() not in track.album.lower():
            return False
        if c.title and c.title.lower() not in track.title.lower():
            return False
        if c.composer and c.composer.lower() not in track.composer.lower():
            return False
        if c.comment and c.comment.lower() not in track.comment.lower():
            return False
        if c.path_sub:
            norm_p = c.path_sub.replace("\\", "/").lower()
            if norm_p not in track.rel_path.lower():
                return False

        # 10. Smart Everything Search (phrases + negation)
        if self._inc_terms or self._exc_terms:
            haystack = (
                f"{track.title} {track.artist} {track.album_artist} {track.album} "
                f"{track.composer} {track.genre} {track.language} {track.comment} "
                f"{track.raw_date} {track.fmt} {track.rel_path}"
            ).lower()
            for term in self._inc_terms:
                if term not in haystack:
                    return False
            for term in self._exc_terms:
                if term in haystack:
                    return False

        return True

    @staticmethod
    def _sort_tuple(track: Track, col: int) -> tuple:
        disc = track.disc_num if track.disc_num is not None else 999999
        trk = track.track_num if track.track_num is not None else 999999
        yr_tie = track.year if track.year is not None else 999999
        art = track.artist.lower()
        alb = track.album.lower()
        ttl = track.title.lower()
        rel = track.rel_path.lower()

        if col == 0:
            return (disc, trk, art, alb, ttl, rel)
        if col == 1:
            return (ttl, art, alb, disc, trk, rel)
        if col == 2:
            return (art, yr_tie, alb, disc, trk, ttl, rel)
        if col == 3:
            return (alb, disc, trk, art, ttl, rel)
        if col == 4:
            return (track.genre.lower(), art, yr_tie, alb, disc, trk, ttl, rel)
        if col == 5:
            return (track.language.lower(), art, yr_tie, alb, disc, trk, ttl, rel)
        if col == 6:
            yr_val = track.year if track.year is not None else -1
            return (yr_val, track.raw_date.lower(), art, alb, disc, trk, ttl, rel)
        if col == 7:
            return (track.fmt, track.bitrate, art, alb, disc, trk, rel)
        if col == 8:
            return (track.bitrate, track.sample_rate, art, alb, disc, trk, rel)
        if col == 9:
            return (track.duration, art, alb, disc, trk, rel)
        if col == 10:
            return (track.size, art, alb, disc, trk, rel)
        if col == 11:
            return (track.composer.lower(), art, yr_tie, alb, disc, trk, rel)
        if col == 12:
            return (track.sample_rate, track.bit_depth, track.bitrate, art, alb, rel)
        if col == 13:
            return (track.comment.lower(), art, alb, disc, trk, rel)
        if col == 14:
            return (track.album_artist.lower(), yr_tie, alb, disc, trk, ttl, rel)
        if col == 15:
            return (disc, trk, alb, art, ttl, rel)
        if col == 16:
            return (0 if track.has_cover else 1, art, alb, disc, trk, rel)
        return (rel,)

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        model: TrackTableModel = self.sourceModel()
        l_track = model.track_at(left.row())
        r_track = model.track_at(right.row())
        if l_track is None or r_track is None:
            return False
        col = left.column()
        return self._sort_tuple(l_track, col) < self._sort_tuple(r_track, col)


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
        browse_btn = QPushButton("Browse...")
        browse_btn.setIcon(ui_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon))
        browse_btn.clicked.connect(self._browse_dest)
        dest_row.addWidget(self.dest_edit, 1)
        dest_row.addWidget(browse_btn)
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
        dest_root = Path(self.dest_edit.text().strip()).expanduser().resolve()
        raw_name = self.export_pl_name.text().strip() or "Playlist.m3u8"
        pl_path = dest_root / raw_name
        if pl_path.suffix.lower() not in {".m3u", ".m3u8"}:
            pl_path = pl_path.with_suffix(".m3u8")

        lines = ["#EXTM3U"]
        for track, dst_file in dest_entries:
            disp = f"{track.artist} - {track.title}" if track.artist else track.title
            lines.append(f"#EXTINF:{track.duration},{disp}")
            rel = dst_file.resolve().relative_to(dest_root).as_posix()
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
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(5000)

    def _cancel_or_close(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.status_label.setText("Cancelling...")
        else:
            self.accept()

    def reject(self):
        if self.worker and self.worker.isRunning():
            self._stop_worker_safely()
        super().reject()

    def closeEvent(self, event: QCloseEvent):
        self._stop_worker_safely()
        super().closeEvent(event)


CopyDialog = TransferDialog


class PlaylistDialog(QDialog):
    """Handles both creating a new playlist and updating an existing .m3u/.m3u8."""

    def __init__(
        self,
        mode: str,  # "create" or "update"
        selected_tracks: list[Track],
        all_tracks: list[Track],
        library_root: str,
        settings: QSettings,
        parent=None,
    ):
        super().__init__(parent)
        self.mode = mode
        self.selected_tracks = selected_tracks
        self.all_tracks = all_tracks
        self.library_root = Path(library_root).resolve() if library_root else Path.home()
        self.settings = settings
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
            self.diff_label = QLabel("Select a playlist file to check for new songs.")
            fg_layout.addWidget(self.diff_label)
        layout.addWidget(file_group)

        path_group = QGroupBox("2. Path Format Configuration")
        pg_layout = QGridLayout(path_group)

        pg_layout.addWidget(QLabel("Custom Path Prefix:"), 0, 0)
        self.prefix_combo = QComboBox()
        self.prefix_combo.setEditable(True)
        self.prefix_combo.lineEdit().setPlaceholderText(
            "Leave EMPTY for relative path — or e.g. /storage/9C33-6BBD/Music  or  A:\\Music"
        )
        recent_prefixes = self.settings.value("recent_prefixes", [], type=list)
        self.prefix_combo.addItem("")
        for p in recent_prefixes:
            if p:
                self.prefix_combo.addItem(str(p))
        self.prefix_combo.currentTextChanged.connect(self._refresh_preview)
        pg_layout.addWidget(self.prefix_combo, 0, 1)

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
        pg_layout.addWidget(self.crlf_cb, 3, 0, 1, 2)

        self.rel_to_file_cb = QCheckBox(
            "When prefix is empty, make paths relative to the saved playlist folder "
            "(unchecked = relative to music library root)"
        )
        self.rel_to_file_cb.setChecked(False)
        self.rel_to_file_cb.stateChanged.connect(self._refresh_preview)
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
                last_create = self.settings.value("pl_last_create_path", "", type=str)
                if last_create:
                    p = Path(last_create).expanduser()
                    self.target_playlist_path = p
                    self.target_edit.setText(str(p))
            else:
                last_update = self.settings.value("pl_last_update_path", "", type=str)
                if last_update:
                    p = Path(last_update).expanduser()
                    if p.is_file():
                        self.target_playlist_path = p
                        self.target_edit.setText(str(p))
        finally:
            for w in widgets_to_block:
                w.blockSignals(False)

    def _save_dialog_preferences(self, target_path: Path):
        prefix = self.prefix_combo.currentText()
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
        self.target_playlist_path = cand
        self._refresh_preview()

    def _separator_mode(self) -> str:
        checked_id = self.sep_group.checkedId()
        if checked_id == 1:
            return "/"
        if checked_id == 2:
            return "\\"
        return "auto"

    def _remember_prefix(self, prefix: str):
        prefix = prefix.strip()
        if not prefix:
            return
        recent = [str(x) for x in self.settings.value("recent_prefixes", [], type=list) if x]
        if prefix in recent:
            recent.remove(prefix)
        recent.insert(0, prefix)
        self.settings.setValue("recent_prefixes", recent[:12])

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
            detected = detect_playlist_settings(playlist_path, self.all_tracks)
            self.prefix_combo.setCurrentText(detected["prefix"])
            self._set_separator_mode(detected["separator"])
            self.crlf_cb.setChecked(detected["use_crlf"])
            self.extinf_cb.setChecked(detected["use_extinf"])
            self.rel_to_file_cb.setChecked(detected.get("relative_to_file", False))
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
        prefix = self.prefix_combo.currentText()
        sep_mode = self._separator_mode()
        rel_dir = self._effective_rel_dir()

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

        if self.mode == "update" and self.target_playlist_path and self.target_playlist_path.is_file():
            try:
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
        prefix = self.prefix_combo.currentText()
        sep_mode = self._separator_mode()
        use_extinf = self.extinf_cb.isChecked()
        use_crlf = self.crlf_cb.isChecked()

        if self.mode == "create":
            if self.target_playlist_path is None:
                self._pick_playlist_file()
                if self.target_playlist_path is None:
                    return

            out_path = self.target_playlist_path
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
            try:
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
                self._save_dialog_preferences(self.target_playlist_path)
                QMessageBox.information(
                    self,
                    "Playlist Updated",
                    f"Appended {len(new_tracks)} new songs ({dups} duplicates skipped) to:\n"
                    f"{self.target_playlist_path}",
                )
                self.accept()
            except Exception as exc:
                QMessageBox.critical(self, "Error", str(exc))


class PlaylistPathEditorDialog(QDialog):
    """Standalone editor to rewrite base path prefixes, slashes, and EOL in .m3u/.m3u8 files."""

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
        self.old_prefix_edit = QLineEdit()
        self.old_prefix_edit.setClearButtonEnabled(True)
        self.old_prefix_edit.setPlaceholderText(
            "Auto-detected common prefix (leave empty to prepend New Prefix)"
        )
        self.old_prefix_edit.textChanged.connect(self._refresh_preview)
        rg_layout.addWidget(self.old_prefix_edit, 0, 1, 1, 2)

        rg_layout.addWidget(QLabel("New Prefix:"), 1, 0)
        self.new_prefix_combo = QComboBox()
        self.new_prefix_combo.setEditable(True)
        self.new_prefix_combo.lineEdit().setPlaceholderText(
            "Leave EMPTY to strip to relative — or e.g. /storage/9C33-6BBD/Music"
        )
        recent_prefixes = self.settings.value("recent_prefixes", [], type=list)
        self.new_prefix_combo.addItem("")
        for p in recent_prefixes:
            if p:
                self.new_prefix_combo.addItem(str(p))
        self.new_prefix_combo.currentTextChanged.connect(self._refresh_preview)
        rg_layout.addWidget(self.new_prefix_combo, 1, 1)

        pick_dir_btn = QPushButton("Browse Folder...")
        pick_dir_btn.setAutoDefault(False)
        pick_dir_btn.setIcon(ui_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon))
        pick_dir_btn.clicked.connect(self._pick_new_prefix_folder)
        rg_layout.addWidget(pick_dir_btn, 1, 2)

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

    def _remember_prefix(self, prefix: str):
        prefix = prefix.strip()
        if not prefix:
            return
        recent = [str(x) for x in self.settings.value("recent_prefixes", [], type=list) if x]
        if prefix in recent:
            recent.remove(prefix)
        recent.insert(0, prefix)
        recent = recent[:12]
        self.settings.setValue("recent_prefixes", recent)
        current_txt = self.new_prefix_combo.currentText()
        self.new_prefix_combo.blockSignals(True)
        self.new_prefix_combo.clear()
        self.new_prefix_combo.addItem("")
        for p in recent:
            self.new_prefix_combo.addItem(p)
        self.new_prefix_combo.setCurrentText(current_txt)
        self.new_prefix_combo.blockSignals(False)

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
        start_dir = self.new_prefix_combo.currentText().strip()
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

        self.old_prefix_edit.blockSignals(True)
        self.old_prefix_edit.setText(info["common_prefix"])
        self.old_prefix_edit.blockSignals(False)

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
            old_prefix=self.old_prefix_edit.text(),
            new_prefix=self.new_prefix_combo.currentText(),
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
        new_prefix = self.new_prefix_combo.currentText()
        try:
            stats = save_rewritten_playlist(
                source_path=self.source_path,
                dest_path=dest_path,
                old_prefix=self.old_prefix_edit.text(),
                new_prefix=new_prefix,
                separator_mode=self._separator_mode(),
                use_crlf=self.crlf_cb.isChecked(),
                case_insensitive=self.case_cb.isChecked(),
            )
            self._remember_prefix(new_prefix)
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


class CrateTreeWidget(QTreeWidget):
    """Flat multi-column list supporting clean between-row drag-and-drop reordering."""

    reordered = pyqtSignal()

    def minimumSizeHint(self) -> QSize:
        return QSize(80, 44)

    def dropEvent(self, event):
        super().dropEvent(event)
        self.reordered.emit()


class CratePanel(QFrame):
    """Multi-column persistent staging list across searches & playlist loader."""

    COLUMNS = ["#", "Title", "Artist", "Duration", "Album", "Language", "Format"]
    DEFAULT_HIDDEN_COLS = {4, 5, 6}

    changed = pyqtSignal()
    columns_changed = pyqtSignal()
    play_requested = pyqtSignal(object)  # Track
    copy_requested = pyqtSignal()
    move_requested = pyqtSignal()
    create_playlist_requested = pyqtSignal()
    update_playlist_requested = pyqtSignal()
    load_playlist_requested = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumWidth(290)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        header_row = QHBoxLayout()
        title_lbl = QLabel("<b>The Crate</b> (Staging List)")
        header_row.addWidget(title_lbl, 1)

        load_btn = QPushButton("Load Playlist...")
        load_btn.setIcon(ui_icon("document-open", QStyle.StandardPixmap.SP_DialogOpenButton))
        load_btn.setToolTip("Load an existing .m3u / .m3u8 playlist into The Crate")
        load_btn.clicked.connect(self.load_playlist_requested.emit)
        header_row.addWidget(load_btn)
        layout.addLayout(header_row)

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
        }
        for col_idx, width in self.DEFAULT_WIDTHS.items():
            self.tree.setColumnWidth(col_idx, width)
        for c in self.DEFAULT_HIDDEN_COLS:
            self.tree.setColumnHidden(c, True)

        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.reordered.connect(self._on_reordered)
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

        act_grid = QGridLayout()
        act_grid.setHorizontalSpacing(6)
        act_grid.setVerticalSpacing(4)

        self.copy_btn = QPushButton("Copy Crate...")
        self.copy_btn.setIcon(ui_icon("edit-copy", QStyle.StandardPixmap.SP_DirLinkIcon))
        self.copy_btn.clicked.connect(self.copy_requested.emit)

        self.move_btn = QPushButton("Move Crate...")
        self.move_btn.setIcon(ui_icon("folder-move", QStyle.StandardPixmap.SP_FileDialogEnd))
        self.move_btn.clicked.connect(self.move_requested.emit)

        self.save_pl_btn = QPushButton("Save Playlist...")
        self.save_pl_btn.setIcon(
            ui_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton)
        )
        self.save_pl_btn.clicked.connect(self.create_playlist_requested.emit)

        self.upd_pl_btn = QPushButton("Update Playlist...")
        self.upd_pl_btn.setToolTip("Append Crate tracks to an existing .m3u / .m3u8 playlist")
        self.upd_pl_btn.clicked.connect(self.update_playlist_requested.emit)

        act_grid.addWidget(self.copy_btn, 0, 0)
        act_grid.addWidget(self.move_btn, 0, 1)
        act_grid.addWidget(self.save_pl_btn, 1, 0)
        act_grid.addWidget(self.upd_pl_btn, 1, 1)
        layout.addLayout(act_grid)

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

    def _on_reordered(self):
        self._renumber_rows()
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

    def add_tracks(self, new_tracks: list[Track]) -> tuple[int, int]:
        existing_paths = {t.abs_path for t in self.tracks()}
        added = 0
        skipped = 0
        base_num = self.tree.topLevelItemCount()
        for track in new_tracks:
            if track.abs_path in existing_paths:
                skipped += 1
                continue
            existing_paths.add(track.abs_path)
            added += 1
            self.tree.addTopLevelItem(self._make_item(base_num + added, track))
        if added:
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
            resolved_dst = new_dst.resolve()
            if lib_resolved is not None and is_inside_folder(resolved_dst, lib_resolved):
                rel = resolved_dst.relative_to(lib_resolved).as_posix()
            else:
                rel = resolved_dst.name
            new_trk = dataclasses.replace(trk, abs_path=str(resolved_dst), rel_path=rel)
            item.setData(0, Qt.ItemDataRole.UserRole, new_trk)
            changed_any = True
        if changed_any:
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
            self.changed.emit()

    def remove_selected(self):
        rows = sorted(
            {self.tree.indexOfTopLevelItem(item) for item in self.tree.selectedItems()},
            reverse=True,
        )
        if not rows:
            return
        for row in rows:
            self.tree.takeTopLevelItem(row)
        self._renumber_rows()
        self.changed.emit()

    def clear_all(self):
        if self.tree.topLevelItemCount() == 0:
            return
        self.tree.clear()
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
        self.changed.emit()

    def _on_item_double_clicked(self, item: QTreeWidgetItem, _column: int):
        trk = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(trk, Track):
            self.play_requested.emit(trk)

    def _refresh_summary(self):
        trks = self.tracks()
        has_items = len(trks) > 0
        self.copy_btn.setEnabled(has_items)
        self.move_btn.setEnabled(has_items)
        self.save_pl_btn.setEnabled(has_items)
        self.upd_pl_btn.setEnabled(has_items)
        if not trks:
            self.summary_label.setText("Crate is empty.")
            return
        tot_dur = format_total_duration(sum(t.duration for t in trks))
        tot_size = format_size(sum(t.size for t in trks))
        self.summary_label.setText(f"<b>{len(trks)}</b> songs  ·  {tot_dur}  ·  {tot_size}")


class _TagAutoCompleteEdit(QLineEdit):
    """Line edit with live prefix-ranked popup suggestions and one-press Enter selection."""

    completion_clicked = pyqtSignal()

    def __init__(self, suggestions: list[str], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setClearButtonEnabled(True)
        self._all_suggestions = suggestions
        self._model = QStringListModel(self)
        self._completer = QCompleter(self._model, self)
        self._completer.setWidget(self)
        self._completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setMaxVisibleItems(10)
        self._completer.activated.connect(self._on_popup_activated)
        self.textEdited.connect(self._on_text_edited)

    def _split_active_token(self) -> tuple[str, str]:
        txt = self.text()
        if ";" in txt:
            head, tail = txt.rsplit(";", 1)
            return head.strip() + "; ", tail.lstrip()
        return "", txt

    def _rank_matches(self, token: str) -> list[str]:
        q = token.strip().lower()
        if not q:
            return list(self._all_suggestions)
        prefix = [s for s in self._all_suggestions if s.lower().startswith(q)]
        substr = [
            s for s in self._all_suggestions if q in s.lower() and not s.lower().startswith(q)
        ]
        return prefix + substr

    def _on_text_edited(self, _text: str):
        if not self._all_suggestions:
            return
        _, token = self._split_active_token()
        if not token.strip():
            self.hide_popup()
            return
        self.show_ranked_popup(token)

    def show_ranked_popup(self, token: str = ""):
        if not self._all_suggestions:
            return
        matches = self._rank_matches(token)
        if not matches:
            self.hide_popup()
            return
        self._model.setStringList(matches)
        self._completer.complete()
        popup = self._completer.popup()
        if popup is not None:
            popup.setCurrentIndex(self._model.index(0, 0))

    def is_popup_open(self) -> bool:
        popup = self._completer.popup()
        return bool(popup is not None and popup.isVisible() and self._model.rowCount() > 0)

    def hide_popup(self):
        popup = self._completer.popup()
        if popup is not None:
            popup.hide()

    def move_popup_selection(self, delta: int):
        popup = self._completer.popup()
        count = self._model.rowCount()
        if popup is None or count <= 0:
            return
        cur = popup.currentIndex().row()
        if cur < 0:
            nxt = 0
        else:
            nxt = max(0, min(count - 1, cur + delta))
        idx = self._model.index(nxt, 0)
        popup.setCurrentIndex(idx)
        popup.scrollTo(idx)

    def accept_current_completion(self) -> bool:
        popup = self._completer.popup()
        if popup is None or not popup.isVisible():
            return False
        idx = popup.currentIndex()
        if not idx.isValid() and self._model.rowCount() > 0:
            idx = self._model.index(0, 0)
        if not idx.isValid():
            return False
        chosen = str(self._model.data(idx, Qt.ItemDataRole.DisplayRole) or "").strip()
        if not chosen:
            return False
        head, _ = self._split_active_token()
        self.setText(head + chosen)
        self.setCursorPosition(len(self.text()))
        popup.hide()
        return True

    def _on_popup_activated(self, chosen: str):
        chosen_clean = str(chosen or "").strip()
        if not chosen_clean:
            return
        head, _ = self._split_active_token()
        self.setText(head + chosen_clean)
        self.setCursorPosition(len(self.text()))
        self.hide_popup()
        self.completion_clicked.emit()


class TagItemDelegate(QStyledItemDelegate):
    """Inline F2 editor delegate providing live autocomplete for Language & Genre."""

    def __init__(
        self,
        suggestions_fn: Callable[[int], list[str]],
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._suggestions_fn = suggestions_fn

    def createEditor(self, parent: QWidget, option, index: QModelIndex) -> QWidget:
        suggestions = self._suggestions_fn(index.column())
        if suggestions:
            editor = _TagAutoCompleteEdit(suggestions, parent)
            editor.completion_clicked.connect(lambda ed=editor: self._commit_and_close(ed))
            return editor
        plain = QLineEdit(parent)
        plain.setClearButtonEnabled(True)
        return plain

    def _commit_and_close(self, editor: QWidget):
        self.commitData.emit(editor)
        self.closeEditor.emit(editor, QAbstractItemDelegate.EndEditHint.NoHint)

    def eventFilter(self, editor: QObject, event: QEvent) -> bool:
        if isinstance(editor, _TagAutoCompleteEdit) and event.type() == QEvent.Type.KeyPress:
            key = event.key()  # type: ignore[attr-defined]
            if editor.is_popup_open():
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    editor.accept_current_completion()
                    self._commit_and_close(editor)
                    return True
                if key == Qt.Key.Key_Tab:
                    editor.accept_current_completion()
                    return True
                if key == Qt.Key.Key_Escape:
                    editor.hide_popup()
                    return True
                if key == Qt.Key.Key_Down:
                    editor.move_popup_selection(1)
                    return True
                if key == Qt.Key.Key_Up:
                    editor.move_popup_selection(-1)
                    return True
                if key == Qt.Key.Key_PageDown:
                    editor.move_popup_selection(6)
                    return True
                if key == Qt.Key.Key_PageUp:
                    editor.move_popup_selection(-6)
                    return True
            elif key == Qt.Key.Key_Down and editor._all_suggestions:
                _, tok = editor._split_active_token()
                editor.show_ranked_popup(tok)
                return True
        return super().eventFilter(editor, event)


class ArtworkZoomDialog(QDialog):
    """Full-size cover artwork viewer dialog."""

    def __init__(self, payload: ArtworkPayload, track_title: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(
            f"Artwork — {track_title} ({payload.width}×{payload.height} {payload.format_label})"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)

        img = QImage.fromData(payload.data)
        pix = QPixmap.fromImage(img)
        screen = self.screen() or QApplication.primaryScreen()
        max_dim = 780
        if screen is not None:
            avail = screen.availableGeometry()
            max_dim = min(840, avail.width() - 120, avail.height() - 140)

        if pix.width() > max_dim or pix.height() > max_dim:
            pix = pix.scaled(
                max_dim,
                max_dim,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )

        img_lbl = QLabel()
        img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        img_lbl.setPixmap(pix)
        layout.addWidget(img_lbl, 1)

        meta_lbl = QLabel(
            f"{payload.width} × {payload.height} px  ·  {payload.format_label}  ·  "
            f"{format_size(len(payload.data))}"
        )
        meta_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(meta_lbl)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)


class ClickableCoverLabel(QFrame):
    """Paint-safe scaled cover preview widget that never inflates parent minimumSizeHint."""

    clicked = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._orig_pixmap: Optional[QPixmap] = None
        self._cached_scaled: Optional[QPixmap] = None
        self._cached_key: Optional[tuple[int, int, int]] = None
        self._placeholder: str = ""
        self._warning_text: str = ""
        self._pad: int = 4
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumSize(72, 54)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def minimumSizeHint(self) -> QSize:
        return QSize(72, 54)

    def sizeHint(self) -> QSize:
        return QSize(180, 180)

    def placeholder_text(self) -> str:
        return self._placeholder

    def warning_text(self) -> str:
        return self._warning_text

    def set_cover_pixmap(
        self,
        pixmap: Optional[QPixmap],
        placeholder: str = "",
        warning_text: str = "",
    ):
        self._orig_pixmap = pixmap if (pixmap and not pixmap.isNull()) else None
        self._cached_scaled = None
        self._cached_key = None
        self._placeholder = placeholder
        self._warning_text = warning_text
        if self._orig_pixmap is not None:
            self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            self.setToolTip("Click to view full-size cover artwork (or drop an image to replace)")
        else:
            self.unsetCursor()
            tip = "Drop a .jpg / .png / .webp image here or click 'Set Art...'"
            if warning_text:
                tip = f"{warning_text}\n\n{tip}"
            self.setToolTip(tip)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        rect = self.contentsRect().adjusted(self._pad, self._pad, -self._pad, -self._pad)
        if rect.width() <= 4 or rect.height() <= 4:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        if self._orig_pixmap is not None:
            key = (id(self._orig_pixmap), rect.width(), rect.height())
            if self._cached_key != key or self._cached_scaled is None:
                self._cached_scaled = self._orig_pixmap.scaled(
                    rect.width(),
                    rect.height(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self._cached_key = key
            sc = self._cached_scaled
            x = rect.x() + (rect.width() - sc.width()) // 2
            y = rect.y() + (rect.height() - sc.height()) // 2
            painter.drawPixmap(x, y, sc)
            painter.end()
            return

        flags = int(Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap)
        p_txt = self._placeholder.strip()
        w_txt = self._warning_text.strip()

        if p_txt and w_txt:
            p_bounds = painter.boundingRect(rect, flags, p_txt)
            w_bounds = painter.boundingRect(rect, flags, w_txt)
            gap = 6
            total_h = p_bounds.height() + gap + w_bounds.height()
            start_y = max(rect.y(), rect.y() + (rect.height() - total_h) // 2)

            p_rect = QRect(rect.x(), start_y, rect.width(), p_bounds.height() + 4)
            painter.setPen(self.palette().color(QPalette.ColorRole.Text))
            painter.drawText(p_rect, flags, p_txt)

            w_top = start_y + p_bounds.height() + gap
            avail_h = max(0, rect.bottom() - w_top + 1)
            if avail_h >= 12:
                w_rect = QRect(rect.x(), w_top, rect.width(), avail_h)
                painter.setPen(_warning_theme_color())
                painter.drawText(w_rect, flags, w_txt)
        elif p_txt:
            painter.setPen(self.palette().color(QPalette.ColorRole.Text))
            painter.drawText(
                rect,
                int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
                p_txt,
            )
        painter.end()

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton and self._orig_pixmap is not None:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class ArtworkThumb(ClickableCoverLabel):
    """Small always-visible cover thumbnail; click toggles the Cover Artwork panel."""

    SIZE = 84

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._pad = 3
        self.setMinimumSize(self.SIZE, self.SIZE)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.set_cover_pixmap(None, "No art")

    def minimumSizeHint(self) -> QSize:
        return QSize(self.SIZE, self.SIZE)

    def sizeHint(self) -> QSize:
        return QSize(self.SIZE, self.SIZE)

    def set_cover_pixmap(
        self,
        pixmap: Optional[QPixmap],
        placeholder: str = "No art",
        warning_text: str = "",
    ):
        super().set_cover_pixmap(pixmap, placeholder, warning_text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to show or hide the Cover Artwork viewer & editor")

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        QFrame.mousePressEvent(self, event)


class ArtworkPanel(QFrame):
    """Sidebar panel for viewing, setting, removing, and exporting embedded cover art."""

    SUPPORTED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

    set_art_clicked = pyqtSignal()
    set_art_from_file = pyqtSignal(object)  # Path
    remove_art_clicked = pyqtSignal()
    export_art_clicked = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumWidth(290)
        self.setAcceptDrops(True)
        self.current_payload: Optional[ArtworkPayload] = None
        self.current_warnings: list[str] = []
        self.current_title: str = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        hdr_row = QHBoxLayout()
        hdr_row.addWidget(QLabel("<b>Cover Artwork</b>"), 1)
        self.sel_badge = QLabel("No selection")
        hdr_row.addWidget(self.sel_badge)
        layout.addLayout(hdr_row)

        self.cover_box = ClickableCoverLabel()
        self.cover_box.set_cover_pixmap(None, "Select a song to view artwork")
        self.cover_box.clicked.connect(self._open_zoom)
        layout.addWidget(self.cover_box, 1)

        self.spec_label = ElidedLabel("No artwork loaded")
        layout.addWidget(self.spec_label)

        self.warn_label = ElidedLabel("")
        self.warn_label.setVisible(False)
        layout.addWidget(self.warn_label)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(5)
        self.set_btn = QPushButton("Set Art...")
        self.set_btn.setIcon(ui_icon("insert-image", QStyle.StandardPixmap.SP_DialogOpenButton))
        self.set_btn.setToolTip("Embed or replace cover art on selected song(s)")
        self.set_btn.clicked.connect(self.set_art_clicked.emit)

        self.remove_btn = QPushButton("Remove")
        self.remove_btn.setIcon(ui_icon("edit-delete", QStyle.StandardPixmap.SP_TrashIcon))
        self.remove_btn.setToolTip("Remove embedded cover art from selected song(s)")
        self.remove_btn.clicked.connect(self.remove_art_clicked.emit)

        self.export_btn = QPushButton("Export...")
        self.export_btn.setIcon(ui_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton))
        self.export_btn.setToolTip("Save embedded cover art to an image file")
        self.export_btn.clicked.connect(self.export_art_clicked.emit)

        btn_row.addWidget(self.set_btn)
        btn_row.addWidget(self.remove_btn)
        btn_row.addWidget(self.export_btn)
        layout.addLayout(btn_row)

        self.update_for_selection([], None)

    def _apply_warn_label_color(self):
        col = _warning_theme_color().name()
        self.warn_label.setStyleSheet(f"color: {col}; font-weight: 600;")

    def update_for_selection(
        self,
        selected_tracks: list[Track],
        primary_track: Optional[Track],
        payload: Optional[ArtworkPayload] = None,
        payload_prefetched: bool = False,
    ):
        count = len(selected_tracks)
        if count == 0 and primary_track is None:
            self.sel_badge.setText("No selection")
            self.current_payload = None
            self.current_warnings = []
            self.current_title = ""
            self.cover_box.set_cover_pixmap(None, "Select a song to view artwork", "")
            self.spec_label.setText("No track selected")
            self.warn_label.set_full_text("")
            self.warn_label.setVisible(False)
            self.set_btn.setEnabled(False)
            self.remove_btn.setEnabled(False)
            self.export_btn.setEnabled(False)
            return

        target = primary_track or selected_tracks[0]
        eff_tracks = selected_tracks if selected_tracks else [target]
        self.sel_badge.setText(
            f"{len(eff_tracks)} selected" if len(eff_tracks) > 1 else "1 song"
        )
        self.current_title = f"{target.artist} — {target.title}" if target.artist else target.title

        if payload_prefetched:
            pass  # caller already read the artwork once; avoid a second file read
        else:
            payload = extract_track_artwork(target.abs_path) if target.has_cover else None
            if payload is None and Path(target.abs_path).is_file():
                # Fallback check in case has_cover flag wasn't set
                payload = extract_track_artwork(target.abs_path)

        self.current_payload = payload
        if payload is not None:
            pix = QPixmap.fromImage(QImage.fromData(payload.data))
            self.cover_box.set_cover_pixmap(pix)
            self.spec_label.setText(
                f"{payload.width} × {payload.height}  ·  {payload.format_label}  ·  "
                f"{format_size(len(payload.data))}"
            )
            warnings = audit_artwork_warnings(payload)
            self.current_warnings = warnings
            if warnings:
                self._apply_warn_label_color()
                self.warn_label.set_full_text("⚠ " + "  ·  ".join(warnings))
                self.warn_label.setToolTip(
                    "Artwork warnings:\n• "
                    + "\n• ".join(warnings)
                    + "\n\nRecommended: 1:1 square JPEG or PNG, 500–3000 px, ≤2 MB."
                )
                self.warn_label.setVisible(True)
            else:
                self.warn_label.set_full_text("")
                self.warn_label.setVisible(False)
        else:
            self.current_warnings = ["Missing cover artwork"]
            self.warn_label.set_full_text("")
            self.warn_label.setVisible(False)
            self.cover_box.set_cover_pixmap(
                None,
                "No Embedded Artwork\n(Drop image or click Set Art...)",
                "⚠ Missing cover artwork\nRecommended: 1:1 square JPEG/PNG (500–3000 px, ≤2 MB)",
            )
            self.spec_label.setText("No embedded artwork")

        self.set_btn.setEnabled(len(eff_tracks) > 0)
        any_has_cover = (payload is not None) or any(t.has_cover for t in eff_tracks)
        self.remove_btn.setEnabled(any_has_cover)
        self.export_btn.setEnabled(payload is not None)

    def _open_zoom(self):
        if self.current_payload is not None:
            dlg = ArtworkZoomDialog(self.current_payload, self.current_title, self)
            dlg.exec()

    def dragEnterEvent(self, event: QDragEnterEvent):
        if self.set_btn.isEnabled() and event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    ext = Path(url.toLocalFile()).suffix.lower()
                    if ext in self.SUPPORTED_IMAGE_EXTS:
                        event.acceptProposedAction()
                        return
        event.ignore()

    def dropEvent(self, event: QDropEvent):
        if not self.set_btn.isEnabled() or not event.mimeData().hasUrls():
            event.ignore()
            return
        for url in event.mimeData().urls():
            if url.isLocalFile():
                p = Path(url.toLocalFile())
                if p.is_file() and p.suffix.lower() in self.SUPPORTED_IMAGE_EXTS:
                    event.acceptProposedAction()
                    self.set_art_from_file.emit(p)
                    return
        event.ignore()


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
        self.setWindowTitle("Riffle")
        self._restoring_ui = True
        self.resize(1380, 800)

        self.settings = settings if settings is not None else init_app_settings()
        self.library_root = ""
        self.scan_worker: Optional[ScanWorker] = None
        self.trash_worker: Optional[TrashWorker] = None
        self.meta_worker: Optional[MetadataWriteWorker] = None
        self._meta_prog: Optional[QProgressDialog] = None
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
            120, self.settings.value("sidebar_artwork_height", 250, type=int)
        )
        self._last_crate_height = max(
            120, self.settings.value("sidebar_crate_height", 340, type=int)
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

        # --- Top Bar: Editable Library Folder, Manual Scan & Progress Bar ---
        top_row = QHBoxLayout()
        top_row.addWidget(QLabel("Library Folder:"))
        self.folder_edit = QLineEdit()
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
        self.scan_btn.clicked.connect(self.start_scan)

        self.scan_progress = QProgressBar()
        self.scan_progress.setFixedWidth(160)
        self.scan_progress.setVisible(False)

        self.cancel_scan_btn = QPushButton("Cancel")
        self.cancel_scan_btn.setIcon(
            ui_icon("process-stop", QStyle.StandardPixmap.SP_DialogCancelButton)
        )
        self.cancel_scan_btn.setVisible(False)
        self.cancel_scan_btn.clicked.connect(self.cancel_scan)

        self.toggle_artwork_btn = QPushButton("Artwork")
        self.toggle_artwork_btn.setCheckable(True)
        self.toggle_artwork_btn.setChecked(True)
        self.toggle_artwork_btn.setIcon(
            ui_icon("image-x-generic", QStyle.StandardPixmap.SP_FileDialogDetailedView)
        )
        self.toggle_artwork_btn.setToolTip("Show or hide the Cover Artwork viewer & editor")
        self.toggle_artwork_btn.toggled.connect(self._on_toggle_artwork)

        self.toggle_crate_btn = QPushButton("Crate (0)")
        self.toggle_crate_btn.setCheckable(True)
        self.toggle_crate_btn.setChecked(True)
        self.toggle_crate_btn.setIcon(
            ui_icon("folder-favorites", QStyle.StandardPixmap.SP_FileDialogListView)
        )
        self.toggle_crate_btn.setToolTip("Show or hide The Crate staging panel")
        self.toggle_crate_btn.toggled.connect(self._on_toggle_crate)

        top_row.addWidget(self.folder_edit, 1)
        top_row.addWidget(self.scan_progress)
        top_row.addWidget(browse_btn)
        top_row.addWidget(self.scan_btn)
        top_row.addWidget(self.cancel_scan_btn)
        top_row.addWidget(self.toggle_artwork_btn)
        top_row.addWidget(self.toggle_crate_btn)
        main_layout.addLayout(top_row)

        # --- Symmetrical 4-Column Filter Grid ---
        filter_box = QGroupBox("Search && Filter")
        f_grid = QGridLayout(filter_box)
        f_grid.setContentsMargins(10, 8, 10, 8)
        f_grid.setHorizontalSpacing(8)
        f_grid.setVerticalSpacing(6)
        for field_col in (1, 3, 5, 7):
            f_grid.setColumnStretch(field_col, 1)

        # Row 0: Search (spans Cols 1-2) | Language (Col 3) | Genre (Col 4)
        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText(
            'Search everything (supports "exact phrase" and -exclude, e.g. jazz -live)...'
        )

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

        # Always-visible mini cover thumbnail (right edge, rows 0-2); click = toggle Artwork panel
        self.artwork_thumb = ArtworkThumb()
        self.artwork_thumb.clicked.connect(self.toggle_artwork_btn.toggle)
        f_grid.addWidget(
            self.artwork_thumb,
            0,
            8,
            3,
            1,
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight,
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

        # Row 2: Decades Strip + More Filters Toggle + Clear Filters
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

        self.more_filters_btn = QPushButton("More Filters ▸")
        self.more_filters_btn.setCheckable(True)
        self.more_filters_btn.toggled.connect(self._on_toggle_more_filters)
        decade_row.addWidget(self.more_filters_btn)

        clear_btn = QPushButton("Clear All Filters")
        clear_btn.setIcon(ui_icon("edit-clear", QStyle.StandardPixmap.SP_DialogResetButton))
        clear_btn.clicked.connect(self.clear_filters)
        decade_row.addWidget(clear_btn)

        f_grid.addWidget(_rlabel("Decades:"), 2, 0)
        f_grid.addWidget(decade_strip, 2, 1, 1, 7)

        # Row 3: Thin Separator Line (visible when More Filters is expanded)
        more_divider = QFrame()
        more_divider.setFrameShape(QFrame.Shape.HLine)
        more_divider.setFrameShadow(QFrame.Shadow.Sunken)
        f_grid.addWidget(more_divider, 3, 0, 1, 9)
        self._more_filter_widgets.append(more_divider)

        # Row 4 (More Filters): Title | Composer | Comment | Folder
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

        for col_idx, (lbl_txt, field_w) in enumerate(
            [
                ("Title:", self.title_edit),
                ("Composer:", self.composer_edit),
                ("Comment:", self.comment_edit),
                ("Folder:", self.path_edit),
            ]
        ):
            lbl = _rlabel(lbl_txt)
            f_grid.addWidget(lbl, 4, col_idx * 2)
            f_grid.addWidget(field_w, 4, col_idx * 2 + 1)
            self._more_filter_widgets.extend([lbl, field_w])

        # Row 5 (More Filters): Audio Spec | Bitrate | Length | Tag Audit
        self.audio_spec_combo = QComboBox()
        self.audio_spec_combo.addItems(
            [
                "ALL",
                "Lossless Only",
                "Hi-Res / DSD Only",
                "Lossy Only",
                "DSD (.dsf / .dff)",
                "24-bit+",
                "16-bit",
                "88.2+ kHz (Hi-Res)",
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
                "Missing Year",
                "Missing Language",
                "Missing Genre",
                "Missing Album",
                "Missing Artist",
                "Missing Composer",
                "Missing Track #",
                "Missing Cover Art",
                "Has Cover Art",
                "Missing Any Core Tag",
            ]
        )

        for col_idx, (lbl_txt, field_w) in enumerate(
            [
                ("Audio Spec:", self.audio_spec_combo),
                ("Bitrate:", br_box),
                ("Length:", dur_box),
                ("Tag Audit:", self.audit_combo),
            ]
        ):
            lbl = _rlabel(lbl_txt)
            f_grid.addWidget(lbl, 5, col_idx * 2)
            f_grid.addWidget(field_w, 5, col_idx * 2 + 1)
            self._more_filter_widgets.extend([lbl, field_w])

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

        self.table = QTableView()
        self.table.setMinimumSize(260, 90)
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.setItemDelegate(
            TagItemDelegate(self._tag_suggestions_for_column, self.table)
        )
        self.table.setAlternatingRowColors(True)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.show_context_menu)
        self.table.doubleClicked.connect(self.preview_proxy_index)
        self.table.selectionModel().selectionChanged.connect(self._on_table_selection_changed)
        self.table.selectionModel().currentChanged.connect(
            lambda *_: self._schedule_artwork_refresh()
        )

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._show_header_menu)

        self._default_table_widths = {
            0: 44,   # #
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
            17: 180, # Relative Path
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
        self.crate_panel.play_requested.connect(self._play_track_in_preview)
        self.crate_panel.copy_requested.connect(
            lambda: self._open_transfer_for_tracks("copy", self.crate_panel.tracks())
        )
        self.crate_panel.move_requested.connect(
            lambda: self._open_transfer_for_tracks("move", self.crate_panel.tracks())
        )
        self.crate_panel.create_playlist_requested.connect(
            lambda: self._open_playlist_for_tracks("create", self.crate_panel.tracks())
        )
        self.crate_panel.update_playlist_requested.connect(
            lambda: self._open_playlist_for_tracks("update", self.crate_panel.tracks())
        )
        self.crate_panel.load_playlist_requested.connect(self.load_playlist_into_crate)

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

        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.table)
        self.splitter.addWidget(self.right_sidebar)
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, False)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([max(400, 1350 - self._last_sidebar_width), self._last_sidebar_width])
        self.splitter.splitterMoved.connect(self._on_main_splitter_moved)

        main_layout.addWidget(self.splitter, 1)

        # --- Built-in Bottom Audio Preview Bar ---
        saved_vol = self.settings.value("player_volume", 80, type=int)
        self.player_bar = PreviewPlayerBar(initial_volume=saved_vol, parent=self)
        self.player_bar.setVisible(False)
        self.player_bar.prev_requested.connect(lambda: self._step_preview_track(-1))
        self.player_bar.next_requested.connect(lambda: self._step_preview_track(1))
        self.player_bar.volume_changed.connect(
            lambda v: self.settings.setValue("player_volume", v)
        )
        main_layout.addWidget(self.player_bar)

        # --- Bottom Action Bar (Strictly for Selected Table Rows) ---
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(6)
        self.stats_label = ElidedLabel("No folder scanned yet.")
        bottom_row.addWidget(self.stats_label, 1)

        select_all_btn = QPushButton("Select All")
        select_all_btn.clicked.connect(self.table.selectAll)

        self.add_crate_btn = QPushButton("+ Add to Crate")
        self.add_crate_btn.setToolTip("Add selected songs to The Crate (Ctrl+D)")
        self.add_crate_btn.clicked.connect(self.add_selected_to_crate)

        self.copy_files_btn = QPushButton("Copy Selected...")
        self.copy_files_btn.setIcon(ui_icon("edit-copy", QStyle.StandardPixmap.SP_DirLinkIcon))
        self.copy_files_btn.clicked.connect(lambda: self.open_transfer_dialog("copy"))

        self.move_files_btn = QPushButton("Move Selected...")
        self.move_files_btn.setIcon(ui_icon("folder-move", QStyle.StandardPixmap.SP_FileDialogEnd))
        self.move_files_btn.clicked.connect(lambda: self.open_transfer_dialog("move"))

        self.trash_files_btn = QPushButton("Move to Trash...")
        self.trash_files_btn.setIcon(ui_icon("user-trash", QStyle.StandardPixmap.SP_TrashIcon))
        self.trash_files_btn.clicked.connect(self.trash_selected_tracks)

        self.create_pl_btn = QPushButton("Create Playlist...")
        self.create_pl_btn.setIcon(
            ui_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton)
        )
        self.create_pl_btn.clicked.connect(lambda: self.open_playlist_dialog("create"))

        self.update_pl_btn = QPushButton("Update Playlist...")
        self.update_pl_btn.clicked.connect(lambda: self.open_playlist_dialog("update"))

        self.edit_pl_paths_btn = QPushButton("Edit Playlist Paths...")
        self.edit_pl_paths_btn.setToolTip(
            "Rewrite base path prefixes, slashes, or line endings in an existing .m3u / .m3u8 file"
        )
        self.edit_pl_paths_btn.clicked.connect(self.open_playlist_path_editor)

        bottom_row.addWidget(select_all_btn)
        bottom_row.addWidget(self.add_crate_btn)
        bottom_row.addWidget(self.copy_files_btn)
        bottom_row.addWidget(self.move_files_btn)
        bottom_row.addWidget(self.trash_files_btn)
        bottom_row.addWidget(self.create_pl_btn)
        bottom_row.addWidget(self.update_pl_btn)
        bottom_row.addWidget(self.edit_pl_paths_btn)
        main_layout.addLayout(bottom_row)

        # Pre-initialize status bar with Ignored horizontal policy so it never pops in mid-session
        sb = self.statusBar()
        sb.setSizeGripEnabled(True)
        sb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        sb.setMinimumWidth(80)

        # --- Keyboard Shortcuts ---
        copy_shortcut = QShortcut(QKeySequence.StandardKey.Copy, self.table)
        copy_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        copy_shortcut.activated.connect(self.copy_current_cell)

        del_table_shortcut = QShortcut(QKeySequence.StandardKey.Delete, self.table)
        del_table_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        del_table_shortcut.activated.connect(self.trash_selected_tracks)

        copy_aa_shortcut = QShortcut(QKeySequence("Ctrl+Shift+C"), self)
        copy_aa_shortcut.activated.connect(self.copy_current_artist_album)

        google_shortcut = QShortcut(QKeySequence("Ctrl+G"), self)
        google_shortcut.activated.connect(lambda: self.lookup_current_on_web("google"))

        crate_shortcut = QShortcut(QKeySequence("Ctrl+D"), self)
        crate_shortcut.activated.connect(self.add_selected_to_crate)

        space_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Space), self.table)
        space_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        space_shortcut.activated.connect(self._on_space_pressed)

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
        if new_size > 0 and not self.table.isColumnHidden(logical_index):
            self._table_col_widths[logical_index] = new_size
            self._schedule_ui_state_save()

    def _on_crate_section_resized(self, logical_index: int, _old_size: int, new_size: int):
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
        any_open = self.toggle_artwork_btn.isChecked() or self.toggle_crate_btn.isChecked()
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
            if self.toggle_artwork_btn.isChecked() and self.toggle_crate_btn.isChecked():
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

        hdr_state = self.settings.value("table_header_state_v2")
        if isinstance(hdr_state, QByteArray) and not hdr_state.isEmpty():
            self.table.horizontalHeader().restoreState(hdr_state)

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
            for c in range(len(TrackTableModel.COLUMNS)):
                self.table.setColumnHidden(c, c in hidden_set)

        for c in range(len(TrackTableModel.COLUMNS) - 1):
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

        for c in range(len(CratePanel.COLUMNS)):
            if not self.crate_panel.tree.isColumnHidden(c) and c in self._crate_col_widths:
                self.crate_panel.tree.setColumnWidth(c, self._crate_col_widths[c])

        art_vis = self.settings.value("artwork_visible", True, type=bool)
        crate_vis = self.settings.value("crate_visible", True, type=bool)
        self.toggle_artwork_btn.blockSignals(True)
        self.toggle_crate_btn.blockSignals(True)
        self.toggle_artwork_btn.setChecked(art_vis)
        self.toggle_crate_btn.setChecked(crate_vis)
        self.toggle_artwork_btn.blockSignals(False)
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

    def _post_show_layout_sync(self):
        if not self.isMaximized() and QApplication.platformName() != "offscreen":
            clamped = self._clamp_size_to_screen(self.size())
            if clamped != self.size():
                self.resize(clamped)
        self._apply_saved_sidebar_sizes()

    def resizeEvent(self, event: QResizeEvent):
        super().resizeEvent(event)
        if self._restoring_ui:
            return
        is_max = bool(self.windowState() & Qt.WindowState.WindowMaximized) or self.isMaximized()
        if not is_max and not self.isFullScreen() and not self.isMinimized():
            sz = self.size()
            if sz.width() >= 400 and sz.height() >= 300:
                self._last_normal_size = QSize(sz.width(), sz.height())
            self._schedule_ui_state_save()

    def changeEvent(self, event: QEvent):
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
        self.settings.setValue("table_col_widths_v2", self._encode_width_map(self._table_col_widths))
        self.settings.setValue("table_hidden_cols_v2", t_hidden)
        self.settings.setValue(
            "crate_header_state_v2", self.crate_panel.tree.header().saveState()
        )
        self.settings.setValue("crate_col_widths_v2", self._encode_width_map(self._crate_col_widths))
        self.settings.setValue("crate_hidden_cols_v2", c_hidden)
        self.settings.setValue("artwork_visible", self.toggle_artwork_btn.isChecked())
        self.settings.setValue("crate_visible", self.toggle_crate_btn.isChecked())
        self.settings.sync()

    def closeEvent(self, event: QCloseEvent):
        self._save_ui_state()
        self.player_bar.shutdown()
        if self.scan_worker and self.scan_worker.isRunning():
            self.scan_worker.cancel()
            self.scan_worker.wait(4000)
        if self.trash_worker and self.trash_worker.isRunning():
            self.trash_worker.cancel()
            self.trash_worker.wait(4000)
        if self.meta_worker and self.meta_worker.isRunning():
            self.meta_worker.cancel()
            self.meta_worker.wait(4000)
        super().closeEvent(event)

    # --- Header Column Visibility Menu ---

    def _toggle_table_column(self, col_idx: int, visible: bool):
        self.table.setColumnHidden(col_idx, not visible)
        if visible:
            saved_w = self._table_col_widths.get(
                col_idx, self._default_table_widths.get(col_idx, 100)
            )
            if self.table.columnWidth(col_idx) <= 0 and saved_w > 0:
                self.table.setColumnWidth(col_idx, saved_w)
        self._schedule_ui_state_save()

    def _show_header_menu(self, pos):
        menu = QMenu(self)
        header = self.table.horizontalHeader()
        for col_idx, name in enumerate(TrackTableModel.COLUMNS):
            act = QAction(name, menu)
            act.setCheckable(True)
            act.setChecked(not self.table.isColumnHidden(col_idx))
            if col_idx == 1:
                act.setEnabled(False)
            act.toggled.connect(
                lambda checked, c=col_idx: self._toggle_table_column(c, checked)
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
            if folder != self.library_root:
                self.model.set_tracks([])
                self._reset_dynamic_combos()
            self.library_root = folder
            self.folder_edit.setText(folder)
            self.settings.setValue("last_folder", folder)
            self.stats_label.setText("Folder ready. Click 'Scan' to load songs.")

    def _reset_dynamic_combos(self):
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

        if self.scan_worker and self.scan_worker.isRunning():
            return

        if resolved_str != self.library_root:
            self.model.set_tracks([])
            self._reset_dynamic_combos()
        self.library_root = resolved_str
        self.folder_edit.setText(resolved_str)
        self.settings.setValue("last_folder", resolved_str)

        self.scan_btn.setEnabled(False)
        self.cancel_scan_btn.setVisible(True)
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

    @staticmethod
    def _populate_tag_combo(combo: QComboBox, values: list[str], include_untagged: bool = True):
        prev = combo.currentText()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("ALL")
        if include_untagged:
            combo.addItem(UNTAGGED_FILTER)
        combo.addItems(values)
        idx = combo.findText(prev)
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)

    def _refresh_filter_combos_from_model(self):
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
        self._populate_tag_combo(self.format_combo, formats, include_untagged=False)
        self._populate_tag_combo(self.genre_combo, genres, include_untagged=True)
        self._populate_tag_combo(self.language_combo, languages, include_untagged=True)

    def on_scan_finished(self, tracks: list[Track]):
        self.scan_btn.setEnabled(True)
        self.cancel_scan_btn.setVisible(False)
        self.scan_progress.setVisible(False)
        self.model.set_tracks(tracks)
        self._refresh_filter_combos_from_model()
        self.apply_filters()
        self._refresh_artwork_panel()

    def on_scan_error(self, message: str):
        self.scan_btn.setEnabled(True)
        self.cancel_scan_btn.setVisible(False)
        self.scan_progress.setVisible(False)
        QMessageBox.critical(self, "Scan Error", message)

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
        self.apply_filters()

    def apply_filters(self):
        self._filter_timer.stop()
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
        )
        self.proxy.set_criteria(criteria)
        self._update_more_filters_button_label()
        self.update_stats()

    # --- Selection & Stats ---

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
            self._play_track_in_preview(track)

    def _play_track_in_preview(self, track: Track):
        if self.model.is_trashed(track.abs_path):
            self.statusBar().showMessage(
                "Cannot play: song was moved to Trash (click Scan to refresh).", 3000
            )
            return
        self.player_bar.play_track(track)

    def _on_space_pressed(self):
        cur_track = self.current_or_first_selected_track()
        if self.player_bar.current_track is not None:
            if cur_track and cur_track.abs_path != self.player_bar.current_track.abs_path:
                self._play_track_in_preview(cur_track)
            else:
                self.player_bar.toggle_play_pause()
        elif cur_track is not None:
            self._play_track_in_preview(cur_track)

    def _step_preview_track(self, delta: int):
        row_count = self.proxy.rowCount()
        if row_count == 0:
            return
        cur_playing = self.player_bar.current_track
        start_row = 0
        if cur_playing is not None:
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

    # --- Web Release Date Lookup & Clipboard Helpers ---

    def lookup_track_on_web(self, track: Track, provider: str = "google"):
        url = build_web_lookup_url(track, provider)
        QDesktopServices.openUrl(url)
        self.statusBar().showMessage(
            f"Opened {provider.title()} search for: {build_artist_album_text(track)}", 3000
        )

    def lookup_current_on_web(self, provider: str = "google"):
        track = self.current_or_first_selected_track()
        if track is None:
            QMessageBox.information(
                self, "No Song Selected", "Select a song first to search on the web."
            )
            return
        self.lookup_track_on_web(track, provider)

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
        release_query = build_release_date_query(track)

        menu = QMenu(self)

        if (
            idx.column() in TrackTableModel.COLUMN_TO_TAG_FIELD
            and not self.model.is_trashed(track.abs_path)
        ):
            edit_cell_act = QAction(f"Edit {col_name}...\tF2", self)
            edit_cell_act.setIcon(
                ui_icon("document-edit", QStyle.StandardPixmap.SP_FileDialogDetailedView)
            )
            edit_cell_act.triggered.connect(lambda: self.table.edit(idx))
            menu.addAction(edit_cell_act)
            menu.addSeparator()

        preview_act = QAction("Preview in Riffle (Double-Click / Space)", self)
        preview_act.setIcon(ui_icon("media-playback-start", QStyle.StandardPixmap.SP_MediaPlay))
        preview_act.triggered.connect(lambda: self._play_track_in_preview(track))
        menu.addAction(preview_act)

        ext_play_act = QAction("Play in External Music App", self)
        ext_play_act.triggered.connect(lambda: self.open_in_external_app(track))
        menu.addAction(ext_play_act)

        open_dir_act = QAction("Open Containing Folder", self)
        open_dir_act.setIcon(ui_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon))
        open_dir_act.triggered.connect(
            lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(Path(track.abs_path).parent))
            )
        )
        menu.addAction(open_dir_act)

        menu.addSeparator()

        google_act = QAction(
            f'Search Google: Release Date ("{artist_album[:36]}")\tCtrl+G', self
        )
        google_act.setIcon(ui_icon("edit-find", QStyle.StandardPixmap.SP_FileDialogContentsView))
        google_act.triggered.connect(lambda: self.lookup_track_on_web(track, "google"))
        menu.addAction(google_act)

        web_menu = menu.addMenu("More Web Lookups")
        mb_act = QAction("Lookup Release on MusicBrainz", self)
        mb_act.triggered.connect(lambda: self.lookup_track_on_web(track, "musicbrainz"))
        web_menu.addAction(mb_act)

        discogs_act = QAction("Lookup Master Release on Discogs", self)
        discogs_act.triggered.connect(lambda: self.lookup_track_on_web(track, "discogs"))
        web_menu.addAction(discogs_act)

        menu.addSeparator()

        copy_aa_act = QAction(f'Copy Artist - Album ("{artist_album[:34]}")\tCtrl+Shift+C', self)
        copy_aa_act.triggered.connect(lambda: self._copy_text(artist_album))
        menu.addAction(copy_aa_act)

        copy_rq_act = QAction("Copy Release Date Search Query", self)
        copy_rq_act.triggered.connect(lambda: self._copy_text(release_query))
        menu.addAction(copy_rq_act)

        artist_title = f"{track.artist} - {track.title}" if track.artist else track.title
        copy_at_act = QAction("Copy Artist - Title", self)
        copy_at_act.triggered.connect(lambda: self._copy_text(artist_title))
        menu.addAction(copy_at_act)

        copy_cell_act = QAction(f'Copy {col_name} ("{cell_text[:32]}")\tCtrl+C', self)
        copy_cell_act.triggered.connect(lambda: self._copy_text(cell_text))
        menu.addAction(copy_cell_act)

        copy_path_act = QAction("Copy Full File Path", self)
        copy_path_act.triggered.connect(lambda: self._copy_text(track.abs_path))
        menu.addAction(copy_path_act)

        qf_menu = menu.addMenu("Filter by This Song's...")
        if track.artist:
            a_act = QAction(f"Artist: {track.artist}", self)
            a_act.triggered.connect(lambda: self.artist_edit.setText(track.artist))
            qf_menu.addAction(a_act)
        if track.album:
            alb_act = QAction(f"Album: {track.album}", self)
            alb_act.triggered.connect(lambda: self.album_edit.setText(track.album))
            qf_menu.addAction(alb_act)
        lang_label = track.language or UNTAGGED_FILTER
        l_act = QAction(f"Language: {lang_label}", self)
        l_act.triggered.connect(
            lambda: self._quick_filter_combo(self.language_combo, track.language)
        )
        qf_menu.addAction(l_act)

        gen_label = track.genre or UNTAGGED_FILTER
        g_act = QAction(f"Genre: {gen_label}", self)
        g_act.triggered.connect(
            lambda: self._quick_filter_combo(self.genre_combo, track.genre)
        )
        qf_menu.addAction(g_act)

        if track.year is not None:
            y_act = QAction(f"Year: {track.year}", self)
            y_act.triggered.connect(lambda: self.set_year_range(track.year, track.year))
            qf_menu.addAction(y_act)

        menu.addSeparator()

        set_art_act = QAction("Set / Replace Cover Artwork...", self)
        set_art_act.setIcon(ui_icon("insert-image", QStyle.StandardPixmap.SP_DialogOpenButton))
        set_art_act.triggered.connect(self.prompt_and_set_artwork)
        menu.addAction(set_art_act)

        if track.has_cover or any(t.has_cover for t in self.selected_tracks()):
            rem_art_act = QAction("Remove Cover Artwork...", self)
            rem_art_act.triggered.connect(self.remove_selected_artwork)
            menu.addAction(rem_art_act)

        menu.addSeparator()

        add_crate_act = QAction("Add Selected to Crate\tCtrl+D", self)
        add_crate_act.triggered.connect(self.add_selected_to_crate)
        menu.addAction(add_crate_act)

        copy_files_act = QAction("Copy Selected Files...", self)
        copy_files_act.triggered.connect(lambda: self.open_transfer_dialog("copy"))
        menu.addAction(copy_files_act)

        move_files_act = QAction("Move Selected Files (Verified)...", self)
        move_files_act.triggered.connect(lambda: self.open_transfer_dialog("move"))
        menu.addAction(move_files_act)

        trash_files_act = QAction("Move Selected to Trash...\tDel", self)
        trash_files_act.setIcon(ui_icon("user-trash", QStyle.StandardPixmap.SP_TrashIcon))
        trash_files_act.triggered.connect(self.trash_selected_tracks)
        menu.addAction(trash_files_act)

        menu.addSeparator()

        create_pl_act = QAction("Create Playlist from Selected...", self)
        create_pl_act.triggered.connect(lambda: self.open_playlist_dialog("create"))
        menu.addAction(create_pl_act)

        update_pl_act = QAction("Update Existing Playlist with Selected...", self)
        update_pl_act.triggered.connect(lambda: self.open_playlist_dialog("update"))
        menu.addAction(update_pl_act)

        menu.exec(self.table.viewport().mapToGlobal(pos))

    # --- The Crate Operations ---

    # --- Sidebar Visibility, F2 Tag Editing & Cover Artwork Operations ---

    def _sync_right_sidebar_visibility(self):
        any_open = self.toggle_artwork_btn.isChecked() or self.toggle_crate_btn.isChecked()
        self.right_sidebar.setVisible(any_open)
        if any_open:
            self._apply_saved_sidebar_sizes()

    def _on_toggle_artwork(self, checked: bool):
        if not checked:
            self._capture_live_sidebar_sizes()
        self.artwork_panel.setVisible(checked)
        self._sync_right_sidebar_visibility()
        if checked:
            self._refresh_artwork_panel()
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
            self.artwork_thumb.set_cover_pixmap(None, "No art")

        if self.toggle_artwork_btn.isChecked():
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
            val_disp = f'"{new_value}"' if new_value else "(clear / empty)"
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle(f"Edit {col_label}")
            box.setText(
                f"You have <b>{len(sel)}</b> songs selected.\n\n"
                f"Apply <b>{col_label} = {val_disp}</b> to all {len(sel)} selected songs, "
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

        if len(tracks) > 1:
            ans = QMessageBox.question(
                self,
                "Embed Cover Artwork",
                f"Embed '{img_path.name}' ({payload.width}×{payload.height} {payload.format_label}) "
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

    def _start_metadata_write(
        self,
        tracks: list[Track],
        label: str,
        tag_changes: Optional[dict[str, str]] = None,
        artwork_mode: Optional[str] = None,
        artwork_payload: Optional[ArtworkPayload] = None,
    ):
        if self.meta_worker and self.meta_worker.isRunning():
            QMessageBox.information(
                self, "Busy", "Please wait for the current tag save to finish."
            )
            return

        self._release_player_if_affected(tracks)
        lib_path = Path(self.library_root) if self.library_root else None

        self._meta_prog = QProgressDialog(f"{label}...", "Cancel", 0, len(tracks), self)
        self._meta_prog.setWindowTitle(label)
        self._meta_prog.setWindowModality(Qt.WindowModality.WindowModal)
        self._meta_prog.setAutoClose(False)
        self._meta_prog.setAutoReset(False)
        self._meta_prog.setMinimumDuration(250)

        self._meta_label = label
        self.meta_worker = MetadataWriteWorker(
            tracks=tracks,
            library_root=lib_path,
            tag_changes=tag_changes,
            artwork_mode=artwork_mode,
            artwork_payload=artwork_payload,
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
        if self._meta_prog is not None:
            try:
                self._meta_prog.canceled.disconnect()
            except TypeError:
                pass
            self._meta_prog.close()
            self._meta_prog.deleteLater()
            self._meta_prog = None

        if updated_pairs:
            self.model.apply_updated_tracks(updated_pairs)
            self.crate_panel.apply_updated_tracks(updated_pairs)
            self._refresh_filter_combos_from_model()
            self.proxy.invalidate()
            self.update_stats()
            self._refresh_artwork_panel()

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

    def _on_crate_changed(self):
        n = self.crate_panel.count()
        self.toggle_crate_btn.setText(f"Crate ({n})")

    def add_selected_to_crate(self):
        tracks = self.selected_tracks()
        if not tracks:
            QMessageBox.information(self, "No Selection", "Select one or more songs first.")
            return
        if not self.crate_panel.isVisible():
            self.toggle_crate_btn.setChecked(True)
        added, skipped = self.crate_panel.add_tracks(tracks)
        msg = f"Added {added} song(s) to Crate"
        if skipped:
            msg += f" ({skipped} already in Crate)"
        self.statusBar().showMessage(msg, 3000)

    def load_playlist_into_crate(self):
        all_tracks = self.model.active_tracks()
        if not all_tracks:
            QMessageBox.information(
                self,
                "Scan Library First",
                "Please scan a music folder first so playlist entries can be matched.",
            )
            return

        last_dir = self.settings.value("last_playlist_dir", str(Path.home()), type=str)
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Load Playlist into Crate",
            last_dir,
            "Playlists (*.m3u8 *.m3u);;All Files (*)",
        )
        if not path_str:
            return

        pl_path = Path(path_str)
        self.settings.setValue("last_playlist_dir", str(pl_path.parent))
        try:
            matched, unmatched = resolve_playlist_tracks(pl_path, all_tracks)
        except Exception as exc:
            QMessageBox.critical(self, "Load Error", f"Could not read playlist:\n{exc}")
            return

        if not matched:
            QMessageBox.warning(
                self,
                "No Matching Songs",
                f"None of the {len(unmatched)} entries in '{pl_path.name}' matched your scanned folder.",
            )
            return

        if self.crate_panel.count() > 0:
            ans = QMessageBox.question(
                self,
                "Load into Crate",
                f"Found {len(matched)} matching songs in '{pl_path.name}'.\n\n"
                "Click Yes to replace current Crate items, or No to append to existing Crate.",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.No,
            )
            if ans == QMessageBox.StandardButton.Cancel:
                return
            if ans == QMessageBox.StandardButton.Yes:
                self.crate_panel.clear_all()

        added, skipped = self.crate_panel.add_tracks(matched)
        info = f"Loaded {added} song(s) into Crate"
        if skipped:
            info += f" ({skipped} duplicates skipped)"
        if unmatched:
            QMessageBox.warning(
                self,
                "Loaded with Missing Entries",
                f"{info}.\n\n{len(unmatched)} playlist entry(s) were not found:\n"
                + "\n".join(unmatched[:8]),
            )
        else:
            self.statusBar().showMessage(info, 3500)

    # --- Copy, Verified Move, Move to Trash & Playlist Triggers ---

    def _on_tracks_moved(self, moved_pairs: list[tuple[str, Path]]):
        lib_path = Path(self.library_root) if self.library_root else None
        self.model.apply_moved_paths(moved_pairs, lib_path)
        self.crate_panel.apply_moved_paths(moved_pairs, lib_path)
        self._refresh_filter_combos_from_model()
        self.apply_filters()
        self._refresh_artwork_panel()

    def _on_tracks_trashed(self, trashed_paths: list[str]):
        removed = set(trashed_paths)
        self.model.mark_trashed_paths(removed)
        self.crate_panel.remove_by_paths(removed)
        self.table.clearSelection()
        self.table.setCurrentIndex(QModelIndex())
        self.table.viewport().update()
        self.update_stats()
        self._refresh_artwork_panel()

    def _open_transfer_for_tracks(self, mode: str, tracks: list[Track]):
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

    def _open_playlist_for_tracks(self, mode: str, tracks: list[Track]):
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
        dlg.exec()

    def trash_selected_tracks(self):
        tracks = self.selected_tracks()
        if not tracks:
            QMessageBox.information(self, "No Selection", "Select one or more songs in the table first.")
            return

        total_bytes = sum(t.size for t in tracks)
        preview_names = "\n".join(f"• {Path(t.abs_path).name}" for t in tracks[:6])
        if len(tracks) > 6:
            preview_names += f"\n… and {len(tracks) - 6} more"

        ans = QMessageBox.question(
            self,
            "Move Songs to Trash",
            f"Move <b>{len(tracks)}</b> song(s) (<b>{format_size(total_bytes)}</b>) to Trash?\n\n"
            f"{preview_names}\n\n"
            "You can restore them manually from your system Trash.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        if self.trash_worker and self.trash_worker.isRunning():
            return

        self._release_player_if_affected(tracks)
        self.trash_files_btn.setEnabled(False)

        self._trash_prog = QProgressDialog(
            "Moving songs to Trash...", "Cancel", 0, len(tracks), self
        )
        self._trash_prog.setWindowTitle("Moving to Trash")
        self._trash_prog.setWindowModality(Qt.WindowModality.WindowModal)
        self._trash_prog.setAutoClose(False)
        self._trash_prog.setAutoReset(False)
        self._trash_prog.setMinimumDuration(250)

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
        self.trash_files_btn.setEnabled(True)
        if hasattr(self, "_trash_prog") and self._trash_prog is not None:
            self._trash_prog.canceled.disconnect()
            self._trash_prog.close()
            self._trash_prog.deleteLater()
            self._trash_prog = None

        if trashed_paths:
            self._on_tracks_trashed(trashed_paths)

        summary = f"Moved to Trash: {trashed}"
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


def load_app_icon() -> QIcon:
    app_root = Path(__file__).resolve().parent.parent
    for folder in (app_root / "assets", app_root):
        for name in ("Riffle_Icon.png", "Riffle_Icon.jpg", "Riffle_Icon.jpeg"):
            icon_path = folder / name
            if icon_path.is_file():
                return QIcon(str(icon_path))
    return QIcon.fromTheme("riffle")


def main():
    app = QApplication(sys.argv)
    app.setDesktopFileName("Riffle")

    icon = load_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    window = MainWindow()
    if not icon.isNull():
        window.setWindowIcon(icon)
    app.aboutToQuit.connect(window._save_ui_state)

    # Allow clean Ctrl+C exit from terminal while still flushing UI settings
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    sig_timer = QTimer()
    sig_timer.start(400)
    sig_timer.timeout.connect(lambda: None)

    window.show_with_saved_state()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
