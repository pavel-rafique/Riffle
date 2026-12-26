"""Shared UI constants, icon builders, formatters, web-lookup helpers, and settings."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Callable, Optional, Sequence
from urllib.parse import urlencode

from PyQt6.QtCore import QPoint, QPointF, QRectF, QSettings, QSize, Qt, QThread, QUrl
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


_SYMBOLIC_ICON_CACHE: dict[tuple[str, str], QIcon] = {}


def _poly_path(points: list[tuple[float, float]], closed: bool = False) -> QPainterPath:
    path = QPainterPath()
    if not points:
        return path
    path.moveTo(points[0][0], points[0][1])
    for x, y in points[1:]:
        path.lineTo(x, y)
    if closed:
        path.closeSubpath()
    return path


def _make_symbolic_icon(theme_name: str) -> Optional[QIcon]:
    """Crisp Breeze-style monochrome line-art fallback icons for Windows/macOS."""
    app_inst = QApplication.instance()
    fg = (
        app_inst.palette().color(QPalette.ColorRole.ButtonText)
        if app_inst is not None
        else QColor("#232629")
    )
    cache_key = (theme_name, fg.name())
    cached = _SYMBOLIC_ICON_CACHE.get(cache_key)
    if cached is not None:
        return cached

    supported = {
        "folder-music",
        "folder-open",
        "document-open",
        "folder-favorites",
        "view-refresh",
        "edit-undo",
        "edit-redo",
        "window-close",
        "process-stop",
        "help-about",
        "edit-find",
        "document-edit",
        "application-menu",
        "edit-copy",
        "edit-paste",
        "document-save",
        "audio-volume-high",
        "audio-volume-muted",
        "media-playback-start",
        "media-playback-pause",
        "media-playback-stop",
        "media-skip-backward",
        "media-skip-forward",
        "list-add",
        "list-remove",
        "insert-image",
        "edit-delete",
        "user-trash",
        "internet-web-browser",
        "view-filter",
        "view-statistics",
    }
    if theme_name not in supported:
        return None

    pix = QPixmap(24, 24)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(fg, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if theme_name == "folder-music":
        p.drawPath(_poly_path([(3, 6), (9, 6), (11, 8), (21, 8), (21, 19), (3, 19)], closed=True))
        p.drawLine(QPointF(13.5, 15.8), QPointF(13.5, 11.0))
        p.drawLine(QPointF(13.5, 11.0), QPointF(16.5, 10.4))
        p.drawEllipse(QRectF(10.8, 14.5, 2.7, 2.2))

    elif theme_name in {"folder-open", "document-open"}:
        p.drawPath(_poly_path([(3, 6), (9, 6), (11, 8), (19.5, 8), (19.5, 11.5)]))
        p.drawPath(_poly_path([(3, 6), (3, 19), (19.5, 19), (21.5, 11.5), (5.5, 11.5), (3, 19)]))

    elif theme_name == "folder-favorites":
        p.drawPath(_poly_path([(3, 6), (9, 6), (11, 8), (21, 8), (21, 19), (3, 19)], closed=True))
        thin = QPen(fg, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(thin)
        p.drawPath(
            _poly_path(
                [
                    (12.0, 10.7), (12.9, 12.6), (15.0, 12.9), (13.5, 14.3), (13.9, 16.4),
                    (12.0, 15.4), (10.1, 16.4), (10.5, 14.3), (9.0, 12.9), (11.1, 12.6),
                ],
                closed=True,
            )
        )

    elif theme_name == "view-refresh":
        p.drawArc(QRectF(5.0, 5.0, 14.0, 14.0), 35 * 16, 290 * 16)
        p.drawPath(_poly_path([(17.8, 4.6), (17.8, 8.4), (14.0, 8.4)]))

    elif theme_name == "edit-undo":
        p.drawPath(_poly_path([(9.0, 6.0), (5.5, 9.5), (9.0, 13.0)]))
        p.drawLine(QPointF(5.5, 9.5), QPointF(14.0, 9.5))
        p.drawArc(QRectF(9.75, 9.5, 8.5, 8.5), 90 * 16, -180 * 16)
        p.drawLine(QPointF(14.0, 18.0), QPointF(9.5, 18.0))

    elif theme_name == "edit-redo":
        p.drawPath(_poly_path([(15.0, 6.0), (18.5, 9.5), (15.0, 13.0)]))
        p.drawLine(QPointF(18.5, 9.5), QPointF(10.0, 9.5))
        p.drawArc(QRectF(5.75, 9.5, 8.5, 8.5), 90 * 16, 180 * 16)
        p.drawLine(QPointF(10.0, 18.0), QPointF(14.5, 18.0))

    elif theme_name == "window-close":
        p.drawLine(QPointF(6.5, 6.5), QPointF(17.5, 17.5))
        p.drawLine(QPointF(17.5, 6.5), QPointF(6.5, 17.5))

    elif theme_name == "process-stop":
        p.drawEllipse(QRectF(4.0, 4.0, 16.0, 16.0))
        p.drawLine(QPointF(9.0, 9.0), QPointF(15.0, 15.0))
        p.drawLine(QPointF(15.0, 9.0), QPointF(9.0, 15.0))

    elif theme_name == "help-about":
        p.drawEllipse(QRectF(4.0, 4.0, 16.0, 16.0))
        p.drawLine(QPointF(12.0, 8.0), QPointF(12.0, 8.3))
        p.drawLine(QPointF(12.0, 11.2), QPointF(12.0, 16.2))

    elif theme_name == "edit-find":
        p.drawEllipse(QRectF(4.5, 4.5, 11.0, 11.0))
        p.drawLine(QPointF(14.0, 14.0), QPointF(19.5, 19.5))

    elif theme_name == "document-edit":
        p.drawPath(_poly_path([(16.2, 4.3), (19.2, 7.3), (9.2, 17.3), (5.5, 18.2), (6.4, 14.5)], closed=True))
        p.drawLine(QPointF(5.0, 20.0), QPointF(19.0, 20.0))

    elif theme_name == "application-menu":
        p.drawLine(QPointF(4.5, 7.0), QPointF(19.5, 7.0))
        p.drawLine(QPointF(4.5, 12.0), QPointF(19.5, 12.0))
        p.drawLine(QPointF(4.5, 17.0), QPointF(19.5, 17.0))

    elif theme_name == "edit-copy":
        p.drawPath(_poly_path([(9.0, 15.5), (5.0, 15.5), (5.0, 4.5), (14.5, 4.5), (14.5, 8.5)]))
        p.drawRoundedRect(QRectF(9.0, 8.5, 10.0, 11.0), 1.2, 1.2)

    elif theme_name == "edit-paste":
        p.drawRoundedRect(QRectF(5.0, 6.0, 14.0, 14.0), 1.5, 1.5)
        p.drawRoundedRect(QRectF(8.5, 3.8, 7.0, 3.4), 1.0, 1.0)

    elif theme_name == "document-save":
        p.drawPath(_poly_path([(4.5, 4.5), (16.5, 4.5), (19.5, 7.5), (19.5, 19.5), (4.5, 19.5)], closed=True))
        p.drawRect(QRectF(8.0, 4.5, 7.0, 5.0))
        p.drawRect(QRectF(7.5, 13.5, 9.0, 6.0))

    elif theme_name == "audio-volume-high":
        p.drawPath(_poly_path([(4.0, 9.5), (7.8, 9.5), (12.2, 5.8), (12.2, 18.2), (7.8, 14.5), (4.0, 14.5)], closed=True))
        p.drawArc(QRectF(11.5, 8.5, 5.0, 7.0), -55 * 16, 110 * 16)
        p.drawArc(QRectF(13.0, 6.0, 7.0, 12.0), -55 * 16, 110 * 16)

    elif theme_name == "audio-volume-muted":
        p.drawPath(_poly_path([(4.0, 9.5), (7.8, 9.5), (12.2, 5.8), (12.2, 18.2), (7.8, 14.5), (4.0, 14.5)], closed=True))
        p.drawLine(QPointF(15.2, 9.2), QPointF(20.0, 14.8))
        p.drawLine(QPointF(20.0, 9.2), QPointF(15.2, 14.8))

    elif theme_name == "media-playback-start":
        p.drawPath(_poly_path([(7.5, 5.5), (18.5, 12.0), (7.5, 18.5)], closed=True))

    elif theme_name == "media-playback-pause":
        p.drawRoundedRect(QRectF(6.5, 5.5, 3.6, 13.0), 1.0, 1.0)
        p.drawRoundedRect(QRectF(13.9, 5.5, 3.6, 13.0), 1.0, 1.0)

    elif theme_name == "media-playback-stop":
        p.drawRoundedRect(QRectF(6.5, 6.5, 11.0, 11.0), 1.2, 1.2)

    elif theme_name == "media-skip-backward":
        p.drawLine(QPointF(6.0, 6.0), QPointF(6.0, 18.0))
        p.drawPath(_poly_path([(18.0, 6.0), (8.8, 12.0), (18.0, 18.0)], closed=True))

    elif theme_name == "media-skip-forward":
        p.drawPath(_poly_path([(6.0, 6.0), (15.2, 12.0), (6.0, 18.0)], closed=True))
        p.drawLine(QPointF(18.0, 6.0), QPointF(18.0, 18.0))

    elif theme_name == "list-add":
        p.drawLine(QPointF(12.0, 5.5), QPointF(12.0, 18.5))
        p.drawLine(QPointF(5.5, 12.0), QPointF(18.5, 12.0))

    elif theme_name == "list-remove":
        p.drawLine(QPointF(5.5, 12.0), QPointF(18.5, 12.0))

    elif theme_name == "insert-image":
        p.drawRoundedRect(QRectF(4.0, 5.0, 16.0, 14.0), 1.5, 1.5)
        p.drawPath(_poly_path([(4.5, 16.5), (9.2, 11.8), (13.0, 15.5), (15.5, 13.0), (19.5, 17.0)]))
        p.drawEllipse(QRectF(7.6, 7.8, 2.2, 2.2))

    elif theme_name in {"edit-delete", "user-trash"}:
        p.drawLine(QPointF(5.0, 7.0), QPointF(19.0, 7.0))
        p.drawLine(QPointF(9.5, 4.5), QPointF(14.5, 4.5))
        p.drawPath(_poly_path([(6.5, 7.0), (7.5, 19.5), (16.5, 19.5), (17.5, 7.0)]))
        p.drawLine(QPointF(10.3, 10.2), QPointF(10.6, 16.5))
        p.drawLine(QPointF(13.7, 10.2), QPointF(13.4, 16.5))

    elif theme_name == "internet-web-browser":
        p.drawEllipse(QRectF(4.0, 4.0, 16.0, 16.0))
        p.drawEllipse(QRectF(8.5, 4.0, 7.0, 16.0))
        p.drawLine(QPointF(4.5, 12.0), QPointF(19.5, 12.0))

    elif theme_name == "view-filter":
        p.drawPath(_poly_path([(4.5, 5.5), (19.5, 5.5), (14.0, 12.0), (14.0, 18.5), (10.0, 16.5), (10.0, 12.0)], closed=True))

    elif theme_name == "view-statistics":
        p.drawLine(QPointF(4.5, 19.0), QPointF(19.5, 19.0))
        p.drawRect(QRectF(6.0, 12.0, 3.0, 7.0))
        p.drawRect(QRectF(10.5, 8.0, 3.0, 11.0))
        p.drawRect(QRectF(15.0, 5.0, 3.0, 14.0))

    p.end()
    icon = QIcon(pix)
    _SYMBOLIC_ICON_CACHE[cache_key] = icon
    return icon


def ui_icon(theme_name: str, fallback: Optional[QStyle.StandardPixmap] = None) -> QIcon:
    icon = QIcon.fromTheme(theme_name)
    if not icon.isNull():
        return icon
    symbolic = _make_symbolic_icon(theme_name)
    if symbolic is not None:
        return symbolic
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


def format_timestamp(ts: float, include_seconds: bool = False) -> str:
    if not ts or ts <= 0:
        return ""
    try:
        fmt = "%Y-%m-%d %H:%M:%S" if include_seconds else "%Y-%m-%d %H:%M"
        return datetime.fromtimestamp(ts).strftime(fmt)
    except (OSError, OverflowError, ValueError):
        return ""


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


_ORPHANED_THREADS: set[QThread] = set()


def cleanup_qthread(
    worker: Optional[QThread],
    signals: Sequence[object] = (),
    timeout_ms: int = 1500,
    cancel_fn: Optional[Callable[[], None]] = None,
) -> None:
    """Safely cancels, disconnects, and stops/orphans a QThread without PyQt6 GC SIGABRT.

    If the thread does not exit within ``timeout_ms``, a strong Python reference is held in
    ``_ORPHANED_THREADS`` until ``worker.finished`` fires so Python GC never destroys the
    C++ QThread wrapper while the thread is still running.
    """
    if worker is None:
        return
    if cancel_fn is not None:
        try:
            cancel_fn()
        except Exception:
            pass
    for sig in signals:
        try:
            sig.disconnect()  # type: ignore[attr-defined]
        except Exception:
            pass
    if worker.isRunning():
        if not worker.wait(timeout_ms):
            try:
                worker.setParent(None)
            except Exception:
                pass
            _ORPHANED_THREADS.add(worker)

            def _release(w: QThread = worker) -> None:
                _ORPHANED_THREADS.discard(w)
                try:
                    w.deleteLater()
                except Exception:
                    pass

            try:
                worker.finished.connect(_release)
            except Exception:
                pass
            if not worker.isRunning():
                _release()
            return
    try:
        worker.deleteLater()
    except Exception:
        pass

