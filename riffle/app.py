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
    UndoOrganizeWorker,
    _plan_companion_moves,
    build_organize_plan,
    check_organize_disk_space,
    get_track_tag,
    is_absolute_pattern,
    prune_empty_dirs,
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
    extract_track_artwork,
    prepare_artwork_payload,
    prepare_artwork_payload_from_bytes,
    prepare_artwork_payload_from_image,
    read_all_track_tags,
    validate_new_tag_key,
)
from riffle.undo import (
    ArtworkEditAction,
    CrateSnapshotAction,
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

UNTAGGED_FILTER = "<Untagged>"
QUERY_TOKEN_RE = re.compile(r'(-?)"([^"]*)"|(\S+)')
RIFFLE_TRACKS_MIME = "application/x-riffle-tracks"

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


def make_move_icon() -> QIcon:
    """Crisp monochrome line-art Move icon (folder + arrow) matching system symbolic icons."""
    app_inst = QApplication.instance()
    fg = (
        app_inst.palette().color(QPalette.ColorRole.ButtonText)
        if app_inst is not None
        else QColor(220, 220, 220)
    )
    pix = QPixmap(24, 24)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(fg, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    # Minimal folder outline (open on right for the arrow)
    painter.drawPolyline(
        QPolygon(
            [
                QPoint(14, 7),
                QPoint(10, 7),
                QPoint(8, 5),
                QPoint(3, 5),
                QPoint(3, 18),
                QPoint(14, 18),
            ]
        )
    )
    # Crisp right-pointing arrow
    painter.drawLine(10, 12, 20, 12)
    painter.drawPolyline(QPolygon([QPoint(16, 8), QPoint(20, 12), QPoint(16, 16)]))
    painter.end()
    return QIcon(pix)


def make_clear_list_icon() -> QIcon:
    """Crisp monochrome line-art Clear List icon (list lines + x) matching system symbolic icons."""
    app_inst = QApplication.instance()
    fg = (
        app_inst.palette().color(QPalette.ColorRole.ButtonText)
        if app_inst is not None
        else QColor(220, 220, 220)
    )
    pix = QPixmap(24, 24)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(fg, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    # Three list lines (bottom two shortened to leave room for the ×)
    painter.drawLine(3, 6, 19, 6)
    painter.drawLine(3, 12, 13, 12)
    painter.drawLine(3, 18, 11, 18)
    # Crisp × at bottom-right
    painter.drawLine(15, 13, 21, 19)
    painter.drawLine(21, 13, 15, 19)
    painter.end()
    return QIcon(pix)


def make_broom_icon() -> QIcon:
    """Crisp monochrome line-art broomstick icon matching system symbolic icons."""
    app_inst = QApplication.instance()
    fg = (
        app_inst.palette().color(QPalette.ColorRole.ButtonText)
        if app_inst is not None
        else QColor(220, 220, 220)
    )
    pix = QPixmap(24, 24)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(fg, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    # Diagonal broomstick handle (top-right -> center)
    painter.drawLine(QPointF(20.0, 3.5), QPointF(11.5, 12.0))
    # Collar binding across the neck
    painter.drawLine(QPointF(8.5, 9.2), QPointF(14.8, 15.5))
    # Flared bristle fan sweeping down-left
    bristle_path = QPainterPath()
    bristle_path.moveTo(8.5, 9.2)
    bristle_path.quadTo(5.5, 12.5, 2.8, 16.2)
    bristle_path.lineTo(7.8, 21.2)
    bristle_path.quadTo(11.5, 18.5, 14.8, 15.5)
    bristle_path.closeSubpath()
    painter.drawPath(bristle_path)
    # Inner bristle strokes
    painter.drawLine(QPointF(10.4, 13.6), QPointF(5.2, 18.6))
    painter.drawLine(QPointF(12.2, 15.2), QPointF(6.8, 20.0))
    painter.end()
    return QIcon(pix)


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


def format_bit_depth(track: Track) -> str:
    if track.fmt in {"DSF", "DFF"}:
        return "1-bit (DSD)"
    if track.bit_depth > 0:
        return f"{track.bit_depth}-bit"
    return ""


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


_SMART_FIELD_ALIASES: dict[str, str] = {
    "title": "title",
    "t": "title",
    "artist": "artist",
    "a": "artist",
    "albumartist": "album_artist",
    "aa": "album_artist",
    "album": "album",
    "alb": "album",
    "genre": "genre",
    "g": "genre",
    "lang": "language",
    "language": "language",
    "l": "language",
    "composer": "composer",
    "comp": "composer",
    "comment": "comment",
    "c": "comment",
    "fmt": "fmt",
    "format": "fmt",
    "ext": "fmt",
    "path": "path",
    "folder": "path",
    "file": "path",
    "year": "year",
    "date": "year",
    "y": "year",
}

_SMART_TOKEN_RE = re.compile(
    r'\||'
    r'(?P<spec_neg>-)?(?P<spec_num>\d+(?:\.\d+)?)[\s-]*(?P<spec_unit>khz|kbps|bit)(?=$|[\s|])|'
    r'(?P<neg>-)?(?:(?P<field>[A-Za-z]+):)?(?:"(?P<qval>[^"]*)(?:"|$)|(?P<bval>[^\s|]+))',
    re.IGNORECASE,
)
_YEAR_RANGE_RE = re.compile(r"^(\d{4})-(\d{4})$")
_YEAR_CMP_RE = re.compile(r"^(>=|<=|>|<)(\d{4})$")
_PUNCT_FOLD_RE = re.compile(r"[/_\-.,()\[\]:;!?&]+")


def normalize_search_str(text: str) -> str:
    """Accent-stripped, quote/dash-normalized lowercase string for forgiving search."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    out = stripped.lower()
    out = (
        out.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u00b4", "'")
        .replace("`", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2013", "-")
        .replace("\u2014", "-")
    )
    return out


def fold_search_punct(norm_text: str) -> str:
    """Punctuation-folded form: strips apostrophes and turns slashes/dashes into spaces."""
    if not norm_text:
        return ""
    s = norm_text.replace("'", "")
    s = _PUNCT_FOLD_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass(frozen=True)
class SearchTerm:
    field: Optional[str]  # canonical field name or None for everything
    norm: str
    folded: str
    negated: bool = False
    year_min: Optional[int] = None
    year_max: Optional[int] = None
    spec_num: Optional[float] = None


def parse_smart_search(query: str) -> list[list[SearchTerm]]:
    """Parse search query into AND-of-OR groups with field prefixes, year ranges, quotes & negation.

    Examples:
      - 'jazz | blues -live' -> [[jazz, blues], [-live]]
      - 'rock flac OR dsf'   -> [[rock], [flac, dsf]]
      - 'artist:"pink floyd" year:1970-1979' -> [[artist:pink floyd], [year:1970-1979]]
    """
    raw = query.strip()
    if not raw:
        return []

    groups: list[list[SearchTerm]] = []
    pending_or = False

    for m in _SMART_TOKEN_RE.finditer(raw):
        tok = m.group(0)
        if tok == "|":
            if groups:
                pending_or = True
            continue

        spec_unit = m.group("spec_unit")
        if spec_unit is not None:
            unit_l = spec_unit.lower()
            try:
                num_val = float(m.group("spec_num"))
            except (TypeError, ValueError):
                continue
            spec_field = f"_spec_{unit_l}"
            norm_tok = normalize_search_str(f"{m.group('spec_num')}{unit_l}")
            term = SearchTerm(
                field=spec_field,
                norm=norm_tok,
                folded=fold_search_punct(norm_tok),
                negated=bool(m.group("spec_neg")),
                spec_num=num_val,
            )
            if pending_or and groups:
                groups[-1].append(term)
                pending_or = False
            else:
                groups.append([term])
                pending_or = False
            continue

        neg = bool(m.group("neg"))
        raw_field = m.group("field")
        qval = m.group("qval")
        bval = m.group("bval")

        # Standalone uppercase OR acts as boolean OR (lowercase 'or' searches normally, e.g. 'dead or alive')
        if not neg and raw_field is None and qval is None and bval == "OR":
            if groups:
                pending_or = True
            continue

        # Ignore bare dangling field prefix while typing (e.g. 'artist:' before typing a name)
        if raw_field is None and qval is None and bval and bval.endswith(":"):
            if bval[:-1].lower() in _SMART_FIELD_ALIASES:
                continue

        val_raw = qval if qval is not None else (bval or "")
        field_key: Optional[str] = None
        if raw_field is not None:
            mapped = _SMART_FIELD_ALIASES.get(raw_field.lower())
            if mapped is not None:
                field_key = mapped
            else:
                # Unknown prefix (e.g. 're:zero' or 'http:foo'): treat entire token as general text
                val_raw = f"{raw_field}:{val_raw}"

        norm_val = normalize_search_str(val_raw).strip()
        if not norm_val:
            continue
        folded_val = fold_search_punct(norm_val)

        # Standalone unquoted quality keywords match exact audio flags (never polluting general text)
        if field_key is None and qval is None and norm_val in {"lossless", "lossy", "hires", "hi-res", "dsd"}:
            field_key = "_spec_quality"
            if norm_val == "hi-res":
                norm_val = "hires"
                folded_val = "hires"

        y_min: Optional[int] = None
        y_max: Optional[int] = None
        if field_key == "year":
            rm = _YEAR_RANGE_RE.match(norm_val)
            cm = _YEAR_CMP_RE.match(norm_val)
            if rm:
                y1, y2 = int(rm.group(1)), int(rm.group(2))
                y_min, y_max = (min(y1, y2), max(y1, y2))
            elif cm:
                op, yr = cm.group(1), int(cm.group(2))
                if op == ">=":
                    y_min = yr
                elif op == ">":
                    y_min = yr + 1
                elif op == "<=":
                    y_max = yr
                elif op == "<":
                    y_max = yr - 1

        term = SearchTerm(
            field=field_key,
            norm=norm_val,
            folded=folded_val,
            negated=neg,
            year_min=y_min,
            year_max=y_max,
        )
        if pending_or and groups:
            groups[-1].append(term)
            pending_or = False
        else:
            groups.append([term])
            pending_or = False

    return groups


def build_track_search_haystack(track: Track) -> tuple[str, str]:
    """Build (accent_normalized, punctuation_folded) searchable haystack from real tags and path."""
    raw = (
        f"{track.title} {track.artist} {track.album_artist} {track.album} "
        f"{track.composer} {track.genre} {track.language} {track.comment} "
        f"{track.raw_date} {track.fmt} {track.rel_path}"
    )
    norm = normalize_search_str(raw)
    return norm, fold_search_punct(norm)


def _match_text_pair(term: SearchTerm, norm_text: str, folded_text: str) -> bool:
    if term.norm in norm_text:
        return True
    if term.folded and term.folded in folded_text:
        return True
    return False


def _track_matches_term(track: Track, term: SearchTerm, norm_all: str, folded_all: str) -> bool:
    if term.field is None:
        matched = _match_text_pair(term, norm_all, folded_all)
    elif term.field == "_spec_khz":
        matched = (
            term.spec_num is not None
            and track.sample_rate > 0
            and abs((track.sample_rate / 1000.0) - term.spec_num) < 0.05
        )
    elif term.field == "_spec_bit":
        eff_bd = 1 if track.fmt in {"DSF", "DFF"} else track.bit_depth
        matched = (
            term.spec_num is not None
            and eff_bd > 0
            and eff_bd == int(round(term.spec_num))
        )
    elif term.field == "_spec_kbps":
        matched = (
            term.spec_num is not None
            and track.bitrate > 0
            and track.bitrate == int(round(term.spec_num))
        )
    elif term.field == "_spec_quality":
        if term.norm == "lossless":
            matched = bool(track.is_lossless)
        elif term.norm == "lossy":
            matched = not track.is_lossless
        elif term.norm == "hires":
            matched = bool(track.is_hires)
        elif term.norm == "dsd":
            matched = track.fmt in {"DSF", "DFF"}
        else:
            matched = False
    elif term.field == "fmt" and term.norm == "dsd":
        matched = track.fmt in {"DSF", "DFF"}
    elif term.field == "year":
        if term.year_min is not None or term.year_max is not None:
            if track.year is None:
                matched = False
            else:
                matched = True
                if term.year_min is not None and track.year < term.year_min:
                    matched = False
                if term.year_max is not None and track.year > term.year_max:
                    matched = False
        else:
            yr_text = normalize_search_str(f"{track.raw_date} {track.year or ''}")
            matched = _match_text_pair(term, yr_text, fold_search_punct(yr_text))
    else:
        if term.field == "artist":
            raw_val = f"{track.artist} {track.album_artist}"
        elif term.field == "path":
            raw_val = f"{track.rel_path} {track.abs_path}"
        else:
            raw_val = str(getattr(track, term.field, "") or "")
        nv = normalize_search_str(raw_val)
        matched = _match_text_pair(term, nv, fold_search_punct(nv))
    return (not matched) if term.negated else matched


DEFAULT_GOOGLE_SEARCH_TEMPLATE = "%artist% - %album% full release date"
DEFAULT_GOOGLE_SEARCH_PRESETS: list[str] = [
    "%artist% - %album% full release date",
    "%artist% - %title% lyrics",
    "%artist% - %album% cover art",
    "%artist% - %title% album",
    "%artist% - %album% discogs",
]
GOOGLE_TAG_CHIPS: list[tuple[str, str]] = [
    ("%artist%", "Artist"),
    ("%albumartist%", "Album Artist"),
    ("%album%", "Album"),
    ("%title%", "Title"),
    ("%year%", "Year"),
    ("%date%", "Full Date"),
    ("%genre%", "Genre"),
    ("%composer%", "Composer"),
    ("%language%", "Language"),
    ("%_filename%", "Filename"),
]

_GOOGLE_TAG_TOKEN_RE = re.compile(r"%([A-Za-z0-9_ ]+)%")


def build_artist_album_text(track: Track) -> str:
    artist = track.artist.strip() or track.album_artist.strip()
    album_or_title = track.album.strip() or track.title.strip()
    if artist and album_or_title:
        return f"{artist} - {album_or_title}"
    return album_or_title or artist


def build_release_date_query(track: Track) -> str:
    base = build_artist_album_text(track)
    return f"{base} full release date".strip()


def build_custom_google_query(track: Track, template: Optional[str] = None) -> str:
    """Evaluates a %tag% + custom text Google search template for a Track."""
    tpl = (template or "").strip()
    if not tpl:
        return build_release_date_query(track)

    def _replace_token(m: re.Match) -> str:
        raw_key = m.group(1).strip()
        val = get_track_tag(track, raw_key).strip()
        if not val and raw_key.lower().replace(" ", "") == "artist":
            val = (track.album_artist or "").strip()
        return val if val else "\x00EMPTY\x00"

    evaluated = _GOOGLE_TAG_TOKEN_RE.sub(_replace_token, tpl)
    # Clean up separators adjacent to empty placeholders
    evaluated = re.sub(r"\s*[-–—]+\s*\x00EMPTY\x00", " ", evaluated)
    evaluated = re.sub(r"\x00EMPTY\x00\s*[-–—]+\s*", " ", evaluated)
    evaluated = evaluated.replace("\x00EMPTY\x00", " ")
    evaluated = re.sub(r"^\s*[-–—]+\s*", "", evaluated)
    evaluated = re.sub(r"\s*[-–—]+\s*$", "", evaluated)
    evaluated = re.sub(r"\s+", " ", evaluated).strip()
    return evaluated or build_artist_album_text(track)


def build_web_lookup_url(
    track: Track,
    provider: str = "google",
    custom_template: Optional[str] = None,
) -> QUrl:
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
    q = (
        build_custom_google_query(track, custom_template)
        if custom_template is not None
        else build_release_date_query(track)
    )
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
        "Absolute Path",
        "Track Gain",
        "Track Peak",
        "Album Gain",
        "Album Peak",
        "Bit Depth",
    ]
    DEFAULT_HIDDEN_COLS = {11, 12, 13, 14, 15, 16, 18, 19, 20, 21}
    RIGHT_ALIGNED_COLS = {0, 6, 7, 8, 9, 10, 12, 15, 18, 19, 20, 21, 22}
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
    RG_COLUMN_TO_FIELD = {
        18: "rg_track_gain",
        19: "rg_track_peak",
        20: "rg_album_gain",
        21: "rg_album_peak",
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
        self._session_edits: dict[str, dict[str, str]] = {}  # abs_path -> {field: original_val}

    @staticmethod
    def _field_value_for_track(track: Track, field_name: str) -> str:
        if field_name in ("date", "year"):
            return track.raw_date or (str(track.year) if track.year is not None else "")
        if field_name == "track_num":
            if track.track_num is None:
                return ""
            return f"{track.track_num}/{track.track_total}" if track.track_total else str(track.track_num)
        if field_name == "disc_num":
            if track.disc_num is None:
                return ""
            return f"{track.disc_num}/{track.disc_total}" if track.disc_total else str(track.disc_num)
        return str(getattr(track, field_name, "") or "")

    def record_session_tag_edits(
        self,
        before_by_path: dict[str, dict[str, str]],
        updated_pairs: list[tuple[str, Track]],
    ):
        for old_abs, new_trk in updated_pairs:
            prev_fields = before_by_path.get(old_abs)
            if not prev_fields:
                try:
                    prev_fields = before_by_path.get(str(Path(old_abs).resolve()))
                except OSError:
                    prev_fields = None
            if not prev_fields:
                continue
            entry = self._session_edits.setdefault(new_trk.abs_path, {})
            for field_name, before_val in prev_fields.items():
                baseline = entry.setdefault(field_name, before_val)
                current_val = self._field_value_for_track(new_trk, field_name)
                if current_val == baseline:
                    entry.pop(field_name, None)
            if not entry:
                self._session_edits.pop(new_trk.abs_path, None)

    def clear_session_edits(self):
        if self._session_edits:
            self._session_edits.clear()
            if self._tracks:
                self.dataChanged.emit(
                    self.index(0, 0),
                    self.index(len(self._tracks) - 1, len(self.COLUMNS) - 1),
                )

    def is_session_edited(self, abs_path: str) -> bool:
        return bool(self._session_edits.get(abs_path))

    def session_edit_original(self, abs_path: str, field_name: str) -> Optional[str]:
        entry = self._session_edits.get(abs_path)
        if entry is None or field_name not in entry:
            return None
        return entry[field_name]

    def set_tracks(self, tracks: list[Track]):
        self.beginResetModel()
        self._tracks = tracks
        self._trashed_paths.clear()
        self.endResetModel()

    def append_tracks(self, new_tracks: list[Track]) -> tuple[int, int]:
        """Appends tracks not already in the table (deduplicated by abs_path)."""
        if not new_tracks:
            return 0, 0
        existing = {t.abs_path for t in self._tracks}
        to_add: list[Track] = []
        skipped = 0
        for trk in new_tracks:
            if trk.abs_path in existing:
                skipped += 1
                continue
            existing.add(trk.abs_path)
            to_add.append(trk)
        if to_add:
            start_row = len(self._tracks)
            self.beginInsertRows(QModelIndex(), start_row, start_row + len(to_add) - 1)
            self._tracks.extend(to_add)
            self.endInsertRows()
        return len(to_add), skipped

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

    def unmark_trashed_paths(self, abs_paths: set[str]):
        if not abs_paths:
            return
        self._trashed_paths.difference_update(abs_paths)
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
        self._trashed_paths.difference_update(abs_paths)
        self.endResetModel()

    def apply_moved_paths(
        self,
        moved_pairs: list[tuple[str, Path]],
        library_root: Optional[Path],
        keep_outside_root: bool = False,
        fallback_root: Optional[Path] = None,
    ):
        if not moved_pairs:
            return
        move_map = {old: new_dst for old, new_dst in moved_pairs}
        lib_resolved = library_root.resolve() if library_root and library_root.exists() else None
        fb_resolved = fallback_root.resolve() if fallback_root and fallback_root.exists() else None
        updated: list[Track] = []
        self.beginResetModel()
        for t in self._tracks:
            new_dst = move_map.get(t.abs_path)
            if new_dst is None:
                updated.append(t)
                continue
            resolved_dst = new_dst.resolve() if new_dst.exists() else new_dst
            new_abs = str(resolved_dst)
            if t.abs_path in self._session_edits and new_abs != t.abs_path:
                self._session_edits[new_abs] = self._session_edits.pop(t.abs_path)
            if lib_resolved is not None and is_inside_folder(resolved_dst, lib_resolved):
                rel = resolved_dst.relative_to(lib_resolved).as_posix()
                updated.append(
                    dataclasses.replace(t, abs_path=new_abs, rel_path=rel)
                )
            elif keep_outside_root:
                if fb_resolved is not None and is_inside_folder(resolved_dst, fb_resolved):
                    rel = resolved_dst.relative_to(fb_resolved).as_posix()
                else:
                    rel = resolved_dst.name
                updated.append(
                    dataclasses.replace(t, abs_path=new_abs, rel_path=rel)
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
        track = self._tracks[index.row()]
        if track.abs_path not in self._trashed_paths:
            base |= Qt.ItemFlag.ItemIsDragEnabled
            if index.column() in self.COLUMN_TO_TAG_FIELD:
                base |= Qt.ItemFlag.ItemIsEditable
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
                if track.track_num is None:
                    return ""
                return f"{track.track_num}/{track.track_total}" if track.track_total else str(track.track_num)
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
                if track.disc_num is None:
                    return ""
                return f"{track.disc_num}/{track.disc_total}" if track.disc_total else str(track.disc_num)
            return None

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                if track.track_num is None:
                    return ""
                if track.disc_num and track.disc_num > 1:
                    base = f"{track.disc_num}-{track.track_num:02d}"
                else:
                    base = str(track.track_num)
                return f"{base}/{track.track_total}" if track.track_total else base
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
                if track.disc_num is None:
                    return ""
                return f"{track.disc_num}/{track.disc_total}" if track.disc_total else str(track.disc_num)
            if col == 16:
                return "✓" if track.has_cover else "—"
            if col == 17:
                return track.abs_path
            if col == 18:
                return track.rg_track_gain
            if col == 19:
                return track.rg_track_peak
            if col == 20:
                return track.rg_album_gain
            if col == 21:
                return track.rg_album_peak
            if col == 22:
                return format_bit_depth(track)

        is_del = track.abs_path in self._trashed_paths
        session_field = self.COLUMN_TO_TAG_FIELD.get(col) or self.RG_COLUMN_TO_FIELD.get(col)
        edited_orig = (
            self.session_edit_original(track.abs_path, session_field)
            if (session_field and not is_del)
            else None
        )

        if role == Qt.ItemDataRole.BackgroundRole:
            if is_del:
                base_lightness = QApplication.palette().color(QPalette.ColorRole.Base).lightness()
                bg_color = QColor(96, 30, 36) if base_lightness < 128 else QColor(255, 210, 214)
                return QBrush(bg_color)
            if edited_orig is not None:
                base_lightness = QApplication.palette().color(QPalette.ColorRole.Base).lightness()
                bg_color = (
                    QColor(217, 119, 6, 55) if base_lightness < 128 else QColor(254, 240, 138, 140)
                )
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
            if col == 8 or col == 22:
                spec = format_sample_spec(track)
                tier = "Hi-Res" if track.is_hires else ("Lossless" if track.is_lossless else "Lossy")
                body = " · ".join(p for p in (tier, spec, f"{track.bitrate} kbps" if track.bitrate > 0 else "") if p)
                return prefix + body
            if col in (0, 1, 2, 3, 4, 5, 6, 11, 13, 14, 15, 17):
                val = str(self.data(index, Qt.ItemDataRole.DisplayRole) or "")
                if edited_orig is not None:
                    was_disp = f'"{edited_orig}"' if edited_orig else "(empty)"
                    now_disp = f'"{val}"' if val else "(empty)"
                    return f"Edited this session\nWas: {was_disp}\nNow: {now_disp}"
                text = (prefix + val + edit_hint).strip()
                return text if text else None
            if col in (18, 19, 20, 21):
                val = str(self.data(index, Qt.ItemDataRole.DisplayRole) or "")
                rg_parts = []
                if track.rg_track_gain:
                    rg_parts.append(f"Track Gain: {track.rg_track_gain}")
                if track.rg_track_peak:
                    rg_parts.append(f"Track Peak: {track.rg_track_peak}")
                if track.rg_album_gain:
                    rg_parts.append(f"Album Gain: {track.rg_album_gain}")
                if track.rg_album_peak:
                    rg_parts.append(f"Album Peak: {track.rg_album_peak}")
                body = " · ".join(rg_parts)
                if edited_orig is not None:
                    was_disp = f'"{edited_orig}"' if edited_orig else "(empty)"
                    now_disp = f'"{val}"' if val else "(empty)"
                    diff_txt = f"Edited this session\nWas: {was_disp}\nNow: {now_disp}"
                    return f"{diff_txt}\n{body}" if body else diff_txt
                text = (prefix + body).strip()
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
        self._search_groups: list[list[SearchTerm]] = []
        self._search_cache: dict[tuple, tuple[str, str]] = {}
        self._norm_artist = ""
        self._norm_album = ""
        self._norm_title = ""
        self._norm_composer = ""
        self._norm_comment = ""

    def set_criteria(self, criteria: FilterCriteria):
        self.criteria = criteria
        self._search_groups = parse_smart_search(criteria.general)
        self._norm_artist = normalize_search_str(criteria.artist)
        self._norm_album = normalize_search_str(criteria.album)
        self._norm_title = normalize_search_str(criteria.title)
        self._norm_composer = normalize_search_str(criteria.composer)
        self._norm_comment = normalize_search_str(criteria.comment)
        self.invalidateFilter()

    def _get_track_haystack(self, track: Track) -> tuple[str, str]:
        cache_key = (
            id(track),
            track.title,
            track.artist,
            track.album_artist,
            track.album,
            track.genre,
            track.language,
            track.raw_date,
            track.composer,
            track.comment,
            track.rel_path,
        )
        cached = self._search_cache.get(cache_key)
        if cached is not None:
            return cached
        if len(self._search_cache) > 60000:
            self._search_cache.clear()
        pair = build_track_search_haystack(track)
        self._search_cache[cache_key] = pair
        return pair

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
        if spec and spec != "ALL":
            is_dsd = track.fmt in {"DSF", "DFF"}
            if spec == "Lossless Only" and not track.is_lossless:
                return False
            elif spec == "Hi-Res / DSD Only" and not track.is_hires:
                return False
            elif spec == "Lossy Only" and track.is_lossless:
                return False
            elif spec == "DSD (.dsf / .dff)" and not is_dsd:
                return False
            elif spec == "32-bit" and (track.bit_depth != 32 or is_dsd):
                return False
            elif spec == "24-bit+" and (track.bit_depth < 24 or is_dsd):
                return False
            elif spec == "24-bit" and (track.bit_depth != 24 or is_dsd):
                return False
            elif spec == "16-bit" and (track.bit_depth != 16 or is_dsd):
                return False
            elif spec == "352.8+ kHz (DXD)" and (track.sample_rate < 352800 or is_dsd):
                return False
            elif spec == "192+ kHz" and (track.sample_rate < 192000 or is_dsd):
                return False
            elif spec == "192 kHz" and (track.sample_rate != 192000 or is_dsd):
                return False
            elif spec == "176.4 kHz" and (track.sample_rate != 176400 or is_dsd):
                return False
            elif spec == "96 kHz" and (track.sample_rate != 96000 or is_dsd):
                return False
            elif spec == "88.2+ kHz (Hi-Res)" and (track.sample_rate < 88200 or is_dsd):
                return False
            elif spec == "88.2 kHz" and (track.sample_rate != 88200 or is_dsd):
                return False
            elif spec == "48 kHz" and (track.sample_rate != 48000 or is_dsd):
                return False
            elif spec == "44.1 kHz" and (track.sample_rate != 44100 or is_dsd):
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
            if c.audit == "Edited This Session" and not model.is_session_edited(track.abs_path):
                return False
            elif c.audit == "Missing Year" and track.year is not None:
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
            elif c.audit == "Missing ReplayGain" and (
                bool(track.rg_track_gain)
                or bool(track.rg_track_peak)
                or bool(track.rg_album_gain)
                or bool(track.rg_album_peak)
            ):
                return False
            elif c.audit == "Has ReplayGain" and not (
                bool(track.rg_track_gain)
                or bool(track.rg_track_peak)
                or bool(track.rg_album_gain)
                or bool(track.rg_album_peak)
            ):
                return False
            elif c.audit == "Missing Any Core Tag" and (
                track.year is not None
                and bool(track.language.strip())
                and bool(track.genre.strip())
                and bool(track.album.strip())
                and bool(track.artist.strip())
            ):
                return False

        # 9. Field-specific substring filters (accent-tolerant)
        if self._norm_artist:
            if (
                self._norm_artist not in normalize_search_str(track.artist)
                and self._norm_artist not in normalize_search_str(track.album_artist)
            ):
                return False
        if self._norm_album and self._norm_album not in normalize_search_str(track.album):
            return False
        if self._norm_title and self._norm_title not in normalize_search_str(track.title):
            return False
        if self._norm_composer and self._norm_composer not in normalize_search_str(track.composer):
            return False
        if self._norm_comment and self._norm_comment not in normalize_search_str(track.comment):
            return False
        if c.path_sub:
            norm_p = c.path_sub.replace("\\", "/").lower()
            if (
                norm_p not in track.abs_path.replace("\\", "/").lower()
                and norm_p not in track.rel_path.lower()
            ):
                return False

        # 10. Smart Everything Search (accents/punct, OR/|, field:value, year ranges, phrases, -negation)
        if self._search_groups:
            norm_all, folded_all = self._get_track_haystack(track)
            for or_group in self._search_groups:
                if not any(
                    _track_matches_term(track, term, norm_all, folded_all)
                    for term in or_group
                ):
                    return False

        return True

    @staticmethod
    def _parse_rg_number(text: str) -> tuple[int, float]:
        if not text:
            return (1, 0.0)
        m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)", text)
        if not m:
            return (1, 0.0)
        try:
            return (0, float(m.group(1)))
        except ValueError:
            return (1, 0.0)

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
        if col == 17:
            return (track.abs_path.lower(),)
        if col == 18:
            return (*TrackFilterProxyModel._parse_rg_number(track.rg_track_gain), art, alb, disc, trk, rel)
        if col == 19:
            return (*TrackFilterProxyModel._parse_rg_number(track.rg_track_peak), art, alb, disc, trk, rel)
        if col == 20:
            return (*TrackFilterProxyModel._parse_rg_number(track.rg_album_gain), art, alb, disc, trk, rel)
        if col == 21:
            return (*TrackFilterProxyModel._parse_rg_number(track.rg_album_peak), art, alb, disc, trk, rel)
        if col == 22:
            bd = 1 if track.fmt in {"DSF", "DFF"} else track.bit_depth
            return (bd, track.sample_rate, track.bitrate, art, alb, rel)
        return (track.abs_path.lower(),)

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


class TagToFileDialog(QDialog):
    """Puddletag-style Tag -> File organizer dialog with live before/after preview."""

    def __init__(
        self,
        tracks: list[Track],
        settings: QSettings,
        library_root: str = "",
        warning_banner: str = "",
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
        if saved_base:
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
        layout.addWidget(self.preview_table, 1)

        # --- Summary + Progress ---
        self.summary_label = QLabel("")
        layout.addWidget(self.summary_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        self.status_label = QLabel("")
        self.status_label.setVisible(False)
        layout.addWidget(self.status_label)

        # --- Action Buttons ---
        btn_row = QHBoxLayout()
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
        if saved_pattern and saved_pattern not in presets:
            presets.insert(0, saved_pattern)

        self.pattern_combo.blockSignals(True)
        self.pattern_combo.clear()
        for p in presets:
            self.pattern_combo.addItem(p)
        if saved_pattern:
            self.pattern_combo.setCurrentText(saved_pattern)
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

            src_item = QTableWidgetItem(str(item.src))
            src_item.setToolTip(str(item.src))
            self.preview_table.setItem(row, 2, src_item)

            dst_text = str(item.dst) if item.dst is not None else "—"
            dst_item = QTableWidgetItem(dst_text)
            dst_item.setToolTip(dst_text)
            self.preview_table.setItem(row, 3, dst_item)

            note_item = QTableWidgetItem(item.detail)
            note_item.setToolTip(item.detail)
            self.preview_table.setItem(row, 4, note_item)

        self._updating_table = False
        self._update_summary()

    def _on_preview_item_changed(self, item: QTableWidgetItem):
        if self._updating_table or item.column() != 0 or self.current_plan is None:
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

    def _start_organize(self):
        if self.current_plan is None or self.current_plan.actionable_count == 0:
            return
        self._persist_settings()

        active_tracks = [
            it.track
            for it in self.current_plan.items
            if it.enabled and it.status in {"move", "rename", "copy"}
        ]
        if self.before_start_cb is not None and active_tracks:
            self.before_start_cb(active_tracks)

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
        base_dir = self.dest_edit.text().strip()
        protected: list[Path] = []
        if self.library_root:
            protected.append(Path(self.library_root))
        if base_dir:
            protected.append(Path(base_dir))

        self.apply_btn.setEnabled(False)
        self.dest_edit.setEnabled(False)
        self.dest_browse_btn.setEnabled(False)
        self.pattern_combo.setEnabled(False)
        self.mode_combo.setEnabled(False)
        self.companions_chk.setEnabled(False)
        self.prune_chk.setEnabled(False)
        self.collision_combo.setEnabled(False)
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

        if result.errors:
            QMessageBox.warning(
                self,
                "Tag → File Completed with Warnings",
                msg + "\n\n" + "\n".join(result.errors[:10]),
            )
        elif not result.cancelled:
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
        self._save_preview_layout()
        super().accept()

    def reject(self):
        self._save_preview_layout()
        self._stop_worker_safely()
        super().reject()

    def closeEvent(self, event: QCloseEvent):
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

        # Preset selector row
        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Saved Presets:"))
        self.preset_combo = QComboBox()
        self.preset_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.save_preset_btn = QPushButton("Save Preset")
        self.save_preset_btn.clicked.connect(self._save_preset)
        self.remove_preset_btn = QPushButton("Remove")
        self.remove_preset_btn.clicked.connect(self._remove_preset)
        preset_row.addWidget(self.preset_combo, 1)
        preset_row.addWidget(self.save_preset_btn)
        preset_row.addWidget(self.remove_preset_btn)
        layout.addLayout(preset_row)

        # Template edit row
        tpl_row = QHBoxLayout()
        tpl_row.addWidget(QLabel("Search Template:"))
        self.template_edit = QLineEdit()
        self.template_edit.setClearButtonEnabled(True)
        self.template_edit.setPlaceholderText(DEFAULT_GOOGLE_SEARCH_TEMPLATE)
        tpl_row.addWidget(self.template_edit, 1)
        layout.addLayout(tpl_row)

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
        if 0 <= r < len(self._rows) and self._rows[r]["editable"]:
            self._rows[r]["value"] = item.text()
            self._rebuild_table()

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
        n_add = sum(1 for r in self._rows if r["editable"] and r["is_new"] and not r["deleted"])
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
        self.status_lbl = QLabel(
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
        has_any_rg = any(track_has_replaygain(t) for t in self.tracks)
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
        self.apply_btn.setEnabled(ok_count > 0)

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

    def closeEvent(self, event: QCloseEvent):
        self._save_options()
        if self.scan_worker and self.scan_worker.isRunning():
            self.scan_worker.cancel()
            self.scan_worker.wait(3000)
        self._cleanup_worker()
        if self.remove_worker and self.remove_worker.isRunning():
            self.remove_worker.cancel()
            self.remove_worker.wait(3000)
        self._cleanup_remove_worker()
        super().closeEvent(event)


class FindDuplicatesDialog(QDialog):
    """Dedicated duplicate-song finder with quality ranking, preview, and safe cleanup."""

    MODE_OPTIONS = [
        ("Same Artist + Title (±3s)", "artist_title"),
        ("Same Artist + Album + Title", "artist_album_title"),
        ("Same Title (±3s)", "title_duration"),
        ("Exact Identical Files (SHA-256)", "exact_sha256"),
    ]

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
        for label, key in self.MODE_OPTIONS:
            self.mode_combo.addItem(label, key)
        saved_mode = self.settings.value("dup_match_mode", "artist_title", type=str)
        for i in range(self.mode_combo.count()):
            if self.mode_combo.itemData(i) == saved_mode:
                self.mode_combo.setCurrentIndex(i)
                break
        self.mode_combo.currentIndexChanged.connect(lambda _i: self._save_options())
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

        # --- Status + Inline Progress ---
        prog_row = QHBoxLayout()
        prog_row.setSpacing(8)
        self.status_lbl = QLabel("Choose a match mode and click Scan to find duplicates.")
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
            QShortcut(QKeySequence("Ctrl+Z"), self).activated.connect(self._undo_cb)
        if self._redo_cb is not None:
            QShortcut(QKeySequence("Ctrl+Y"), self).activated.connect(self._redo_cb)
            QShortcut(QKeySequence("Ctrl+Shift+Z"), self).activated.connect(self._redo_cb)

        # Matching media transport shortcuts inside Duplicate Finder
        QShortcut(QKeySequence(Qt.Key.Key_Space), self).activated.connect(
            self._toggle_or_preview_current_item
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

        self._preview_sync_timer = QTimer(self)
        self._preview_sync_timer.setInterval(150)
        self._preview_sync_timer.timeout.connect(self._sync_preview_bar)
        self.finished.connect(self._on_dialog_finished)
        if self._player_bar is not None:
            self._preview_sync_timer.start()
            self._sync_preview_bar()

    def _save_options(self):
        self.settings.setValue("dup_match_mode", self.mode_combo.currentData())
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
            mode=str(self.mode_combo.currentData() or "artist_title"),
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
            parent_item.setText(
                0, f"{grp.label}  ({len(grp.tracks)} copies · {format_size(grp.recoverable_bytes)} extra)"
            )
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
                if trk is not None:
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
        busy = bool(
            (self.scan_worker and self.scan_worker.isRunning())
            or (self.trash_worker and self.trash_worker.isRunning())
        )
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

    def _seek_preview(self, delta_ms: int):
        if self._player_bar is not None:
            if self._player_bar.seek_relative(delta_ms):
                self._sync_preview_bar()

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

    def _stop_preview(self):
        self._played_in_dialog = False
        if self._stop_player_cb is not None:
            self._stop_player_cb()
        self._sync_preview_bar()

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
        if trk is None:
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

    def closeEvent(self, event: QCloseEvent):
        self._on_dialog_finished()
        self._save_options()
        if self.scan_worker and self.scan_worker.isRunning():
            self.scan_worker.cancel()
            self.scan_worker.wait(3000)
        self._cleanup_scan_worker()
        if self.trash_worker and self.trash_worker.isRunning():
            self.trash_worker.cancel()
            self.trash_worker.wait(3000)
        self._cleanup_trash_worker()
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
            ".DS_Store, Thumbs.db, desktop.ini, ._* (macOS), .directory, *.tmp, *.part, *.crdownload\n"
            "(Never touches album art like cover.jpg or lyrics like .lrc)"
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
        self.status_lbl = QLabel(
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
            QShortcut(QKeySequence("Ctrl+Z"), self).activated.connect(self._undo_cb)
        if self._redo_cb is not None:
            QShortcut(QKeySequence("Ctrl+Y"), self).activated.connect(self._redo_cb)
            QShortcut(QKeySequence("Ctrl+Shift+Z"), self).activated.connect(self._redo_cb)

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
            self.scan_btn.setEnabled(False)
            self.status_lbl.setText("Cancelling scan...")
            self.scan_worker.cancel()
            return
        self.start_scan()

    def start_scan(self):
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
        self.tree.clear()
        self._item_to_cand.clear()
        self.candidates = []
        self.scan_btn.setText("Cancel")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(True)
        self.status_lbl.setText("Scanning folders...")
        self._update_button_states()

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

        root_p = Path(self.root_edit.text().strip()).expanduser()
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

    def closeEvent(self, event: QCloseEvent):
        self._save_options()
        if self.scan_worker and self.scan_worker.isRunning():
            self.scan_worker.cancel()
            self.scan_worker.wait(3000)
        self._cleanup_scan_worker()
        if self.exec_worker and self.exec_worker.isRunning():
            self.exec_worker.cancel()
            self.exec_worker.wait(3000)
        self._cleanup_exec_worker()
        super().closeEvent(event)


class ShortcutCheatsheetDialog(QDialog):
    """Searchable keyboard shortcuts & mouse-gesture cheatsheet for Riffle."""

    SHORTCUTS: list[tuple[str, str, str]] = [
        ("Tagging & Editing", "F2 / Double-Click", "Edit selected tag cell inline"),
        ("Tagging & Editing", "Alt+Enter", "Properties & All Tags (opens on Properties tab)"),
        ("Tagging & Editing", "Ctrl+E", "Properties & All Tags (opens on All Tags editor tab)"),
        ("Tagging & Editing", "Ctrl+Shift+R", "ReplayGain Scanner (scan, review & update Gain/Peak tags)"),
        ("Tagging & Editing", "Ctrl+V", "Paste text into focused tag cell, or paste Cover Artwork"),
        ("Tagging & Editing", "Ctrl+C", "Copy selected cell value"),
        ("Tagging & Editing", "Ctrl+Shift+C", "Copy Artist - Album"),
        ("Tagging & Editing", "Ctrl+Z", "Undo last action (tags, artwork, ReplayGain, Tag → File, Crate)"),
        ("Tagging & Editing", "Ctrl+Y / Ctrl+Shift+Z", "Redo last undone action"),
        ("Organizing & Files", "Ctrl+R", "Tag → File (Preview & Pattern editor)"),
        ("Organizing & Files", "Ctrl+Shift+T", "Quick Tag → File (runs saved pattern; pauses on warnings)"),
        ("Organizing & Files", "Ctrl+Shift+F", "Find Duplicate Songs (tag+duration & exact SHA-256)"),
        ("Organizing & Files", "Ctrl+Shift+K", "Clean Junk & Empty Folders (safety-first, OS Trash + Undo)"),
        ("Organizing & Files", "Delete", "Remove selected song(s) from main list (keeps files on disk)"),
        ("Organizing & Files", "Ctrl+Delete", "Move selected song(s) to System Trash"),
        ("Selection & Crate", "Drag unselected row", "Sweep-select multiple songs in the main list"),
        ("Selection & Crate", "Drag selected row", "Drag all selected song(s) into The Crate"),
        ("Selection & Crate", "Ctrl+D", "Add selected song(s) to The Crate"),
        ("Selection & Crate", "Ctrl+Shift+A", "Deselect all songs"),
        ("Selection & Crate", "Alt + Click Select All", "Deselect all songs (label changes while Alt is held)"),
        ("Playback & Search", "Space", "Play / Pause selected song in the inline player"),
        ("Playback & Search", "Alt+Left / Alt+Right", "Play Previous / Next song in the inline player"),
        ("Playback & Search", "Ctrl+Left / Ctrl+Right", "Seek backward / forward 2 seconds"),
        ("Playback & Search", "Ctrl+Shift+Left / Ctrl+Shift+Right", "Seek backward / forward 5 seconds"),
        ("Playback & Search", "Ctrl+F", "Focus main Search box (Esc clears / returns to list)"),
        ("Playback & Search", "Ctrl+G", "Search Google using your active custom template"),
        ("Playback & Search", "Ctrl+Shift+G", "Customize Google Search template & saved presets"),
        ("All Tags Window", "Alt+Left / Alt+Right", "Step to Previous / Next song"),
        ("All Tags Window", "F2 / Double-Click", "Edit selected tag value"),
        ("General", "F1", "Open this Keyboard Shortcuts cheatsheet"),
    ]

    SHORTCUT_KEYWORDS: dict[tuple[str, str], str] = {
        ("Tagging & Editing", "F2 / Double-Click"): "rename metadata inline cell mouse",
        ("Tagging & Editing", "Alt+Enter"): "song info properties details technical specs bitrate sample rate md5 cover",
        ("Tagging & Editing", "Ctrl+E"): "metadata raw inspect extended custom tags properties",
        ("Tagging & Editing", "Ctrl+Shift+R"): "rg loudness volume normalize lufs ebu r128 peak",
        ("Tagging & Editing", "Ctrl+V"): "clipboard image picture album art cover",
        ("Tagging & Editing", "Ctrl+C"): "clipboard duplicate text",
        ("Tagging & Editing", "Ctrl+Shift+C"): "clipboard search artist album",
        ("Tagging & Editing", "Ctrl+Z"): "revert rollback back history",
        ("Tagging & Editing", "Ctrl+Y / Ctrl+Shift+Z"): "reapply forward history",
        ("Organizing & Files", "Ctrl+R"): "rename move organize folder pattern formula puddletag",
        ("Organizing & Files", "Ctrl+Shift+T"): "rename move organize folder pattern fast auto",
        ("Organizing & Files", "Ctrl+Shift+F"): "dedup dupes copies identical sha256 hash",
        ("Organizing & Files", "Ctrl+Shift+K"): "broom sweep junk empty orphan folder cleanup",
        ("Organizing & Files", "Delete"): "remove clear hide list",
        ("Organizing & Files", "Ctrl+Delete"): "bin recycle erase trash file",
        ("Selection & Crate", "Drag unselected row"): "mouse select highlight multiple",
        ("Selection & Crate", "Drag selected row"): "mouse stage playlist drop",
        ("Selection & Crate", "Ctrl+D"): "stage playlist collect",
        ("Selection & Crate", "Ctrl+Shift+A"): "unselect clear selection none",
        ("Selection & Crate", "Alt + Click Select All"): "unselect clear selection none mouse",
        ("Playback & Search", "Space"): "audio music preview toggle pause start",
        ("Playback & Search", "Alt+Left / Alt+Right"): "audio music skip prev next track transport",
        ("Playback & Search", "Ctrl+Left / Ctrl+Right"): "audio scrub jump rewind fast forward transport 2s",
        ("Playback & Search", "Ctrl+Shift+Left / Ctrl+Shift+Right"): "audio scrub jump rewind fast forward transport 5s",
        ("Playback & Search", "Ctrl+F"): "find filter search box query focus",
        ("Playback & Search", "Ctrl+G"): "web lookup browser internet",
        ("Playback & Search", "Ctrl+Shift+G"): "web lookup browser template preset",
        ("All Tags Window", "Alt+Left / Alt+Right"): "prev next navigate track",
        ("All Tags Window", "F2 / Double-Click"): "rename metadata inline mouse",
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

    def run(self):
        updated: list[tuple[str, Track]] = []
        errors: list[str] = []
        if self.raw_ops:
            abs_p, set_tags, del_keys = self.raw_ops
            trk = self.tracks_by_path.get(abs_p)
            if trk is not None:
                try:
                    new_trk = atomic_apply_raw_tag_changes(
                        trk, set_tags, del_keys, self.library_root
                    )
                    updated.append((abs_p, new_trk))
                except Exception as exc:
                    errors.append(f"{Path(abs_p).name}: {exc}")
        elif self.tag_map:
            for abs_p, changes in self.tag_map.items():
                trk = self.tracks_by_path.get(abs_p)
                if trk is None:
                    continue
                try:
                    new_trk = atomic_update_track_tags(trk, changes, self.library_root)
                    updated.append((abs_p, new_trk))
                except Exception as exc:
                    errors.append(f"{Path(abs_p).name}: {exc}")
        elif self.art_map:
            for abs_p, payload in self.art_map.items():
                trk = self.tracks_by_path.get(abs_p)
                if trk is None:
                    continue
                try:
                    new_trk = atomic_set_track_artwork(trk, payload, self.library_root)
                    updated.append((abs_p, new_trk))
                except Exception as exc:
                    errors.append(f"{Path(abs_p).name}: {exc}")
        self.finished_apply.emit(updated, errors)


class CrateTreeWidget(QTreeWidget):
    """Flat multi-column list supporting internal reorder and drag-drop from the main table."""

    reordered = pyqtSignal()
    tracks_dropped = pyqtSignal(list, int)  # (abs_paths, insert_row; -1 = append)

    def minimumSizeHint(self) -> QSize:
        return QSize(80, 44)

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasFormat(RIFFLE_TRACKS_MIME):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat(RIFFLE_TRACKS_MIME):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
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

        crate_menu.addAction(self.load_file_act)
        crate_menu.addAction(self.load_spotify_act)
        crate_menu.addSeparator()
        crate_menu.addAction(self.save_pl_act)
        crate_menu.addAction(self.upd_pl_act)
        crate_menu.addSeparator()
        crate_menu.addAction(self.copy_crate_act)
        crate_menu.addAction(self.move_crate_act)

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

    def add_tracks(
        self,
        new_tracks: list[Track],
        undo_label: str = "",
        insert_at: int = -1,
    ) -> tuple[int, int]:
        """Adds tracks to The Crate (duplicates are allowed; optional insert_at row)."""
        if not new_tracks:
            return 0, 0
        before = self.tracks()
        base_num = self.tree.topLevelItemCount()
        added = 0
        use_insert = 0 <= insert_at < base_num
        pos = insert_at
        for track in new_tracks:
            added += 1
            item = self._make_item(base_num + added, track)
            if use_insert:
                self.tree.insertTopLevelItem(pos, item)
                pos += 1
            else:
                self.tree.addTopLevelItem(item)
        if use_insert:
            self._renumber_rows()
        if added:
            lbl = undo_label or f"Add {added} song(s) to Crate"
            self._emit_mutation(lbl, before)
            self.changed.emit()
        return added, 0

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
            item.setText(7, str(resolved_dst))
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
    """Small always-visible square cover thumbnail; click toggles the Cover Artwork panel."""

    SIZE = 96

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._pad = 2
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("")
        self.setMinimumSize(self.SIZE, self.SIZE)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.set_cover_pixmap(None, "No Artwork")

    def minimumSizeHint(self) -> QSize:
        return QSize(self.SIZE, self.SIZE)

    def sizeHint(self) -> QSize:
        return QSize(self.SIZE, self.SIZE)

    def set_cover_pixmap(
        self,
        pixmap: Optional[QPixmap],
        placeholder: str = "No Artwork",
        warning_text: str = "",
    ):
        super().set_cover_pixmap(pixmap, placeholder, warning_text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to show or hide the Cover Artwork viewer & editor")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        box = self.rect().adjusted(1, 1, -1, -1)
        border_col = QColor(self.palette().color(QPalette.ColorRole.Mid))
        border_col.setAlpha(150)

        if self._orig_pixmap is not None:
            inner = box.adjusted(self._pad, self._pad, -self._pad, -self._pad)
            if inner.width() > 4 and inner.height() > 4:
                key = (id(self._orig_pixmap), inner.width(), inner.height())
                if self._cached_key != key or self._cached_scaled is None:
                    self._cached_scaled = self._orig_pixmap.scaled(
                        inner.width(),
                        inner.height(),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    self._cached_key = key
                sc = self._cached_scaled
                x = inner.x() + (inner.width() - sc.width()) // 2
                y = inner.y() + (inner.height() - sc.height()) // 2
                painter.save()
                clip = QPainterPath()
                clip.addRoundedRect(QRectF(x, y, sc.width(), sc.height()), 4.0, 4.0)
                painter.setClipPath(clip)
                painter.drawPixmap(x, y, sc)
                painter.restore()
            painter.setPen(QPen(border_col, 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(box, 6, 6)
            painter.end()
            return

        # Empty square placeholder: soft rounded background + disc & music note icon + label
        bg_col = QColor(self.palette().color(QPalette.ColorRole.Text))
        bg_col.setAlpha(18)
        painter.setPen(QPen(border_col, 1))
        painter.setBrush(bg_col)
        painter.drawRoundedRect(box, 6, 6)

        muted = QColor(self.palette().color(QPalette.ColorRole.Text))
        muted.setAlpha(155)
        cx = float(box.center().x()) - 1.0
        cy = float(box.top()) + 34.0
        r_outer = 18.0

        # Outer disc ring with bottom-right gap for the music note
        outer_pen = QPen(muted, 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(outer_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        outer_rect = QRectF(cx - r_outer, cy - r_outer, r_outer * 2.0, r_outer * 2.0)
        painter.drawArc(outer_rect, int(8 * 16), int(266 * 16))

        # Center hole ring
        r_hole = 5.4
        painter.setPen(QPen(muted, 2.5))
        painter.drawEllipse(
            QRectF(cx - r_hole, cy - r_hole, r_hole * 2.0, r_hole * 2.0)
        )

        # Two upper-left reflection/groove arcs
        groove_pen = QPen(muted, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(groove_pen)
        r_g1 = 13.0
        painter.drawArc(
            QRectF(cx - r_g1, cy - r_g1, r_g1 * 2.0, r_g1 * 2.0),
            int(112 * 16),
            int(52 * 16),
        )
        r_g2 = 9.5
        painter.drawArc(
            QRectF(cx - r_g2, cy - r_g2, r_g2 * 2.0, r_g2 * 2.0),
            int(116 * 16),
            int(46 * 16),
        )

        # Eighth note nestled in the bottom-right gap (united path avoids alpha overlap)
        nx = cx + 10.5
        ny = cy + 14.5
        raw_head = QPainterPath()
        raw_head.addEllipse(QRectF(-5.2, -3.7, 10.4, 7.4))
        head_path = QTransform().translate(nx, ny).rotate(-20.0).map(raw_head)

        sx_l = nx + 2.5
        sx_r = nx + 5.1
        sy_bot = ny - 0.5
        sy_top = cy + 0.5
        stem_path = QPainterPath()
        stem_path.moveTo(sx_l, sy_bot)
        stem_path.lineTo(sx_l, sy_top)
        stem_path.cubicTo(
            sx_l + 0.5, sy_top - 0.8,
            sx_r + 1.5, sy_top + 0.5,
            sx_r + 4.2, sy_top + 2.6,
        )
        stem_path.cubicTo(
            sx_r + 7.2, sy_top + 5.0,
            sx_r + 7.6, sy_top + 9.0,
            sx_r + 4.6, sy_top + 11.8,
        )
        stem_path.cubicTo(
            sx_r + 5.6, sy_top + 8.6,
            sx_r + 4.2, sy_top + 6.2,
            sx_r, sy_top + 4.6,
        )
        stem_path.lineTo(sx_r, sy_bot)
        stem_path.closeSubpath()

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(muted)
        painter.drawPath(stem_path.united(head_path))

        lbl = self._placeholder.strip() or "No Artwork"
        font = painter.font()
        font.setPointSizeF(max(7.5, font.pointSizeF() - 1.0))
        painter.setFont(font)
        painter.setPen(muted)
        text_rect = QRect(box.left() + 4, box.bottom() - 26, box.width() - 8, 22)
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
            lbl,
        )
        painter.end()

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
    paste_art_clicked = pyqtSignal()
    set_art_from_file = pyqtSignal(object)  # Path
    remove_art_clicked = pyqtSignal()
    export_art_clicked = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumWidth(290)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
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
        self.cover_box.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.cover_box.set_cover_pixmap(None, "Select a song to view artwork")
        self.cover_box.clicked.connect(self._open_zoom)
        layout.addWidget(self.cover_box, 1)

        self.spec_label = ElidedLabel("No artwork loaded")
        layout.addWidget(self.spec_label)

        self.warn_label = ElidedLabel("")
        self.warn_label.setVisible(False)
        layout.addWidget(self.warn_label)

        btn_grid = QGridLayout()
        btn_grid.setContentsMargins(0, 0, 0, 0)
        btn_grid.setSpacing(5)
        self.set_btn = QPushButton("Set Art...")
        self.set_btn.setIcon(ui_icon("insert-image", QStyle.StandardPixmap.SP_DialogOpenButton))
        self.set_btn.setToolTip("Embed or replace cover art on selected song(s)")
        self.set_btn.clicked.connect(self.set_art_clicked.emit)

        self.paste_btn = QPushButton("Paste")
        self.paste_btn.setIcon(ui_icon("edit-paste", QStyle.StandardPixmap.SP_FileDialogContentsView))
        self.paste_btn.setToolTip("Paste cover art from clipboard (Ctrl+V)")
        self.paste_btn.clicked.connect(self.paste_art_clicked.emit)

        self.remove_btn = QPushButton("Remove")
        self.remove_btn.setIcon(ui_icon("edit-delete", QStyle.StandardPixmap.SP_TrashIcon))
        self.remove_btn.setToolTip("Remove embedded cover art from selected song(s)")
        self.remove_btn.clicked.connect(self.remove_art_clicked.emit)

        self.export_btn = QPushButton("Export...")
        self.export_btn.setIcon(ui_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton))
        self.export_btn.setToolTip("Save embedded cover art to an image file")
        self.export_btn.clicked.connect(self.export_art_clicked.emit)

        btn_grid.addWidget(self.set_btn, 0, 0)
        btn_grid.addWidget(self.paste_btn, 0, 1)
        btn_grid.addWidget(self.remove_btn, 1, 0)
        btn_grid.addWidget(self.export_btn, 1, 1)
        layout.addLayout(btn_grid)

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
            self.paste_btn.setEnabled(False)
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
                "No Embedded Artwork\n(Drop image, Paste, or click Set Art...)",
                "⚠ Missing cover artwork\nRecommended: 1:1 square JPEG/PNG (500–3000 px, ≤2 MB)",
            )
            self.spec_label.setText("No embedded artwork")

        self.set_btn.setEnabled(len(eff_tracks) > 0)
        self.paste_btn.setEnabled(len(eff_tracks) > 0)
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


class TrackTableView(QTableView):
    """Main track table supporting external file drops, sweep multi-select, and dragging selected rows to The Crate."""

    files_dropped = pyqtSignal(list)  # list[Path]

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self._selected_paths_provider: Optional[Callable[[], list[str]]] = None
        self._press_pos: Optional[QPoint] = None
        self._press_index: QModelIndex = QModelIndex()
        self._drag_mode: str = ""  # "", "select", or "crate"
        self._pending_collapse_on_release: bool = False
        self._last_drag_pos: Optional[QPoint] = None

        self._autoscroll_timer = QTimer(self)
        self._autoscroll_timer.setInterval(35)
        self._autoscroll_timer.timeout.connect(self._on_autoscroll_tick)

    def set_selected_paths_provider(self, provider: Callable[[], list[str]]):
        self._selected_paths_provider = provider

    def _select_range_to_pos(self, pos: QPoint):
        model = self.model()
        sel_model = self.selectionModel()
        if model is None or sel_model is None or not self._press_index.isValid():
            return
        vp = self.viewport()
        clamped_x = max(0, min(pos.x(), max(0, vp.width() - 1)))
        clamped_y = max(0, min(pos.y(), max(0, vp.height() - 1)))
        cur_idx = self.indexAt(QPoint(clamped_x, clamped_y))
        if not cur_idx.isValid():
            row_count = model.rowCount()
            if row_count <= 0:
                return
            target_row = 0 if pos.y() < 0 else row_count - 1
            cur_idx = model.index(target_row, max(0, self._press_index.column()))
        r1 = min(self._press_index.row(), cur_idx.row())
        r2 = max(self._press_index.row(), cur_idx.row())
        top_left = model.index(r1, 0)
        bot_right = model.index(r2, max(0, model.columnCount() - 1))
        sel_model.select(
            QItemSelection(top_left, bot_right),
            QItemSelectionModel.SelectionFlag.ClearAndSelect
            | QItemSelectionModel.SelectionFlag.Rows,
        )
        sel_model.setCurrentIndex(cur_idx, QItemSelectionModel.SelectionFlag.NoUpdate)

    def _on_autoscroll_tick(self):
        if self._drag_mode != "select" or self._last_drag_pos is None:
            self._autoscroll_timer.stop()
            return
        vp_h = self.viewport().height()
        y = self._last_drag_pos.y()
        sb = self.verticalScrollBar()
        if y < 20:
            sb.setValue(sb.value() - 1)
            self._select_range_to_pos(self._last_drag_pos)
        elif y > vp_h - 20:
            sb.setValue(sb.value() + 1)
            self._select_range_to_pos(self._last_drag_pos)
        else:
            self._autoscroll_timer.stop()

    def mousePressEvent(self, event: QMouseEvent):
        self._autoscroll_timer.stop()
        self._drag_mode = ""
        self._press_pos = None
        self._press_index = QModelIndex()
        self._pending_collapse_on_release = False
        self._last_drag_pos = None

        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        pos = event.position().toPoint()
        idx = self.indexAt(pos)
        mods = event.modifiers()

        if not idx.isValid() or (
            mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        ):
            super().mousePressEvent(event)
            return

        sel_model = self.selectionModel()
        if sel_model is None:
            super().mousePressEvent(event)
            return

        self.setFocus()
        self._press_pos = pos
        self._press_index = idx

        if sel_model.isRowSelected(idx.row(), idx.parent()):
            # Already-selected row -> preserve multi-selection so dragging sends all selected rows to The Crate
            self._drag_mode = "crate"
            self._pending_collapse_on_release = True
            sel_model.setCurrentIndex(idx, QItemSelectionModel.SelectionFlag.NoUpdate)
        else:
            # Unselected row -> sweep-select multiple rows as mouse drags
            self._drag_mode = "select"
            self._last_drag_pos = pos
            sel_model.setCurrentIndex(
                idx,
                QItemSelectionModel.SelectionFlag.ClearAndSelect
                | QItemSelectionModel.SelectionFlag.Rows,
            )
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent):
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            super().mouseMoveEvent(event)
            return

        pos = event.position().toPoint()
        if self._drag_mode == "crate" and self._press_pos is not None:
            if (pos - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                self._pending_collapse_on_release = False
                self._drag_mode = ""
                self._press_pos = None
                self.startDrag(Qt.DropAction.CopyAction)
            event.accept()
            return

        if self._drag_mode == "select" and self._press_index.isValid():
            self._last_drag_pos = pos
            self._select_range_to_pos(pos)
            vp_h = self.viewport().height()
            if pos.y() < 20 or pos.y() > vp_h - 20:
                if not self._autoscroll_timer.isActive():
                    self._autoscroll_timer.start()
            else:
                self._autoscroll_timer.stop()
            event.accept()
            return

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        self._autoscroll_timer.stop()
        if event.button() == Qt.MouseButton.LeftButton:
            if (
                self._pending_collapse_on_release
                and self._press_index.isValid()
                and self.selectionModel() is not None
            ):
                self.selectionModel().setCurrentIndex(
                    self._press_index,
                    QItemSelectionModel.SelectionFlag.ClearAndSelect
                    | QItemSelectionModel.SelectionFlag.Rows,
                )
            self._drag_mode = ""
            self._press_pos = None
            self._pending_collapse_on_release = False
            self._last_drag_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        self._autoscroll_timer.stop()
        self._drag_mode = ""
        self._press_pos = None
        self._pending_collapse_on_release = False
        self._last_drag_pos = None
        if event.button() == Qt.MouseButton.LeftButton:
            idx = self.indexAt(event.position().toPoint())
            if idx.isValid() and (idx.flags() & Qt.ItemFlag.ItemIsEditable):
                self.setCurrentIndex(idx)
                self.edit(idx)
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def startDrag(self, supportedActions):
        if self._selected_paths_provider is None:
            return
        abs_paths = self._selected_paths_provider()
        if not abs_paths:
            return
        mime = QMimeData()
        mime.setData(RIFFLE_TRACKS_MIME, json.dumps(abs_paths).encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)

    @staticmethod
    def _extract_droppable_paths(mime_data) -> list[Path]:
        if mime_data is None or not mime_data.hasUrls():
            return []
        valid: list[Path] = []
        for url in mime_data.urls():
            if not url.isLocalFile():
                continue
            p = Path(url.toLocalFile())
            try:
                if p.is_dir():
                    valid.append(p)
                elif p.is_file() and (
                    p.suffix.lower() in SUPPORTED_EXTENSIONS
                    or p.suffix.lower() in {".m3u", ".m3u8"}
                ):
                    valid.append(p)
            except OSError:
                continue
        return valid

    def dragEnterEvent(self, event: QDragEnterEvent):
        if self._extract_droppable_paths(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event):
        if self._extract_droppable_paths(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event: QDropEvent):
        paths = self._extract_droppable_paths(event.mimeData())
        if paths:
            event.acceptProposedAction()
            self.files_dropped.emit(paths)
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
        self._organize_prog: Optional[QProgressDialog] = None
        self.meta_worker: Optional[MetadataWriteWorker] = None
        self._undo_meta_worker: Optional[UndoMetadataWorker] = None
        self._meta_prog: Optional[QProgressDialog] = None
        self.undo_manager = UndoManager(max_steps=50)
        self._pending_undo_action: Optional[UndoAction] = None
        self._pending_undo_ops: list[bool] = []  # queued True=undo, False=redo while async worker runs
        self._loaded_crate_playlist_path: Optional[Path] = None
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
        self.toggle_crate_btn.setToolTip("Show or hide The Crate staging panel")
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

        clear_btn = QPushButton("Clear All Filters")
        clear_btn.setIcon(ui_icon("window-close", QStyle.StandardPixmap.SP_DialogCloseButton))
        clear_btn.clicked.connect(self.clear_filters)
        right_row.addWidget(clear_btn)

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
                "Missing Year",
                "Missing Language",
                "Missing Genre",
                "Missing Album",
                "Missing Artist",
                "Missing Composer",
                "Missing Track #",
                "Missing Cover Art",
                "Has Cover Art",
                "Missing ReplayGain",
                "Has ReplayGain",
                "Missing Any Core Tag",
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
            lambda: [t.abs_path for t in self.selected_tracks()]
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
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.show_context_menu)
        self.table.selectionModel().selectionChanged.connect(
            lambda *_: self._mark_active_list("table")
        )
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
        self.crate_panel.crate_mutated.connect(self._on_crate_mutated)
        self.crate_panel.tree.tracks_dropped.connect(self._on_tracks_dropped_to_crate)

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
        self.tag_to_file_btn.setToolTip(
            "Quick Tag → File using your saved folder & pattern (Ctrl+Shift+T)\n"
            "Click the arrow for Preview & Pattern editor (Ctrl+R)"
        )
        self.tag_to_file_btn.clicked.connect(self.run_quick_tag_to_file)

        ttf_menu = QMenu(self.tag_to_file_btn)
        self.ttf_preview_act = QAction("Preview && Edit Pattern...\tCtrl+R", ttf_menu)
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

        self.replaygain_act = QAction("ReplayGain Scanner...\tCtrl+Shift+R", actions_menu)
        self.replaygain_act.setIcon(
            ui_icon("audio-volume-high", QStyle.StandardPixmap.SP_MediaVolume)
        )
        self.replaygain_act.triggered.connect(self.open_replaygain_dialog)

        self.find_dups_act = QAction("Find Duplicates...\tCtrl+Shift+F", actions_menu)
        self.find_dups_act.setIcon(
            ui_icon("edit-find", QStyle.StandardPixmap.SP_FileDialogContentsView)
        )
        self.find_dups_act.triggered.connect(self.open_find_duplicates_dialog)

        self.clean_folders_act = QAction("Clean Junk / Empty Folders...\tCtrl+Shift+K", actions_menu)
        self.clean_folders_act.setIcon(make_broom_icon())
        self.clean_folders_act.triggered.connect(self.open_folder_cleaner_dialog)

        actions_menu.addAction(self.all_tags_act)
        actions_menu.addAction(self.replaygain_act)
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
        actions_menu.addSeparator()
        actions_menu.addAction(self.clear_edit_marks_act)
        self.actions_menu_btn.setMenu(actions_menu)

        bottom_row.addWidget(self.select_all_btn)
        bottom_row.addWidget(self.add_crate_btn)
        bottom_row.addWidget(self.tag_to_file_btn)
        bottom_row.addWidget(self.actions_menu_btn)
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

        # Bottom status strip: stats on the left, now-playing track info on the right
        sb = self.statusBar()
        sb.setSizeGripEnabled(True)
        sb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        sb.setMinimumWidth(80)
        self.stats_label = ElidedLabel("No folder scanned yet.")
        sb.addWidget(self.stats_label, 1)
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

        deselect_shortcut = QShortcut(QKeySequence("Ctrl+Shift+A"), self)
        deselect_shortcut.activated.connect(self.deselect_all_tracks)

        ttf_preview_shortcut = QShortcut(QKeySequence("Ctrl+R"), self)
        ttf_preview_shortcut.activated.connect(lambda: self.open_tag_to_file_dialog())

        ttf_quick_shortcut = QShortcut(QKeySequence("Ctrl+Shift+T"), self)
        ttf_quick_shortcut.activated.connect(self.run_quick_tag_to_file)

        rg_shortcut = QShortcut(QKeySequence("Ctrl+Shift+R"), self)
        rg_shortcut.activated.connect(self.open_replaygain_dialog)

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
            for c in range(len(TrackTableModel.COLUMNS)):
                self.table.setColumnHidden(c, c in hidden_set)
        else:
            self.settings.setValue("rg_cols_default_hidden_v1", True)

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
        self.settings.sync()

    def closeEvent(self, event: QCloseEvent):
        self._save_ui_state()
        self.player_bar.shutdown()
        if self.scan_worker and self.scan_worker.isRunning():
            self.scan_worker.cancel()
            self.scan_worker.wait(4000)
        if self.drop_worker and self.drop_worker.isRunning():
            self.drop_worker.cancel()
            self.drop_worker.wait(4000)
        if self.trash_worker and self.trash_worker.isRunning():
            self.trash_worker.cancel()
            self.trash_worker.wait(4000)
        if self.meta_worker and self.meta_worker.isRunning():
            self.meta_worker.cancel()
            self.meta_worker.wait(4000)
        if self.organize_worker and self.organize_worker.isRunning():
            self.organize_worker.cancel()
            self.organize_worker.wait(4000)
        if self._undo_organize_worker and self._undo_organize_worker.isRunning():
            self._undo_organize_worker.wait(4000)
        if self._undo_meta_worker and self._undo_meta_worker.isRunning():
            self._undo_meta_worker.wait(4000)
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

        new_root = Path(resolved_str).resolve()
        if self._last_scanned_root is not None and self._last_scanned_root != new_root:
            self.model.clear_session_edits()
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
        self.cancel_scan_btn.setVisible(False)
        self.scan_progress.setVisible(False)
        self.scan_btn.setVisible(True)
        self.clear_scan_btn.setVisible(True)
        self.model.set_tracks(tracks)
        self._refresh_filter_combos_from_model()
        self.apply_filters()
        self._refresh_artwork_panel()
        if self._open_spotify_after_scan:
            self._open_spotify_after_scan = False
            if tracks:
                QTimer.singleShot(0, self.import_spotify_into_crate)

    def on_scan_error(self, message: str):
        self._open_spotify_after_scan = False
        self.cancel_scan_btn.setVisible(False)
        self.scan_progress.setVisible(False)
        self.scan_btn.setVisible(True)
        self.clear_scan_btn.setVisible(True)
        QMessageBox.critical(self, "Scan Error", message)

    def on_files_dropped_to_table(self, paths: list[Path]):
        if (self.scan_worker and self.scan_worker.isRunning()) or (
            self.drop_worker and self.drop_worker.isRunning()
        ):
            QMessageBox.information(
                self, "Scan in Progress", "Wait for the current scan to finish before dropping files."
            )
            return

        lib_root = Path(self.library_root) if self.library_root else None
        pl_paths = [p for p in paths if p.is_file() and p.suffix.lower() in {".m3u", ".m3u8"}]
        media_paths = [p for p in paths if p not in pl_paths]

        pl_tracks: list[Track] = []
        for pl_p in pl_paths:
            try:
                loaded, _, _ = load_playlist_tracks_standalone(
                    pl_p, library_tracks=self.model.active_tracks(), library_root=lib_root
                )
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
        added, skipped = self.model.append_tracks(tracks)
        if added > 0:
            self._record_undo(
                MainListSnapshotAction(
                    label=f"Drop {added} track(s) into main list",
                    before=before,
                    after=list(self.model.all_tracks()),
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
        self.cancel_scan_btn.setVisible(False)
        self.scan_progress.setVisible(False)
        self.scan_btn.setVisible(True)
        self.clear_scan_btn.setVisible(True)
        extra = getattr(self, "_pending_drop_pl_tracks", [])
        self._pending_drop_pl_tracks = []
        self._finish_drop_append(extra + tracks)

    def _on_drop_scan_error(self, message: str):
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
        QTimer.singleShot(0, self._sync_track_label_alignment)

    def _on_space_pressed(self):
        cur_track = self.current_or_first_selected_track()
        if self.player_bar.current_track is not None:
            if cur_track and cur_track.abs_path != self.player_bar.current_track.abs_path:
                self._play_track_in_preview(cur_track)
            else:
                self.player_bar.toggle_play_pause()
        elif cur_track is not None:
            self._play_track_in_preview(cur_track)

    def _mark_active_list(self, which: str):
        self._last_active_list = which

    def _play_crate_track_in_preview(self, track: Track):
        self._last_active_list = "crate"
        self._play_track_in_preview(track)

    def _selected_crate_track(self) -> Optional[Track]:
        sel = self.crate_panel.tree.selectedItems()
        item = sel[0] if sel else self.crate_panel.tree.currentItem()
        if item is None:
            return None
        trk = item.data(0, Qt.ItemDataRole.UserRole)
        return trk if isinstance(trk, Track) else None

    def _play_selected_from_active_list(self):
        if self._last_active_list == "crate":
            trk = self._selected_crate_track()
            if trk is not None:
                self._play_crate_track_in_preview(trk)
            return
        sel = self.selected_tracks()
        if sel:
            self._play_track_in_preview(sel[0])

    def _step_preview_track(self, delta: int):
        cur_playing = self.player_bar.current_track
        if cur_playing is None:
            return

        if self._last_active_list == "crate":
            crate_tracks = self.crate_panel.tracks()
            n = len(crate_tracks)
            if n == 0:
                return
            start_row = 0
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

        # 1. Inline Cell Edit (editable tag cells only)
        if idx.column() in TrackTableModel.COLUMN_TO_TAG_FIELD and not is_trashed:
            edit_cell_act = QAction(f"Edit {col_name}...\tF2", self)
            edit_cell_act.setIcon(
                ui_icon("document-edit", QStyle.StandardPixmap.SP_FileDialogDetailedView)
            )
            edit_cell_act.triggered.connect(lambda: self.table.edit(idx))
            menu.addAction(edit_cell_act)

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
            menu.addSeparator()

        # 2. External Playback & Crate
        ext_play_act = QAction("Play in External Music App", self)
        ext_play_act.setIcon(ui_icon("media-playback-start", QStyle.StandardPixmap.SP_MediaPlay))
        ext_play_act.triggered.connect(lambda: self.open_in_external_app(track))
        menu.addAction(ext_play_act)

        add_crate_act = QAction("Add Selected to Crate\tCtrl+D", self)
        add_crate_act.setIcon(ui_icon("list-add", QStyle.StandardPixmap.SP_ArrowRight))
        add_crate_act.triggered.connect(self.add_selected_to_crate)
        menu.addAction(add_crate_act)

        # 3. Metadata & Cover Artwork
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

            rg_ctx = QAction("ReplayGain Scanner...\tCtrl+Shift+R", self)
            rg_ctx.setIcon(
                ui_icon("audio-volume-high", QStyle.StandardPixmap.SP_MediaVolume)
            )
            rg_ctx.triggered.connect(self.open_replaygain_dialog)
            menu.addAction(rg_ctx)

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

            if track.has_cover or any(t.has_cover for t in self.selected_tracks()):
                rem_art_act = QAction("Remove Cover Artwork...", self)
                rem_art_act.setIcon(
                    ui_icon("edit-delete", QStyle.StandardPixmap.SP_DialogDiscardButton)
                )
                rem_art_act.triggered.connect(self.remove_selected_artwork)
                art_menu.addAction(rem_art_act)

        menu.addSeparator()

        # 4. Web Lookup, Quick Filter & Copy
        short_q = google_query if len(google_query) <= 44 else google_query[:41] + "..."
        safe_q = short_q.replace("&", "&&")
        google_act = QAction(f'Search Google: "{safe_q}"\tCtrl+G', self)
        google_act.setIcon(ui_icon("edit-find", QStyle.StandardPixmap.SP_FileDialogContentsView))
        google_act.triggered.connect(lambda: self.lookup_track_on_web(track, "google"))
        menu.addAction(google_act)

        web_menu = menu.addMenu("More Web Lookups")
        web_menu.setIcon(ui_icon("internet-web-browser", QStyle.StandardPixmap.SP_DriveNetIcon))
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
        mb_act = QAction("Lookup Release on MusicBrainz", self)
        mb_act.triggered.connect(lambda: self.lookup_track_on_web(track, "musicbrainz"))
        web_menu.addAction(mb_act)

        discogs_act = QAction("Lookup Master Release on Discogs", self)
        discogs_act.triggered.connect(lambda: self.lookup_track_on_web(track, "discogs"))
        web_menu.addAction(discogs_act)

        qf_menu = menu.addMenu("Filter by This Song's...")
        qf_menu.setIcon(ui_icon("view-filter", QStyle.StandardPixmap.SP_FileDialogListView))
        if track.artist:
            a_act = QAction(f"Artist: {track.artist.replace('&', '&&')}", self)
            a_act.triggered.connect(lambda: self.artist_edit.setText(track.artist))
            qf_menu.addAction(a_act)
        if track.album:
            alb_act = QAction(f"Album: {track.album.replace('&', '&&')}", self)
            alb_act.triggered.connect(lambda: self.album_edit.setText(track.album))
            qf_menu.addAction(alb_act)
        lang_label = track.language or UNTAGGED_FILTER
        l_act = QAction(f"Language: {lang_label.replace('&', '&&')}", self)
        l_act.triggered.connect(
            lambda: self._quick_filter_combo(self.language_combo, track.language)
        )
        qf_menu.addAction(l_act)

        gen_label = track.genre or UNTAGGED_FILTER
        g_act = QAction(f"Genre: {gen_label.replace('&', '&&')}", self)
        g_act.triggered.connect(
            lambda: self._quick_filter_combo(self.genre_combo, track.genre)
        )
        qf_menu.addAction(g_act)

        if track.year is not None:
            y_act = QAction(f"Year: {track.year}", self)
            y_act.triggered.connect(lambda: self.set_year_range(track.year, track.year))
            qf_menu.addAction(y_act)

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

        menu.addSeparator()

        # 5. Folder, Organize/Transfer & Playlists
        open_dir_act = QAction("Open Containing Folder", self)
        open_dir_act.setIcon(ui_icon("folder-open", QStyle.StandardPixmap.SP_DirOpenIcon))
        open_dir_act.triggered.connect(lambda: self.open_containing_folder(track))
        menu.addAction(open_dir_act)

        org_menu = menu.addMenu("Organize / Transfer")
        org_menu.setIcon(make_move_icon())
        ttf_quick_ctx = QAction("Tag → File (Quick)\tCtrl+Shift+T", self)
        ttf_quick_ctx.setIcon(make_move_icon())
        ttf_quick_ctx.triggered.connect(self.run_quick_tag_to_file)
        org_menu.addAction(ttf_quick_ctx)

        ttf_prev_ctx = QAction("Tag → File (Preview & Pattern)...\tCtrl+R", self)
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

        pl_menu = menu.addMenu("Playlist")
        pl_menu.setIcon(ui_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton))
        create_pl_act = QAction("Create Playlist from Selected...", self)
        create_pl_act.setIcon(ui_icon("document-save", QStyle.StandardPixmap.SP_DialogSaveButton))
        create_pl_act.triggered.connect(lambda: self.open_playlist_dialog("create"))
        pl_menu.addAction(create_pl_act)

        update_pl_act = QAction("Update Existing Playlist with Selected...", self)
        update_pl_act.setIcon(ui_icon("view-refresh", QStyle.StandardPixmap.SP_BrowserReload))
        update_pl_act.triggered.connect(lambda: self.open_playlist_dialog("update"))
        pl_menu.addAction(update_pl_act)

        menu.addSeparator()

        # 6. Remove / Trash
        remove_list_act = QAction("Remove (from list only)\tDel", self)
        remove_list_act.setIcon(
            ui_icon("list-remove", QStyle.StandardPixmap.SP_DialogDiscardButton)
        )
        remove_list_act.triggered.connect(self.remove_selected_from_list)
        menu.addAction(remove_list_act)

        trash_files_act = QAction("Move Selected to Trash...\tCtrl+Del", self)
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
                f"Embed {source_label} ({payload.width}×{payload.height} {payload.format_label}) "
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
        self.model.mark_trashed_paths(removed)
        self.crate_panel.remove_by_paths(removed)
        if trashed_pairs:
            self._record_undo(
                TrashFilesAction(
                    label=f"Move {len(trashed_pairs)} duplicate(s) to Trash",
                    trashed_pairs=list(trashed_pairs),
                    prune_empty=bool(prune_empty),
                    protected_roots=list(protected_roots or []),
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
        after = [t for t in before if t.abs_path not in path_set]
        if len(after) == len(before):
            return
        self._record_undo(
            MainListSnapshotAction(
                label=f"Remove {len(before) - len(after)} duplicate(s) from list",
                before=before,
                after=after,
            )
        )
        self.model.set_tracks(after)
        self._refresh_filter_combos_from_model()
        self.proxy.invalidate()
        self.update_stats()
        self.statusBar().showMessage(
            f"Removed {len(before) - len(after)} song(s) from list (files untouched; Ctrl+Z to undo).",
            4000,
        )

    def open_replaygain_dialog(self):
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
        self.model.apply_updated_tracks(updated_pairs)
        self.crate_panel.apply_updated_tracks(updated_pairs)
        self._refresh_filter_combos_from_model()
        self.proxy.invalidate()
        self.update_stats()
        self._refresh_artwork_panel()
        self.statusBar().showMessage(
            f"{label}: updated {len(updated_pairs)} song(s).", 3500
        )

    def _start_metadata_write(
        self,
        tracks: list[Track],
        label: str,
        tag_changes: Optional[dict[str, str]] = None,
        artwork_mode: Optional[str] = None,
        artwork_payload: Optional[ArtworkPayload] = None,
        per_file_tag_changes: Optional[dict[str, dict[str, str]]] = None,
    ):
        if self.meta_worker and self.meta_worker.isRunning():
            QMessageBox.information(
                self, "Busy", "Please wait for the current tag save to finish."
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

        self._meta_prog = QProgressDialog(f"{label}...", "Cancel", 0, len(tracks), self)
        self._meta_prog.setWindowTitle(label)
        self._meta_prog.setWindowModality(Qt.WindowModality.WindowModal)
        self._meta_prog.setAutoClose(False)
        self._meta_prog.setAutoReset(False)
        self._meta_prog.setMinimumDuration(250)

        self._meta_label = label
        self._pending_undo_action = None
        if per_file_tag_changes:
            before_tags: dict[str, dict[str, str]] = {}
            after_tags: dict[str, dict[str, str]] = {}
            for trk in tracks:
                f_changes = per_file_tag_changes.get(trk.abs_path)
                if not f_changes:
                    continue
                prev_map: dict[str, str] = {}
                for field_name in f_changes:
                    prev_map[field_name] = str(getattr(trk, field_name, "") or "")
                before_tags[trk.abs_path] = prev_map
                after_tags[trk.abs_path] = dict(f_changes)
            if after_tags:
                self._pending_undo_action = TagEditAction(
                    label=f"{label} ({len(after_tags)} song(s))",
                    before_tags=before_tags,
                    after_tags=after_tags,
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
            self._meta_prog.hide()
            self._meta_prog.reset()
            self._meta_prog.close()
            self._meta_prog.deleteLater()
            self._meta_prog = None

        if updated_pairs:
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
            self._pending_undo_action = None
            self.model.apply_updated_tracks(updated_pairs)
            self.crate_panel.apply_updated_tracks(updated_pairs)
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
        added, _ = self.crate_panel.add_tracks(tracks, insert_at=insert_at)
        if added:
            if not self.toggle_crate_btn.isChecked():
                self.toggle_crate_btn.setChecked(True)
            self.statusBar().showMessage(f"Added {added} song(s) to The Crate.", 3000)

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

    def clear_session_edit_markings(self):
        self.model.clear_session_edits()
        self.proxy.invalidate()
        self.update_stats()
        self.statusBar().showMessage("Cleared session edit markings.", 2500)

    def clear_scan(self):
        if self.scan_worker and self.scan_worker.isRunning():
            self.cancel_scan()
        before = list(self.model.all_tracks())
        self.model.set_tracks([])
        if before:
            self._record_undo(
                MainListSnapshotAction(
                    label=f"Clear main list ({len(before)} songs)",
                    before=before,
                    after=[],
                )
            )
        self.language_combo.blockSignals(True)
        self.genre_combo.blockSignals(True)
        self.format_combo.blockSignals(True)
        self.language_combo.clear()
        self.language_combo.addItem("ALL")
        self.genre_combo.clear()
        self.genre_combo.addItem("ALL")
        self.format_combo.clear()
        self.format_combo.addItem("ALL")
        self.language_combo.blockSignals(False)
        self.genre_combo.blockSignals(False)
        self.format_combo.blockSignals(False)
        self.proxy.invalidate()
        self.update_stats()
        self._refresh_artwork_panel()
        self.statusBar().showMessage("Cleared scanned track list (The Crate was kept).", 3000)

    def remove_selected_from_list(self):
        if self.table.state() == QAbstractItemView.State.EditingState:
            return
        tracks = self.selected_tracks(include_trashed=True)
        if not tracks:
            return

        sel_rows = [idx.row() for idx in self.table.selectionModel().selectedRows()]
        first_proxy_row = min(sel_rows) if sel_rows else 0

        before = list(self.model.all_tracks())
        paths_to_remove = {t.abs_path for t in tracks}
        self.model.remove_by_paths(paths_to_remove)
        after = list(self.model.all_tracks())

        self._record_undo(
            MainListSnapshotAction(
                label=f"Remove {len(tracks)} song(s) from main list",
                before=before,
                after=after,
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

    def _on_undo_shortcut(self):
        fw = QApplication.focusWidget()
        if isinstance(fw, QLineEdit) and fw.isUndoAvailable():
            fw.undo()
            return
        if isinstance(fw, QPlainTextEdit) and fw.document().isUndoAvailable():
            fw.undo()
            return
        self.undo_last_action()

    def _on_redo_shortcut(self):
        fw = QApplication.focusWidget()
        if isinstance(fw, QLineEdit) and fw.isRedoAvailable():
            fw.redo()
            return
        if isinstance(fw, QPlainTextEdit) and fw.document().isRedoAvailable():
            fw.redo()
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
            self.statusBar().showMessage(f"{verb}: {action.label}", 3500)
            self._refresh_undo_buttons()
            self._drain_pending_undo_ops()
            return

        if isinstance(action, MainListSnapshotAction):
            target = action.before if is_undo else action.after
            self.model.set_tracks(list(target))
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
                for orig_p, _old_trash_p in action.trashed_pairs:
                    ok, new_loc = QFile.moveToTrash(orig_p)
                    if ok:
                        retrashed.add(orig_p)
                        loc_str = str(new_loc) if new_loc else ""
                        if not loc_str or not Path(loc_str).exists():
                            loc_str = _locate_trashed_file(Path(orig_p))
                        if loc_str:
                            new_pairs.append((orig_p, loc_str))
                    else:
                        errs.append(f"{Path(orig_p).name}: Could not move back to Trash")
                if new_pairs:
                    action.trashed_pairs = new_pairs
                if retrashed:
                    self.model.mark_trashed_paths(retrashed)
                    self.crate_panel.remove_by_paths(retrashed)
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
        elif isinstance(action, RawTagEditAction):
            set_tags = action.before_set if is_undo else action.after_set
            del_keys = action.before_delete if is_undo else action.after_delete
            trk = tracks_by_path.get(action.abs_path)
            if trk is not None:
                self._release_player_if_affected([trk])
            self._undo_meta_label = f"{verb}: {action.label}"
            self._undo_meta_before_tags = None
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
            before_tags = getattr(self, "_undo_meta_before_tags", None)
            self._undo_meta_before_tags = None
            if before_tags:
                self.model.record_session_tag_edits(before_tags, updated_pairs)
            self.model.apply_updated_tracks(updated_pairs)
            self.crate_panel.apply_updated_tracks(updated_pairs)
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
            or (self.meta_worker is not None and self.meta_worker.isRunning())
            or (self.organize_worker is not None and self.organize_worker.isRunning())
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
        if self._is_undo_worker_busy():
            self._pending_undo_ops.append(True)
            return
        action = self.undo_manager.pop_undo()
        if action is None:
            return
        self._apply_undo_or_redo(action, is_undo=True)

    def redo_last_action(self):
        if self._is_undo_worker_busy():
            self._pending_undo_ops.append(False)
            return
        action = self.undo_manager.pop_redo()
        if action is None:
            return
        self._apply_undo_or_redo(action, is_undo=False)

    def _load_tracks_into_crate_with_prompt(
        self, tracks: list[Track], source_label: str
    ) -> tuple[int, int]:
        if not tracks:
            return 0, 0
        before = self.crate_panel.tracks()
        replace = False
        if self.crate_panel.count() > 0:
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
            self._record_undo(
                CrateSnapshotAction(
                    label=f"Load '{source_label}' into Crate",
                    before=before,
                    after=list(tracks),
                )
            )
            return len(tracks), 0
        return self.crate_panel.add_tracks(
            tracks, undo_label=f"Load '{source_label}' into Crate"
        )

    def load_playlist_into_crate(self):
        all_tracks = self.model.active_tracks()
        lib_root = Path(self.library_root) if self.library_root else None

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
            loaded_tracks, disk_n, offline_n = load_playlist_tracks_standalone(
                pl_path, library_tracks=all_tracks, library_root=lib_root
            )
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
        added, skipped = self._load_tracks_into_crate_with_prompt(loaded_tracks, pl_path.name)
        if added == 0 and skipped == 0:
            return
        if was_empty or self.crate_panel.count() == len(loaded_tracks):
            self._set_loaded_crate_playlist(pl_path)
        parts = [f"Loaded {added} song(s) into Crate"]
        if disk_n:
            parts.append(f"{disk_n} read from disk")
        if offline_n:
            parts.append(f"{offline_n} external/offline entries")
        if skipped:
            parts.append(f"{skipped} duplicates skipped")
        self.statusBar().showMessage(" · ".join(parts), 4500)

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
        lib_path = Path(self.library_root) if self.library_root else None
        self.model.apply_moved_paths(
            moved_pairs,
            lib_path,
            keep_outside_root=keep_outside_root,
            fallback_root=fallback_root,
        )
        self.crate_panel.apply_moved_paths(moved_pairs, lib_path)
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
        if mode == "move" and (result.moved_pairs or result.companion_moves):
            track_moves = [(old_abs, str(new_dst.resolve())) for old_abs, new_dst in result.moved_pairs]
            action = FileOrganizeAction(
                label=f"Tag → File ({len(track_moves)} track(s))",
                track_moves=track_moves,
                companion_moves=list(result.companion_moves),
                protected_roots=list(protected_roots),
                prune_empty=prune_empty,
            )
            self.undo_manager.push(action)
            self._refresh_undo_buttons()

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
        elif self._last_active_list == "crate" and self._selected_crate_track() is not None:
            target = self._selected_crate_track()
        else:
            target = self.current_or_first_selected_track()
        if target is None or self.model.is_trashed(target.abs_path):
            QMessageBox.information(
                self, "No Song Selected", "Select a song first to view properties or edit tags."
            )
            return
        lib_path = Path(self.library_root) if self.library_root else None
        if self._last_active_list == "crate" and track is None:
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
            self.model.record_session_tag_edits(
                {old_track.abs_path: core_before}, [(old_track.abs_path, updated_track)]
            )
        self._record_undo(action)
        self.model.apply_updated_tracks([(old_track.abs_path, updated_track)])
        self.crate_panel.apply_updated_tracks([(old_track.abs_path, updated_track)])
        self._refresh_filter_combos_from_model()
        self.proxy.invalidate()
        self.update_stats()
        self._refresh_artwork_panel()
        self.statusBar().showMessage(f"Saved tags for {Path(updated_track.abs_path).name}", 3500)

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

    def run_quick_tag_to_file(self):
        tracks = self.selected_tracks()
        if not tracks:
            QMessageBox.information(self, "No Selection", "Select one or more songs first.")
            return
        if self._is_undo_worker_busy():
            QMessageBox.information(
                self, "Busy", "Wait for the current tag or file operation to finish."
            )
            return

        if self.settings.value("organize_always_preview", False, type=bool):
            self.open_tag_to_file_dialog()
            return

        pattern = self.settings.value("organize_pattern", "", type=str).strip()
        base_dir = self.settings.value("organize_base_dir", "", type=str).strip() or self.library_root
        if not pattern or (not is_absolute_pattern(pattern) and not base_dir):
            self.open_tag_to_file_dialog(
                warning_banner="Set your Library Folder and Naming Pattern first, then click Apply."
            )
            return

        collision = self.settings.value("organize_collision_policy", "skip", type=str)
        move_comp = self.settings.value("organize_move_companions", True, type=bool)
        prune_empty = self.settings.value("organize_prune_empty", True, type=bool)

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
            self.open_tag_to_file_dialog(
                warning_banner="Quick Tag → File paused for review: "
                + ", ".join(reasons)
                + ". Fix tags or review unchecked rows before applying."
            )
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
        self._release_player_if_affected(active_tracks)

        protected: list[Path] = []
        if self.library_root:
            protected.append(Path(self.library_root))
        if base_dir:
            protected.append(Path(base_dir))

        self._quick_org_base_dir = base_dir
        self._quick_org_prune = prune_empty
        self._quick_org_protected = [str(p) for p in protected]

        self._organize_prog = QProgressDialog(
            "Organizing files from tags...", "Cancel", 0, max(1, len(active_tracks)), self
        )
        self._organize_prog.setWindowTitle("Tag → File")
        self._organize_prog.setWindowModality(Qt.WindowModality.WindowModal)
        self._organize_prog.setMinimumDuration(250)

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

    def trash_selected_tracks(self):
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
        if hasattr(self, "_trash_prog") and self._trash_prog is not None:
            self._trash_prog.canceled.disconnect()
            self._trash_prog.close()
            self._trash_prog.deleteLater()
            self._trash_prog = None

        trashed_pairs = (
            list(self.trash_worker.trashed_pairs) if self.trash_worker is not None else []
        )
        prune_empty = bool(getattr(self, "_pending_trash_prune_empty", False))
        protected = [Path(self.library_root)] if self.library_root else []
        pruned_dirs: list[Path] = []
        if trashed_paths:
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
