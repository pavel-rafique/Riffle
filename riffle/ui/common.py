"""Shared UI constants, icon builders, formatters, web-lookup helpers, and settings."""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urlencode

from PyQt6.QtCore import QPoint, QPointF, QRectF, QSettings, QSize, Qt, QUrl
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap, QPolygon
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QLineEdit, QStyle, QWidget

from riffle.organizer import get_track_tag
from riffle.scanner import Track
from riffle.tag_editor import ArtworkPayload

UNTAGGED_FILTER = "<Untagged>"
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

