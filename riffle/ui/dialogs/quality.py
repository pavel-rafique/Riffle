"""High-end Audio Quality Check dialog, interactive Spectrogram, and PSD Curve widgets."""

from __future__ import annotations

import html
import math
import os
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import QEvent, QPointF, QRect, QRectF, QSettings, Qt, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QCloseEvent,
    QColor,
    QFont,
    QKeyEvent,
    QKeySequence,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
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
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStyle,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from riffle.file_ops import TrashWorker, reveal_file_in_file_manager
from riffle.player import ElidedLabel, PreviewPlayerBar
from riffle.quality import (
    COLORMAPS,
    AudioQualityResult,
    NullTestResult,
    NullTestWorker,
    QualityScanWorker,
    SpectrogramWorker,
    detect_quality_engines,
    export_quality_report_csv,
    export_quality_report_html,
)
from riffle.scanner import Track
from riffle.ui.common import (
    cleanup_qthread,
    format_duration,
    format_size,
    ui_icon,
)


def _format_res_spec(res: AudioQualityResult) -> str:
    if res.is_dsd:
        mhz = res.sample_rate / 1_000_000.0 if res.sample_rate else 2.82
        return f"DSD {mhz:.2f}MHz"
    sr = f"{res.sample_rate / 1000.0:g}kHz" if res.sample_rate else ""
    if res.is_lossless and res.bit_depth:
        return f"{res.bit_depth}-bit/{sr}" if sr else f"{res.bit_depth}-bit"
    if not res.is_lossless and res.bitrate:
        return f"{res.bitrate}k {sr}".strip()
    return sr


# ---------------------------------------------------------------------------
# Color & Formatting Helpers
# ---------------------------------------------------------------------------


def _verdict_colors(verdict: str, severity: int) -> tuple[QColor, QColor]:
    """Return (background_tint, foreground_text) for a verdict badge."""
    if severity >= 3:  # Corrupt, Error, Likely Transcode, Fake Hi-Res, Fake 24-bit
        return QColor(211, 47, 47, 45), QColor(211, 47, 47)
    if severity == 2:  # Suspect, Clipped / Low DR
        return QColor(249, 168, 37, 45), QColor(215, 130, 0)
    if severity == 1:  # Natural Roll-off
        return QColor(25, 118, 210, 38), QColor(25, 118, 210)
    return QColor(46, 125, 50, 38), QColor(46, 125, 50)


def _detail_bullet_color(text: str) -> str:
    """Return a clean semantic text color for a Verdict Breakdown bullet."""
    low = text.lower()
    # Critical / Unacceptable / Red Flag (Red)
    if any(
        kw in low
        for kw in (
            "integrity failed",
            "brickwall",
            "transcoded from a lossy",
            "fake ",
            "no real ultrasonic",
            "heavy loudness-war",
            "clipping detected",
            "out-of-phase",
            "abrupt ending",
            "low upper bandwidth",
            "file does not exist",
        )
    ):
        return "#d32f2f"
    # Minor Warning / Caution (Amber / Orange)
    if any(
        kw in low
        for kw in (
            "moderately compressed",
            "moderate ",
            "excessive digital silence",
            "channel imbalance",
            "dc offset",
            "dual-mono",
            "weak ",
            "md5 checksum is unset",
            "no sharp spectral brickwall",
        )
    ):
        return "#e65100"
    # Informational / Neutral (Blue)
    if any(
        kw in low
        for kw in (
            "gradual high-frequency roll-off",
            "1-bit dsd",
            "measured spectral bandwidth",
        )
    ):
        return "#1976d2"
    # Positive / Verified (Green)
    if any(
        kw in low
        for kw in (
            "bit-perfect integrity verified",
            "full cd-quality lossless",
            "genuine hi-res",
            "effective bit-depth verified",
            "excellent dynamic range",
            "healthy dynamic range",
        )
    ):
        return "#2e7d32"
    return "inherit"


def _dr_color(dr: Optional[float]) -> Optional[QColor]:
    if dr is None:
        return None
    d = int(round(dr))
    if d <= 6:
        return QColor(229, 57, 53)
    if d <= 8:
        return QColor(245, 124, 0)
    if d >= 12:
        return QColor(76, 175, 80)
    return None


class _SortableItem(QTableWidgetItem):
    """QTableWidgetItem that sorts by a numeric/tuple UserRole key when present."""

    def __lt__(self, other: QTableWidgetItem) -> bool:
        a = self.data(Qt.ItemDataRole.UserRole)
        b = other.data(Qt.ItemDataRole.UserRole)
        if a is not None and b is not None:
            try:
                return a < b
            except TypeError:
                pass
        return super().__lt__(other)


# ---------------------------------------------------------------------------
# Custom Interactive Spectrogram Widget (QSizePolicy.Ignored + paintEvent)
# ---------------------------------------------------------------------------


class SpectrogramWidget(QWidget):
    """High-res spectrogram viewer with kHz/time axes, dBFS colorbar, footer, click-to-seek & hover crosshair."""

    clicked_zoom = pyqtSignal()
    seek_requested = pyqtSignal(int)  # milliseconds
    save_requested = pyqtSignal()

    MARGIN_L = 54
    MARGIN_R = 14
    MARGIN_T = 12
    MARGIN_B = 72  # Time axis + dBFS colorbar + Sample Rate / Nyquist footer

    _COLORBAR_STOPS: dict[str, list[tuple[float, str]]] = {
        "intensity": [
            (0.00, "#05060b"),
            (0.16, "#1b148c"),
            (0.32, "#7e12a8"),
            (0.48, "#d9163c"),
            (0.66, "#f7630c"),
            (0.84, "#ffe124"),
            (1.00, "#ffffff"),
        ],
        "fiery": [
            (0.00, "#060408"),
            (0.25, "#59090c"),
            (0.50, "#c8230a"),
            (0.75, "#f58a07"),
            (1.00, "#fff8d6"),
        ],
        "magma": [
            (0.00, "#05040d"),
            (0.25, "#3b0f70"),
            (0.50, "#8c2981"),
            (0.75, "#de4968"),
            (0.90, "#fe9f6d"),
            (1.00, "#fcfdbf"),
        ],
        "plasma": [
            (0.00, "#0d0887"),
            (0.25, "#6a00a8"),
            (0.50, "#b12a90"),
            (0.75, "#e16462"),
            (0.90, "#fca636"),
            (1.00, "#f0f921"),
        ],
        "viridis": [
            (0.00, "#0b0718"),
            (0.25, "#3b528b"),
            (0.50, "#21918c"),
            (0.75, "#5ec962"),
            (1.00, "#fde725"),
        ],
        "cool": [
            (0.00, "#05070e"),
            (0.35, "#0d47a1"),
            (0.70, "#00acc1"),
            (1.00, "#e0f7fa"),
        ],
    }

    def __init__(
        self,
        allow_zoom_click: bool = True,
        allow_seek: bool = True,
        allow_save: bool = True,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._pixmap: Optional[QPixmap] = None
        self._nyquist_hz: float = 22050.0
        self._sample_rate: int = 44100
        self._cutoff_hz: float = 0.0
        self._allow_seek: bool = allow_seek
        self._allow_save: bool = allow_save
        self._duration_sec: float = 0.0
        self._freq_scale: str = "lin"
        self._colormap: str = "magma"
        self._status_text: str = "Select a track to inspect its spectrogram"
        self._hover_pos: Optional[QPointF] = None
        self._allow_zoom_click = allow_zoom_click

        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setMinimumHeight(210)
        self.setMouseTracking(True)
        if allow_zoom_click:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip("Click to zoom · Ctrl+Click or Right-Click to play from timestamp")

    def set_loading(self, text: str = "Rendering spectrogram...") -> None:
        self._pixmap = None
        self._status_text = text
        self.update()

    def set_empty(self, text: str = "Select a track to inspect its spectrogram") -> None:
        self._pixmap = None
        self._status_text = text
        self.update()

    def set_spectrogram(
        self,
        pixmap: Optional[QPixmap],
        nyquist_hz: float,
        cutoff_hz: float,
        duration_sec: float,
        freq_scale: str = "lin",
        colormap: str = "magma",
        sample_rate: int = 0,
    ) -> None:
        self._pixmap = pixmap if (pixmap and not pixmap.isNull()) else None
        self._nyquist_hz = max(4000.0, nyquist_hz)
        self._sample_rate = sample_rate or int(round(self._nyquist_hz * 2))
        self._cutoff_hz = max(0.0, cutoff_hz)
        self._duration_sec = max(0.0, duration_sec)
        self._freq_scale = freq_scale
        self._colormap = colormap
        self._status_text = "" if self._pixmap else "Unable to render spectrogram"
        self.update()

    def current_pixmap(self) -> Optional[QPixmap]:
        return self._pixmap

    def _plot_rect(self) -> QRect:
        return QRect(
            self.MARGIN_L,
            self.MARGIN_T,
            max(10, self.width() - self.MARGIN_L - self.MARGIN_R),
            max(10, self.height() - self.MARGIN_T - self.MARGIN_B),
        )

    def _hz_to_y(self, hz: float, plot: QRect) -> float:
        hz = max(0.0, min(self._nyquist_hz, hz))
        if self._freq_scale == "log":
            f_min = 20.0
            frac = math.log(max(f_min, hz) / f_min) / math.log(max(f_min + 1.0, self._nyquist_hz) / f_min)
        else:
            frac = hz / self._nyquist_hz
        return plot.bottom() - frac * plot.height()

    def _y_to_hz(self, y: float, plot: QRect) -> float:
        frac = max(0.0, min(1.0, (plot.bottom() - y) / max(1, plot.height())))
        if self._freq_scale == "log":
            f_min = 20.0
            return f_min * ((self._nyquist_hz / f_min) ** frac)
        return frac * self._nyquist_hz

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self._hover_pos = event.position()
        self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_pos = None
        self.update()
        super().leaveEvent(event)

    def _x_to_ms(self, x: float, plot: QRect) -> int:
        if self._duration_sec <= 0:
            return 0
        frac = max(0.0, min(1.0, (x - plot.left()) / max(1, plot.width())))
        return int(round(frac * self._duration_sec * 1000.0))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        plot = self._plot_rect()
        pos = event.position()
        in_plot = plot.contains(int(pos.x()), int(pos.y()))
        if self._pixmap is not None and in_plot:
            if (
                self._allow_seek
                and event.button() == Qt.MouseButton.LeftButton
                and bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            ):
                self.seek_requested.emit(self._x_to_ms(pos.x(), plot))
                return
            if event.button() == Qt.MouseButton.RightButton:
                ms = self._x_to_ms(pos.x(), plot)
                menu = QMenu(self)
                if self._allow_seek:
                    play_act = QAction(f"Play from Here ({format_duration(ms // 1000)})", self)
                    play_act.triggered.connect(lambda: self.seek_requested.emit(ms))
                    menu.addAction(play_act)
                if self._allow_zoom_click:
                    zoom_act = QAction("Zoom Full-Size Spectrogram...", self)
                    zoom_act.triggered.connect(self.clicked_zoom.emit)
                    menu.addAction(zoom_act)
                if self._allow_save:
                    save_act = QAction("Save Spectrogram PNG...", self)
                    save_act.triggered.connect(self.save_requested.emit)
                    menu.addAction(save_act)
                if not menu.isEmpty():
                    menu.exec(self.mapToGlobal(event.position().toPoint()))
                return
            if self._allow_zoom_click and event.button() == Qt.MouseButton.LeftButton:
                self.clicked_zoom.emit()
                return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        bg = QColor(7, 8, 12)
        p.fillRect(self.rect(), bg)

        plot = self._plot_rect()
        p.fillRect(plot, QColor(4, 5, 8))

        if self._pixmap is None:
            p.setPen(QColor(150, 160, 175))
            p.drawText(plot, Qt.AlignmentFlag.AlignCenter, self._status_text)
            p.end()
            return

        # Draw spectrogram image inside plot area
        p.drawPixmap(plot, self._pixmap)

        # Frequency axis ticks & faint grid
        nyq_khz = self._nyquist_hz / 1000.0
        if self._freq_scale == "log":
            ticks_khz = [0.1, 0.5, 1, 2, 4, 8, 12, 16, 20, 22, 32, 48, 64, 96]
        elif nyq_khz <= 25:
            ticks_khz = [0, 5, 10, 15, 20, 22]
        elif nyq_khz <= 50:
            ticks_khz = [0, 8, 16, 20, 24, 32, 40, 48]
        else:
            ticks_khz = [0, 16, 24, 32, 48, 64, 80, 96]

        font = QFont(self.font())
        font.setPointSize(max(8, font.pointSize() - 1))
        p.setFont(font)

        grid_pen = QPen(QColor(255, 255, 255, 30), 1, Qt.PenStyle.DotLine)
        text_pen = QPen(QColor(198, 204, 214))
        for khz in ticks_khz:
            hz = khz * 1000.0
            if hz > self._nyquist_hz * 1.005:
                continue
            y = self._hz_to_y(min(hz, self._nyquist_hz), plot)
            p.setPen(grid_pen)
            p.drawLine(plot.left(), int(y), plot.right(), int(y))
            p.setPen(text_pen)
            lbl = f"{khz:g}k" if khz >= 1 else "0"
            p.drawText(
                QRect(2, int(y) - 8, self.MARGIN_L - 8, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                lbl,
            )

        # Time axis ticks
        if self._duration_sec > 0:
            n_t = 5
            for i in range(n_t + 1):
                frac = i / n_t
                x = plot.left() + int(frac * plot.width())
                sec = int(round(frac * self._duration_sec))
                p.setPen(text_pen)
                align = Qt.AlignmentFlag.AlignHCenter
                rx = x - 24
                if i == 0:
                    align = Qt.AlignmentFlag.AlignLeft
                    rx = x
                elif i == n_t:
                    align = Qt.AlignmentFlag.AlignRight
                    rx = x - 48
                p.drawText(
                    QRect(rx, plot.bottom() + 4, 48, 16),
                    align | Qt.AlignmentFlag.AlignVCenter,
                    format_duration(sec),
                )

        # Horizontal dBFS Colorbar Legend (-120 dBFS -> 0 dBFS)
        bar_y = plot.bottom() + 26
        lbl_w = 68
        bar_x1 = plot.left() + lbl_w + 8
        bar_x2 = plot.right() - 56
        if bar_x2 > bar_x1 + 40:
            p.setPen(QColor(175, 182, 194))
            p.drawText(
                QRect(plot.left(), bar_y - 2, lbl_w, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                "-120 dBFS",
            )
            bar_rect = QRectF(bar_x1, bar_y + 1, bar_x2 - bar_x1, 10)
            grad = QLinearGradient(bar_rect.left(), 0, bar_rect.right(), 0)
            stops = self._COLORBAR_STOPS.get(self._colormap, self._COLORBAR_STOPS["intensity"])
            for pos, col_hex in stops:
                grad.setColorAt(pos, QColor(col_hex))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(bar_rect, 4.0, 4.0)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QColor(175, 182, 194))
            p.drawText(
                QRect(int(bar_x2) + 8, bar_y - 2, 52, 16),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "0 dBFS",
            )

        # Subtle separator & Sample Rate / Nyquist footer
        foot_y = plot.bottom() + 48
        p.setPen(QPen(QColor(42, 46, 56), 1))
        p.drawLine(plot.left(), foot_y - 2, plot.right(), foot_y - 2)
        p.setPen(QColor(175, 182, 194))
        p.drawText(
            QRect(plot.left(), foot_y + 1, plot.width() // 2, 18),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            f"Sample Rate: {self._sample_rate} Hz",
        )
        p.drawText(
            QRect(plot.left() + plot.width() // 2, foot_y + 1, plot.width() // 2, 18),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"Nyquist: {self._nyquist_hz / 1000.0:.1f} kHz",
        )

        # Detected Cutoff Reference Line
        if 1000.0 < self._cutoff_hz < self._nyquist_hz * 0.97:
            cy = self._hz_to_y(self._cutoff_hz, plot)
            cut_pen = QPen(QColor(0, 230, 180, 215), 1.5, Qt.PenStyle.DashLine)
            p.setPen(cut_pen)
            p.drawLine(plot.left(), int(cy), plot.right(), int(cy))
            tag = f"Cutoff {self._cutoff_hz / 1000.0:.1f} kHz"
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(tag) + 10
            box = QRect(plot.right() - tw - 6, max(plot.top() + 2, int(cy) - 18), tw, 16)
            p.fillRect(box, QColor(12, 16, 22, 210))
            p.setPen(QColor(0, 230, 180))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, tag)

        # Plot border
        p.setPen(QPen(QColor(55, 62, 74), 1))
        p.drawRect(plot)

        # Hover Crosshair & Live Readout
        if self._hover_pos is not None and plot.contains(int(self._hover_pos.x()), int(self._hover_pos.y())):
            hx = self._hover_pos.x()
            hy = self._hover_pos.y()
            p.setPen(QPen(QColor(255, 255, 255, 145), 1, Qt.PenStyle.DashLine))
            p.drawLine(int(hx), plot.top(), int(hx), plot.bottom())
            p.drawLine(plot.left(), int(hy), plot.right(), int(hy))

            hz = self._y_to_hz(hy, plot)
            t_sec = ((hx - plot.left()) / max(1, plot.width())) * self._duration_sec
            m, s = divmod(max(0.0, t_sec), 60.0)
            readout = f"{int(m):02d}:{s:04.1f}  |  {hz / 1000.0:.2f} kHz"
            fm = p.fontMetrics()
            rw = fm.horizontalAdvance(readout) + 14
            rx = int(hx) + 10
            if rx + rw > plot.right():
                rx = int(hx) - rw - 10
            ry = max(plot.top() + 4, int(hy) - 24)
            tip_rect = QRect(rx, ry, rw, 20)
            p.fillRect(tip_rect, QColor(15, 18, 24, 230))
            p.setPen(QColor(110, 200, 255))
            p.drawRect(tip_rect)
            p.setPen(QColor(240, 245, 255))
            p.drawText(tip_rect, Qt.AlignmentFlag.AlignCenter, readout)

        p.end()


# ---------------------------------------------------------------------------
# Instant Frequency Curve (PSD) Widget (Pure Qt QPainter)
# ---------------------------------------------------------------------------


class SpectrumCurveWidget(QWidget):
    """Instant Power Spectral Density (Peak-Hold + Average dB vs kHz) plot."""

    MARGIN_L = 52
    MARGIN_R = 16
    MARGIN_T = 18
    MARGIN_B = 26

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._freqs: tuple[float, ...] = ()
        self._avg_db: tuple[float, ...] = ()
        self._peak_db: tuple[float, ...] = ()
        self._nyquist_hz: float = 22050.0
        self._cutoff_hz: float = 0.0
        self._shelf_drop_db: float = 0.0
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setMinimumHeight(180)

    def set_result(self, res: Optional[AudioQualityResult]) -> None:
        if res is None or not res.psd_freqs_hz:
            self._freqs = ()
            self._avg_db = ()
            self._peak_db = ()
            self._nyquist_hz = 22050.0
            self._cutoff_hz = 0.0
            self._shelf_drop_db = 0.0
        else:
            self._freqs = res.psd_freqs_hz
            self._avg_db = res.psd_avg_db
            self._peak_db = res.psd_peak_db
            self._nyquist_hz = max(4000.0, res.nyquist_hz)
            self._cutoff_hz = res.cutoff_hz
            self._shelf_drop_db = res.shelf_drop_db
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        p.fillRect(self.rect(), QColor(18, 20, 24))
        plot = QRect(
            self.MARGIN_L,
            self.MARGIN_T,
            max(10, self.width() - self.MARGIN_L - self.MARGIN_R),
            max(10, self.height() - self.MARGIN_T - self.MARGIN_B),
        )
        p.fillRect(plot, QColor(12, 14, 18))

        if not self._freqs:
            p.setPen(QColor(150, 160, 175))
            p.drawText(plot, Qt.AlignmentFlag.AlignCenter, "Select a scanned track to view its frequency curve")
            p.end()
            return

        db_min, db_max = -120.0, 0.0
        font = QFont(self.font())
        font.setPointSize(max(8, font.pointSize() - 1))
        p.setFont(font)

        def _fx(hz: float) -> float:
            return plot.left() + (max(0.0, min(self._nyquist_hz, hz)) / self._nyquist_hz) * plot.width()

        def _dy(db: float) -> float:
            clamped = max(db_min, min(db_max, db))
            return plot.bottom() - ((clamped - db_min) / (db_max - db_min)) * plot.height()

        # Horizontal dB grid
        grid_pen = QPen(QColor(255, 255, 255, 28), 1, Qt.PenStyle.DotLine)
        text_pen = QPen(QColor(180, 188, 200))
        for db in (0, -20, -40, -60, -80, -100, -120):
            y = _dy(float(db))
            p.setPen(grid_pen)
            p.drawLine(plot.left(), int(y), plot.right(), int(y))
            p.setPen(text_pen)
            p.drawText(
                QRect(2, int(y) - 8, self.MARGIN_L - 6, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"{db} dB",
            )

        # Vertical kHz grid
        nyq_khz = self._nyquist_hz / 1000.0
        step_khz = 2 if nyq_khz <= 25 else (4 if nyq_khz <= 50 else 10)
        khz = 0
        while khz <= int(nyq_khz):
            x = _fx(khz * 1000.0)
            p.setPen(grid_pen)
            p.drawLine(int(x), plot.top(), int(x), plot.bottom())
            p.setPen(text_pen)
            p.drawText(
                QRect(int(x) - 18, plot.bottom() + 4, 36, 18),
                Qt.AlignmentFlag.AlignCenter,
                f"{khz}k",
            )
            khz += step_khz

        # Peak-Hold 95th-percentile curve + soft fill
        peak_path = QPainterPath()
        fill_path = QPainterPath()
        for i, (f_hz, db) in enumerate(zip(self._freqs, self._peak_db)):
            pt = QPointF(_fx(f_hz), _dy(db))
            if i == 0:
                peak_path.moveTo(pt)
                fill_path.moveTo(QPointF(pt.x(), plot.bottom()))
                fill_path.lineTo(pt)
            else:
                peak_path.lineTo(pt)
                fill_path.lineTo(pt)
        fill_path.lineTo(QPointF(_fx(self._freqs[-1]), plot.bottom()))
        fill_path.closeSubpath()

        p.fillPath(fill_path, QBrush(QColor(255, 138, 0, 42)))
        p.setPen(QPen(QColor(255, 167, 38), 1.8))
        p.drawPath(peak_path)

        # Average PSD curve
        avg_path = QPainterPath()
        for i, (f_hz, db) in enumerate(zip(self._freqs, self._avg_db)):
            pt = QPointF(_fx(f_hz), _dy(db))
            if i == 0:
                avg_path.moveTo(pt)
            else:
                avg_path.lineTo(pt)
        p.setPen(QPen(QColor(66, 165, 245), 1.5))
        p.drawPath(avg_path)

        # Cutoff vertical marker
        if 1000.0 < self._cutoff_hz < self._nyquist_hz * 0.985:
            cx = _fx(self._cutoff_hz)
            p.setPen(QPen(QColor(0, 230, 180, 220), 1.5, Qt.PenStyle.DashLine))
            p.drawLine(int(cx), plot.top(), int(cx), plot.bottom())
            lbl = f"Cutoff {self._cutoff_hz / 1000.0:.1f} kHz (drop {self._shelf_drop_db:.0f} dB)"
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(lbl) + 12
            rx = min(plot.right() - tw - 4, max(plot.left() + 4, int(cx) - tw // 2))
            box = QRect(rx, plot.top() + 4, tw, 18)
            p.fillRect(box, QColor(12, 16, 22, 210))
            p.setPen(QColor(0, 230, 180))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, lbl)

        # Legend
        leg_x = plot.left() + 8
        leg_y = plot.top() + 6
        p.fillRect(QRect(leg_x, leg_y, 215, 18), QColor(15, 18, 24, 195))
        p.setPen(QColor(255, 167, 38))
        p.drawText(QRect(leg_x + 6, leg_y, 105, 18), Qt.AlignmentFlag.AlignVCenter, "— 95% Peak")
        p.setPen(QColor(66, 165, 245))
        p.drawText(QRect(leg_x + 108, leg_y, 105, 18), Qt.AlignmentFlag.AlignVCenter, "— Average")

        p.setPen(QPen(QColor(70, 78, 92), 1))
        p.drawRect(plot)
        p.end()


# ---------------------------------------------------------------------------
# Full-Screen / Resizable Spectrogram Zoom Dialog
# ---------------------------------------------------------------------------


class SpectrogramZoomDialog(QDialog):
    """Pop-out resizable spectrogram viewer with save-to-PNG support."""

    def __init__(
        self,
        title: str,
        pixmap: QPixmap,
        nyquist_hz: float,
        cutoff_hz: float,
        duration_sec: float,
        freq_scale: str,
        colormap: str = "intensity",
        sample_rate: int = 0,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"Spectrogram — {title}")
        self.resize(1120, 640)
        self._pixmap = pixmap
        self._title = title

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)

        self._spec = SpectrogramWidget(allow_zoom_click=False, allow_seek=False, allow_save=False, parent=self)
        self._spec.set_spectrogram(
            pixmap, nyquist_hz, cutoff_hz, duration_sec, freq_scale, colormap, sample_rate
        )
        lay.addWidget(self._spec, 1)

        btn_row = QHBoxLayout()
        hint = QLabel("Hover anywhere over the spectrogram to read exact time and frequency (kHz).")
        hint.setStyleSheet("color: gray; font-size: 11px;")
        btn_row.addWidget(hint)
        btn_row.addStretch()

        save_btn = QPushButton("Save PNG...")
        save_btn.setAutoDefault(False)
        save_btn.setDefault(False)
        save_btn.clicked.connect(self._save_png)
        btn_row.addWidget(save_btn)

        close_btn = QPushButton("Close")
        close_btn.setAutoDefault(False)
        close_btn.setDefault(False)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

    def _save_png(self) -> None:
        safe = "".join(c if c.isalnum() or c in " -_()" else "_" for c in self._title).strip() or "spectrogram"
        out, _ = QFileDialog.getSaveFileName(
            self, "Save Spectrogram PNG", f"{safe}_spectrogram.png", "PNG Images (*.png)"
        )
        if out:
            self._pixmap.save(out, "PNG")


# ---------------------------------------------------------------------------
# Main Audio Quality Check Dialog
# ---------------------------------------------------------------------------


class AudioQualityDialog(QDialog):
    """Audiophile-grade batch Audio Quality Check + Spectrogram & Diagnostics Inspector."""

    tracks_trashed = pyqtSignal(list, list, bool, list)  # paths, pairs, prune, roots
    isolate_requested = pyqtSignal(list)  # list[str] abs_paths
    add_to_crate_requested = pyqtSignal(list)  # list[Track]

    COL_CHECK = 0
    COL_VERDICT = 1
    COL_TRACK = 2
    COL_SPEC = 3
    COL_CUTOFF = 4
    COL_BITS = 5
    COL_DR = 6
    COL_TP = 7
    COL_LUFS = 8
    COL_INTEGRITY = 9
    COL_NOTES = 10

    HEADERS = [
        "",
        "Verdict",
        "Track / Artist",
        "Format / Spec",
        "Cutoff",
        "Eff. Bits",
        "DR",
        "True Peak",
        "LUFS",
        "Integrity",
        "Notes",
    ]

    def __init__(
        self,
        selected_tracks: list[Track],
        filtered_tracks: list[Track],
        all_tracks: list[Track],
        settings: QSettings,
        library_root: Optional[Path] = None,
        play_track_cb: Optional[Callable[[Track], None]] = None,
        stop_player_cb: Optional[Callable[[], None]] = None,
        release_player_cb: Optional[Callable[[set[str]], None]] = None,
        player_bar: Optional[PreviewPlayerBar] = None,
        auto_start: Optional[bool] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Audio Quality Check & Spectrogram Analyzer")
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        self.resize(1220, 790)

        self._selected_tracks = list(selected_tracks)
        self._filtered_tracks = list(filtered_tracks)
        self._all_tracks = list(all_tracks)
        self._track_by_path: dict[str, Track] = {t.abs_path: t for t in all_tracks}
        for t in selected_tracks:
            self._track_by_path.setdefault(t.abs_path, t)

        self._settings = settings
        self._library_root = library_root
        self._play_track_cb = play_track_cb
        self._stop_player_cb = stop_player_cb
        self._release_player_cb = release_player_cb
        self._player_bar = player_bar

        self._results: list[AudioQualityResult] = []
        self._results_by_path: dict[str, AudioQualityResult] = {}
        self._checked_paths: set[str] = set()
        self._trashed_paths: set[str] = set()
        self._active_filter: str = "all"
        self._scan_active: bool = False
        self._worker: Optional[QualityScanWorker] = None
        self._spec_workers: list[SpectrogramWorker] = []
        self._trash_worker: Optional[TrashWorker] = None
        self._spec_cache: dict[tuple[str, str, str, str], tuple[QPixmap, float]] = {}
        self._active_channel: str = "combined"
        self._current_result: Optional[AudioQualityResult] = None
        self._populating_table: bool = False
        self._initial_focus_applied: bool = False

        self._engines = detect_quality_engines()

        self._build_ui()
        self._restore_geometry()
        self._populate_scope_tracks()
        self.start_btn.setFocus(Qt.FocusReason.TabFocusReason)

        self._auto_start_timer = None
        should_auto = (
            bool(auto_start)
            if auto_start is not None
            else bool(self.auto_start_cb.isChecked())
        )
        if should_auto and self._engines["ffmpeg"]:
            # Start automatically on next event loop tick so dialog renders immediately
            from PyQt6.QtCore import QTimer
            self._auto_start_timer = QTimer(self)
            self._auto_start_timer.setSingleShot(True)
            self._auto_start_timer.timeout.connect(self._start_scan)
            self._auto_start_timer.start(40)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _mk_btn(self, text: str, tooltip: str = "") -> QPushButton:
        btn = QPushButton(text)
        btn.setAutoDefault(False)
        btn.setDefault(False)
        if tooltip:
            btn.setToolTip(tooltip)
        return btn

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        # --- Row 1: Controls & Scan Bar ---
        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        top_row.addWidget(QLabel("Scope:"))
        self.scope_combo = QComboBox()
        if self._selected_tracks:
            self.scope_combo.addItem(f"Selected Tracks ({len(self._selected_tracks)})", "selected")
        if self._filtered_tracks and len(self._filtered_tracks) != len(self._all_tracks):
            self.scope_combo.addItem(f"Filtered View ({len(self._filtered_tracks)})", "filtered")
        self.scope_combo.addItem(f"Entire Library ({len(self._all_tracks)})", "all")
        self.scope_combo.currentIndexChanged.connect(self._on_scope_changed)
        top_row.addWidget(self.scope_combo)

        top_row.addWidget(QLabel("Mode:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Full Audiophile Audit", "full")
        self.mode_combo.addItem("Fast Audit (Spectral + Bits)", "fast")
        self.mode_combo.setToolTip(
            "Full Audiophile Audit: Spectral Cutoff + True Bit-Depth + DR/LUFS/True Peak/Clipping + Integrity.\n"
            "Fast Audit: Spectral Cutoff + True Bit-Depth only."
        )
        saved_mode = str(self._settings.value("quality/scan_mode", "full"))
        idx_m = self.mode_combo.findData(saved_mode)
        if idx_m >= 0:
            self.mode_combo.setCurrentIndex(idx_m)
        top_row.addWidget(self.mode_combo)

        self.start_btn = self._mk_btn("Start Audit", "Run audio quality analysis")
        self.start_btn.setIcon(ui_icon("media-playback-start", QStyle.StandardPixmap.SP_MediaPlay))
        self.start_btn.clicked.connect(self._toggle_scan)
        top_row.addWidget(self.start_btn)

        # Inline Progress Bar + Elided Status Label right beside Start Audit
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(16)
        self.progress_bar.setFixedWidth(120)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        top_row.addWidget(self.progress_bar)

        self.status_lbl = ElidedLabel(
            "Ready — spectral, bit-depth, DR/LUFS & integrity check."
            if self._engines["ffmpeg"]
            else "ffmpeg not found on PATH."
        )
        self.status_lbl.setStyleSheet("color: gray; font-size: 11px;")
        top_row.addWidget(self.status_lbl, 1)

        # Subtle italic disclaimer in top-right space
        disclaimer_lbl = QLabel("No automated analysis is 100% certain or can certify the original master.")
        disclaimer_lbl.setStyleSheet("color: gray; font-size: 10px; font-style: italic;")
        top_row.addWidget(disclaimer_lbl)

        # Engine status badge
        eng_parts = []
        eng_parts.append("ffmpeg ✓" if self._engines["ffmpeg"] else "ffmpeg ✗")
        eng_parts.append("flac MD5 ✓" if self._engines["flac"] else "flac MD5 (ffmpeg)")
        eng_lbl = QLabel(" · ".join(eng_parts))
        eng_lbl.setStyleSheet(
            "color: #4caf50; font-size: 11px;" if self._engines["ffmpeg"] else "color: #e53935; font-weight: bold;"
        )
        top_row.addWidget(eng_lbl)
        root.addLayout(top_row)

        # --- Main Non-Collapsible Horizontal Splitter ---
        # Left: Filter Chips + Search -> Compact Results Table (top) + Tall Spectrogram/PSD (bottom)
        # Right: Full-Height Top-to-Bottom Audio Quality Analysis Sidebar
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setChildrenCollapsible(False)

        left_col = QWidget()
        left_col_lay = QVBoxLayout(left_col)
        left_col_lay.setContentsMargins(0, 0, 0, 0)
        left_col_lay.setSpacing(6)

        # Verdict Filter Chips + Search (aligned cleanly above the Results Table)
        filter_row = QHBoxLayout()
        filter_row.setSpacing(5)
        self._filter_btns: dict[str, QPushButton] = {}
        for key, label in [
            ("all", "All (0)"),
            ("problems", "All Issues (0)"),
            ("fake", "Fake / Transcode (0)"),
            ("corrupt", "Corrupt (0)"),
            ("mastering", "Clipped / Low DR (0)"),
            ("clean", "Clean (0)"),
        ]:
            b = self._mk_btn(label)
            b.setCheckable(True)
            b.setChecked(key == "all")
            b.clicked.connect(lambda checked=False, k=key: self._set_filter(k))
            self._filter_btns[key] = b
            filter_row.addWidget(b)

        filter_row.addSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter results...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(160)
        self.search_edit.setMaximumWidth(220)
        self.search_edit.textChanged.connect(self._rebuild_table)
        filter_row.addWidget(self.search_edit)

        filter_row.addSpacing(6)
        self.auto_start_cb = QCheckBox("Auto-start")
        self.auto_start_cb.setToolTip("Automatically start auditing when opening Audio Quality Check")
        self.auto_start_cb.setChecked(
            bool(self._settings.value("quality/auto_start", False, type=bool))
        )
        self.auto_start_cb.toggled.connect(
            lambda checked: self._settings.setValue("quality/auto_start", bool(checked))
        )
        filter_row.addWidget(self.auto_start_cb)
        filter_row.addStretch()
        left_col_lay.addLayout(filter_row)

        self.left_splitter = QSplitter(Qt.Orientation.Vertical)
        self.left_splitter.setChildrenCollapsible(False)

        # LEFT-TOP: Compact Results Table
        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(25)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_table_context_menu)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.itemDoubleClicked.connect(self._on_row_double_clicked)

        hdr = self.table.horizontalHeader()
        hdr.setStretchLastSection(True)
        hdr.setSectionResizeMode(self.COL_CHECK, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(self.COL_CHECK, 28)
        self.table.setColumnWidth(self.COL_VERDICT, 122)
        self.table.setColumnWidth(self.COL_TRACK, 200)
        self.table.setColumnWidth(self.COL_SPEC, 120)
        self.table.setColumnWidth(self.COL_CUTOFF, 72)
        self.table.setColumnWidth(self.COL_BITS, 98)
        self.table.setColumnWidth(self.COL_DR, 50)
        self.table.setColumnWidth(self.COL_TP, 76)
        self.table.setColumnWidth(self.COL_LUFS, 62)
        self.table.setColumnWidth(self.COL_INTEGRITY, 82)
        self.left_splitter.addWidget(self.table)

        # LEFT-BOTTOM: Spectrogram & Frequency Curve Tabs
        self.vis_tabs = QTabWidget()
        spec_tab = QWidget()
        spec_lay = QVBoxLayout(spec_tab)
        spec_lay.setContentsMargins(4, 4, 4, 4)
        spec_lay.setSpacing(4)

        spec_ctrl = QHBoxLayout()
        spec_ctrl.setSpacing(5)

        # Channel switcher pills (Both (L+R) | Ch 1 | Ch 2)
        self._ch_btns: dict[str, QPushButton] = {}
        for ch_key, ch_lbl in [("combined", "Both (L+R)"), ("ch1", "Ch 1"), ("ch2", "Ch 2")]:
            cb = self._mk_btn(ch_lbl, f"View {ch_lbl} spectrogram")
            cb.setCheckable(True)
            cb.setChecked(ch_key == "combined")
            cb.setFixedHeight(24)
            cb.clicked.connect(lambda checked=False, ck=ch_key: self._set_channel(ck))
            self._ch_btns[ch_key] = cb
            spec_ctrl.addWidget(cb)

        spec_ctrl.addSpacing(8)
        spec_ctrl.addWidget(QLabel("Palette:"))
        self.cmap_combo = QComboBox()
        for lbl, val in COLORMAPS:
            self.cmap_combo.addItem(lbl, val)
        saved_cmap = str(self._settings.value("quality/colormap_v3", "magma"))
        ci = self.cmap_combo.findData(saved_cmap)
        if ci >= 0:
            self.cmap_combo.setCurrentIndex(ci)
        self.cmap_combo.currentIndexChanged.connect(self._on_spec_options_changed)
        spec_ctrl.addWidget(self.cmap_combo)

        self.fscale_combo = QComboBox()
        self.fscale_combo.addItem("Linear kHz", "lin")
        self.fscale_combo.addItem("Log kHz", "log")
        self.fscale_combo.currentIndexChanged.connect(self._on_spec_options_changed)
        spec_ctrl.addWidget(self.fscale_combo)

        spec_ctrl.addStretch()

        self.zoom_spec_btn = self._mk_btn("Zoom", "Open full-size interactive spectrogram")
        self.zoom_spec_btn.setEnabled(False)
        self.zoom_spec_btn.clicked.connect(self._open_zoom_spectrogram)
        spec_ctrl.addWidget(self.zoom_spec_btn)

        self.save_spec_btn = self._mk_btn("Save PNG", "Save spectrogram image to PNG")
        self.save_spec_btn.setEnabled(False)
        self.save_spec_btn.clicked.connect(self._save_spectrogram_png)
        spec_ctrl.addWidget(self.save_spec_btn)

        spec_lay.addLayout(spec_ctrl)

        self.spec_widget = SpectrogramWidget(allow_zoom_click=True, parent=spec_tab)
        self.spec_widget.clicked_zoom.connect(self._open_zoom_spectrogram)
        self.spec_widget.seek_requested.connect(self._seek_spectrogram_ms)
        self.spec_widget.save_requested.connect(self._save_spectrogram_png)
        spec_lay.addWidget(self.spec_widget, 1)
        self.vis_tabs.addTab(spec_tab, "Spectrogram")

        # Tab 2: Frequency Curve (PSD)
        psd_tab = QWidget()
        psd_lay = QVBoxLayout(psd_tab)
        psd_lay.setContentsMargins(4, 4, 4, 4)
        self.psd_widget = SpectrumCurveWidget(parent=psd_tab)
        psd_lay.addWidget(self.psd_widget, 1)
        self.vis_tabs.addTab(psd_tab, "Frequency Curve (PSD)")

        self.left_splitter.addWidget(self.vis_tabs)
        self.left_splitter.setSizes([210, 460])
        left_col_lay.addWidget(self.left_splitter, 1)
        self.main_splitter.addWidget(left_col)

        # RIGHT: Full-Height Top-to-Bottom Audio Quality Analysis Sidebar
        diag_frame = QFrame()
        diag_frame.setFrameShape(QFrame.Shape.StyledPanel)
        diag_frame.setMinimumWidth(330)
        diag_outer = QVBoxLayout(diag_frame)
        diag_outer.setContentsMargins(10, 8, 10, 8)
        diag_outer.setSpacing(6)

        # Fixed Top Header (Title + Play Preview + Verdict)
        diag_hdr = QHBoxLayout()
        self.diag_title_lbl = ElidedLabel("Audio Quality Analysis")
        self.diag_title_lbl.setStyleSheet("font-weight: bold; font-size: 13px;")
        diag_hdr.addWidget(self.diag_title_lbl, 1)

        self.play_btn = self._mk_btn("Play", "Play / Stop selected track (Space / Shift+Space)")
        self.play_btn.setIcon(ui_icon("media-playback-start", QStyle.StandardPixmap.SP_MediaPlay))
        self.play_btn.setEnabled(False)
        self.play_btn.clicked.connect(self._toggle_play_stop_selected)
        diag_hdr.addWidget(self.play_btn)
        diag_outer.addLayout(diag_hdr)

        self.diag_verdict_lbl = QLabel("—")
        self.diag_verdict_lbl.setWordWrap(True)
        self.diag_verdict_lbl.setTextFormat(Qt.TextFormat.RichText)
        diag_outer.addWidget(self.diag_verdict_lbl)

        hdr_sep = QFrame()
        hdr_sep.setFrameShape(QFrame.Shape.HLine)
        diag_outer.addWidget(hdr_sep)

        # Scrollable Diagnostics Body (never vertically squished!)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.diag_scroll = scroll
        scroll_body = QWidget()
        body_lay = QVBoxLayout(scroll_body)
        body_lay.setContentsMargins(0, 2, 4, 4)
        body_lay.setSpacing(6)

        self._metric_vals: dict[str, QLabel] = {}

        def _add_section(title: str, rows: list[tuple[str, str]]) -> None:
            sec_lbl = QLabel(title)
            sec_lbl.setStyleSheet("font-weight: 700; font-size: 11px; color: gray; text-transform: uppercase;")
            body_lay.addWidget(sec_lbl)
            grid = QGridLayout()
            grid.setHorizontalSpacing(10)
            grid.setVerticalSpacing(4)
            for ri, (k, lbl_txt) in enumerate(rows):
                kl = QLabel(lbl_txt)
                kl.setStyleSheet("color: gray; font-size: 11px;")
                kl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
                vl = QLabel("—")
                vl.setStyleSheet("font-size: 11px; font-weight: 600;")
                vl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                vl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                grid.addWidget(kl, ri, 0)
                grid.addWidget(vl, ri, 1)
                self._metric_vals[k] = vl
            grid.setColumnStretch(1, 1)
            body_lay.addLayout(grid)

        _add_section(
            "Stream & File Specs",
            [
                ("codec", "Codec / Format:"),
                ("sr", "Sample Rate / Nyquist:"),
                ("bits", "Bit Depth / Effective:"),
                ("bitrate", "Bitrate / Channels:"),
                ("dur_size", "Duration / File Size:"),
            ],
        )

        sep1 = QFrame()
        sep1.setFrameShape(QFrame.Shape.HLine)
        body_lay.addWidget(sep1)

        _add_section(
            "Mastering & Signal",
            [
                ("cutoff", "Spectral Cutoff:"),
                ("lossy_pat", "Lossy Pattern:"),
                ("dr", "Dynamic Range:"),
                ("rms_lufs", "RMS / Loudness:"),
                ("tp", "True / Sample Peak:"),
                ("clip", "Clipping / DC Offset:"),
                ("phase", "Phase / L-R Balance:"),
                ("integrity", "Integrity Check:"),
                ("md5", "FLAC MD5:"),
            ],
        )

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.HLine)
        body_lay.addWidget(sep2)

        _add_section(
            "Per-Channel Stats",
            [
                ("ch1", "Ch 1 (L):"),
                ("ch2", "Ch 2 (R):"),
            ],
        )

        sep3 = QFrame()
        sep3.setFrameShape(QFrame.Shape.HLine)
        body_lay.addWidget(sep3)

        notes_hdr = QLabel("Verdict Breakdown")
        notes_hdr.setStyleSheet("font-weight: 700; font-size: 11px; color: gray; text-transform: uppercase;")
        body_lay.addWidget(notes_hdr)

        self.diag_details_lbl = QLabel("Select a track from the table to inspect its audiophile breakdown.")
        self.diag_details_lbl.setWordWrap(True)
        self.diag_details_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.diag_details_lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.diag_details_lbl.setStyleSheet("font-size: 11px;")
        body_lay.addWidget(self.diag_details_lbl)

        self.null_test_btn = self._mk_btn(
            "Compare with Another File (Null Test)...",
            "Align another version of this track and subtract (A - B) to inspect exact differences",
        )
        self.null_test_btn.setEnabled(False)
        self.null_test_btn.clicked.connect(self._open_null_test_dialog)
        body_lay.addWidget(self.null_test_btn)
        body_lay.addStretch(1)

        scroll.setWidget(scroll_body)
        diag_outer.addWidget(scroll, 1)

        self.main_splitter.addWidget(diag_frame)
        self.main_splitter.setSizes([830, 370])
        root.addWidget(self.main_splitter, 1)

        # --- Bottom Action Bar ---
        bot = QHBoxLayout()
        bot.setSpacing(6)

        self.check_probs_btn = self._mk_btn("Check Issues", "Check all tracks flagged with quality/integrity issues")
        self.check_probs_btn.clicked.connect(self._check_all_problems)
        bot.addWidget(self.check_probs_btn)

        self.uncheck_all_btn = self._mk_btn("Uncheck All")
        self.uncheck_all_btn.clicked.connect(self._uncheck_all)
        bot.addWidget(self.uncheck_all_btn)

        bot.addStretch()

        self.isolate_btn = self._mk_btn("Isolate Checked", "Show only checked tracks in Riffle's main table")
        self.isolate_btn.setEnabled(False)
        self.isolate_btn.clicked.connect(self._isolate_checked)
        bot.addWidget(self.isolate_btn)

        self.crate_btn = self._mk_btn("Add Checked to Crate", "Send checked tracks to The Crate")
        self.crate_btn.setEnabled(False)
        self.crate_btn.clicked.connect(self._add_checked_to_crate)
        bot.addWidget(self.crate_btn)

        self.trash_btn = self._mk_btn("Move Checked to Trash...", "Move checked tracks to OS System Trash (Undoable)")
        self.trash_btn.setIcon(ui_icon("user-trash", QStyle.StandardPixmap.SP_TrashIcon))
        self.trash_btn.setEnabled(False)
        self.trash_btn.clicked.connect(self._trash_checked)
        bot.addWidget(self.trash_btn)

        self.export_btn = self._mk_btn("Export Report...", "Export quality audit results to CSV or HTML")
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self._export_report)
        bot.addWidget(self.export_btn)

        close_btn = self._mk_btn("Close")
        close_btn.clicked.connect(self.close)
        bot.addWidget(close_btn)
        root.addLayout(bot)

        # Full media transport shortcuts inside Audio Quality Check
        space_sc = QShortcut(QKeySequence(Qt.Key.Key_Space), self)
        space_sc.activated.connect(self._on_space_pressed)

        stop_sc = QShortcut(QKeySequence("Shift+Space"), self)
        stop_sc.activated.connect(self._stop_preview)

        seek_back_2 = QShortcut(QKeySequence("Ctrl+Left"), self)
        seek_back_2.activated.connect(lambda: self._seek_rel(-2000))
        seek_fwd_2 = QShortcut(QKeySequence("Ctrl+Right"), self)
        seek_fwd_2.activated.connect(lambda: self._seek_rel(2000))

        seek_back_5 = QShortcut(QKeySequence("Ctrl+Shift+Left"), self)
        seek_back_5.activated.connect(lambda: self._seek_rel(-5000))
        seek_fwd_5 = QShortcut(QKeySequence("Ctrl+Shift+Right"), self)
        seek_fwd_5.activated.connect(lambda: self._seek_rel(5000))

        self._search_conflicting_shortcuts = [
            space_sc,
            stop_sc,
            seek_back_2,
            seek_fwd_2,
            seek_back_5,
            seek_fwd_5,
        ]
        self.search_edit.installEventFilter(self)

        vol_up = QShortcut(QKeySequence("Ctrl+Up"), self)
        vol_up.activated.connect(lambda: self._adjust_vol(5))
        vol_dn = QShortcut(QKeySequence("Ctrl+Down"), self)
        vol_dn.activated.connect(lambda: self._adjust_vol(-5))

        prev_tr = QShortcut(QKeySequence("Alt+Left"), self)
        prev_tr.activated.connect(lambda: self._step_table_row(-1))
        next_tr = QShortcut(QKeySequence("Alt+Right"), self)
        next_tr.activated.connect(lambda: self._step_table_row(1))

        # Keep Play/Stop button synced with PreviewPlayerBar state
        from PyQt6.QtCore import QTimer
        self._play_sync_timer = QTimer(self)
        self._play_sync_timer.setInterval(350)
        self._play_sync_timer.timeout.connect(self._sync_play_button_state)
        self._play_sync_timer.start()

    def _restore_geometry(self) -> None:
        geom = self._settings.value("quality/geometry")
        if geom is not None:
            self.restoreGeometry(geom)
        msplit = self._settings.value("quality/main_splitter_v2")
        if msplit is not None:
            self.main_splitter.restoreState(msplit)
        lsplit = self._settings.value("quality/left_splitter_v2")
        if lsplit is not None:
            self.left_splitter.restoreState(lsplit)

    def _focus_start_button(self) -> None:
        self.start_btn.setFocus(Qt.FocusReason.TabFocusReason)
        self.setAttribute(Qt.WidgetAttribute.WA_KeyboardFocusChange, True)
        self.start_btn.update()

    def event(self, event: QEvent) -> bool:
        res = super().event(event)
        if event.type() == QEvent.Type.WindowActivate and not self._initial_focus_applied:
            self._initial_focus_applied = True
            self._focus_start_button()
        return res

    def eventFilter(self, obj, event):
        if obj is getattr(self, "search_edit", None):
            et = event.type()
            if et == QEvent.Type.FocusIn:
                for sc in getattr(self, "_search_conflicting_shortcuts", ()):
                    sc.setEnabled(False)
            elif et == QEvent.Type.FocusOut:
                for sc in getattr(self, "_search_conflicting_shortcuts", ()):
                    sc.setEnabled(True)
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and self.start_btn.hasFocus()
            and self.start_btn.isEnabled()
        ):
            self.start_btn.click()
            event.accept()
            return
        super().keyPressEvent(event)

    def _cleanup_on_close(self) -> None:
        if getattr(self, "_closed_cleaned", False):
            return
        self._closed_cleaned = True
        if getattr(self, "_auto_start_timer", None) is not None:
            self._auto_start_timer.stop()
        self._play_sync_timer.stop()
        self._settings.setValue("quality/geometry", self.saveGeometry())
        self._settings.setValue("quality/main_splitter_v2", self.main_splitter.saveState())
        self._settings.setValue("quality/left_splitter_v2", self.left_splitter.saveState())
        self._settings.setValue("quality/scan_mode", self.mode_combo.currentData())
        self._settings.setValue("quality/colormap_v3", self.cmap_combo.currentData())
        if self._worker is not None:
            w = self._worker
            self._worker = None
            cleanup_qthread(
                w,
                signals=(w.progress, w.track_stage, w.result_ready, w.finished_all),
                timeout_ms=1500,
                cancel_fn=w.cancel,
            )
        for idx, sw in enumerate(list(self._spec_workers)):
            cleanup_qthread(
                sw,
                signals=(sw.finished_image, sw.finished),
                timeout_ms=600 if idx == 0 else 100,
            )
        self._spec_workers.clear()
        if self._trash_worker is not None:
            tw = self._trash_worker
            self._trash_worker = None
            cleanup_qthread(
                tw,
                signals=(tw.finished_trash,),
                timeout_ms=2000,
                cancel_fn=tw.cancel,
            )

    def done(self, result: int) -> None:
        self._cleanup_on_close()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._cleanup_on_close()
        super().closeEvent(event)

    # ------------------------------------------------------------------
    # Scanning Workflow
    # ------------------------------------------------------------------

    def _target_tracks(self) -> list[Track]:
        scope = self.scope_combo.currentData()
        if scope == "selected":
            return list(self._selected_tracks)
        if scope == "filtered":
            return list(self._filtered_tracks)
        return list(self._all_tracks)

    def _on_scope_changed(self) -> None:
        if not self._scan_active:
            self._populate_scope_tracks()

    def _populate_scope_tracks(self) -> None:
        """Pre-populate the top list with tracks in the active scope before scanning."""
        tracks = [t for t in self._target_tracks() if t.abs_path not in self._trashed_paths]
        self._results.clear()
        self._results_by_path.clear()
        self._checked_paths.clear()
        self._current_result = None
        self.table.setSortingEnabled(False)
        self._populating_table = True
        self.table.setRowCount(0)
        for tr in tracks:
            self._append_queued_row(tr, initial_label="Ready")
        self._populating_table = False
        self.table.setSortingEnabled(True)
        self.spec_widget.set_empty("Click 'Start Audit' to analyze tracks.")
        self.psd_widget.set_result(None)
        self._update_diagnostics(None)
        self.zoom_spec_btn.setEnabled(False)
        self.save_spec_btn.setEnabled(False)
        self.null_test_btn.setEnabled(False)
        self._update_filter_counts()
        self._update_action_buttons()
        self._sync_play_button_state()

    def _toggle_scan(self) -> None:
        if self._scan_active:
            if self._worker is not None:
                self._worker.cancel()
                self.status_lbl.setText("Stopping scan...")
                self.start_btn.setEnabled(False)
            return
        self._start_scan()

    def _start_scan(self) -> None:
        if (
            self._scan_active
            or getattr(self, "_closed_cleaned", False)
            or (self._worker is not None and self._worker.isRunning())
        ):
            return
        if not self._engines["ffmpeg"]:
            QMessageBox.warning(
                self,
                "ffmpeg Required",
                "Audio Quality Check requires ffmpeg on your system PATH.\n\n"
                "Install ffmpeg and relaunch the dialog.",
            )
            return

        tracks = [t for t in self._target_tracks() if t.abs_path not in self._trashed_paths]
        if not tracks:
            QMessageBox.information(self, "No Tracks", "There are no active tracks in the selected scope.")
            return

        self._results.clear()
        self._results_by_path.clear()
        self._checked_paths.clear()
        self._current_result = None
        # Reset filter to All so all queued tracks are visible immediately
        self._active_filter = "all"
        for k, btn in self._filter_btns.items():
            btn.setChecked(k == "all")

        # Pre-populate the table immediately with Queued rows (keep sorting off until scan completes)
        self._scan_tracks = list(tracks)
        self.table.setSortingEnabled(False)
        self._populating_table = True
        self.table.setRowCount(0)
        for tr in tracks:
            self._append_queued_row(tr)
        self._populating_table = False

        self.spec_widget.set_empty("Scanning audio files...")
        self.psd_widget.set_result(None)
        self._update_diagnostics(None)
        self.zoom_spec_btn.setEnabled(False)
        self.save_spec_btn.setEnabled(False)
        self.null_test_btn.setEnabled(False)
        self._update_filter_counts()
        self._update_action_buttons()

        mode = str(self.mode_combo.currentData() or "full")
        self._scan_active = True
        self.scope_combo.setEnabled(False)
        self.mode_combo.setEnabled(False)
        self.start_btn.setText("Stop Audit")
        self.start_btn.setIcon(ui_icon("process-stop", QStyle.StandardPixmap.SP_MediaStop))
        self.progress_bar.setRange(0, len(tracks))
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.status_lbl.setText(f"Analyzing 0 / {len(tracks)} track(s)...")

        self._worker = QualityScanWorker(tracks, scan_mode=mode, parent=self)
        self._worker.progress.connect(self._on_scan_progress)
        self._worker.track_stage.connect(self._on_track_stage)
        self._worker.result_ready.connect(self._on_result_ready)
        self._worker.finished_all.connect(self._on_scan_finished)
        self._worker.start()

    def _find_row_by_path(self, abs_path: str) -> int:
        for r in range(self.table.rowCount()):
            it = self.table.item(r, self.COL_CHECK)
            if it is not None and it.data(Qt.ItemDataRole.UserRole) == abs_path:
                return r
        return -1

    def _append_queued_row(self, tr: Track, initial_label: str = "Queued") -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)

        chk_item = QTableWidgetItem()
        chk_item.setFlags(
            Qt.ItemFlag.ItemIsEnabled
            | Qt.ItemFlag.ItemIsSelectable
            | Qt.ItemFlag.ItemIsUserCheckable
        )
        chk_item.setCheckState(Qt.CheckState.Unchecked)
        chk_item.setData(Qt.ItemDataRole.UserRole, tr.abs_path)
        self.table.setItem(row, self.COL_CHECK, chk_item)

        v_item = _SortableItem(initial_label)
        v_item.setData(Qt.ItemDataRole.UserRole, (-1, 0))
        v_item.setForeground(QBrush(QColor(135, 145, 160)))
        self.table.setItem(row, self.COL_VERDICT, v_item)

        title = tr.title or Path(tr.abs_path).stem
        artist = tr.artist or tr.album_artist
        tr_text = f"{title} — {artist}" if artist else title
        tr_item = _SortableItem(tr_text)
        tr_item.setData(Qt.ItemDataRole.UserRole, title.lower())
        tr_item.setToolTip(tr.abs_path)
        self.table.setItem(row, self.COL_TRACK, tr_item)

        sr_s = f"{tr.sample_rate / 1000.0:g}kHz" if tr.sample_rate else ""
        if tr.is_lossless and tr.bit_depth:
            spec_s = f"{tr.fmt} {tr.bit_depth}-bit/{sr_s}" if sr_s else f"{tr.fmt} {tr.bit_depth}-bit"
        elif not tr.is_lossless and tr.bitrate:
            spec_s = f"{tr.fmt} {tr.bitrate}k"
        else:
            spec_s = f"{tr.fmt} {sr_s}".strip()
        sp_item = _SortableItem(spec_s)
        sp_item.setData(Qt.ItemDataRole.UserRole, (1 if tr.is_lossless else 0, tr.sample_rate, tr.bit_depth))
        self.table.setItem(row, self.COL_SPEC, sp_item)

        for col in (
            self.COL_CUTOFF,
            self.COL_BITS,
            self.COL_DR,
            self.COL_TP,
            self.COL_LUFS,
            self.COL_INTEGRITY,
            self.COL_NOTES,
        ):
            dash = _SortableItem("—")
            dash.setForeground(QBrush(QColor(135, 145, 160)))
            self.table.setItem(row, col, dash)

    def _on_track_stage(self, abs_path: str, stage: str) -> None:
        row = self._find_row_by_path(abs_path)
        if row < 0:
            return
        v_item = self.table.item(row, self.COL_VERDICT)
        if v_item is not None:
            self._populating_table = True
            v_item.setText(stage)
            v_item.setBackground(QBrush(QColor(33, 150, 243, 35)))
            v_item.setForeground(QBrush(QColor(33, 150, 243)))
            self._populating_table = False

    def _on_scan_progress(self, done: int, total: int, label: str) -> None:
        self.progress_bar.setValue(done)
        self.status_lbl.setText(f"Analyzed {done} / {total} — {label}")

    def _on_result_ready(self, res: AudioQualityResult) -> None:
        self._results.append(res)
        self._results_by_path[res.abs_path] = res
        existing_row = self._find_row_by_path(res.abs_path)
        matches = self._matches_filter(res)

        if existing_row >= 0:
            if matches:
                self._fill_row_with_result(existing_row, res)
            else:
                self.table.removeRow(existing_row)
        elif matches:
            self._append_result_row(res)

        self._update_filter_counts()

        # Live-refresh inspector if this track is currently selected (or single-track quick check)
        cur_row = self.table.currentRow()
        if cur_row >= 0:
            chk = self.table.item(cur_row, self.COL_CHECK)
            if chk is not None and chk.data(Qt.ItemDataRole.UserRole) == res.abs_path:
                self._on_selection_changed()
        elif len(self._results) == 1 and self.table.rowCount() == 1:
            self.table.selectRow(0)

    def _on_scan_finished(self, results: list[AudioQualityResult], cancelled: bool) -> None:
        self._scan_active = False
        if self._worker is not None:
            w = self._worker
            self._worker = None
            cleanup_qthread(
                w,
                signals=(w.progress, w.track_stage, w.result_ready, w.finished_all),
                timeout_ms=2000,
            )
        self.scope_combo.setEnabled(True)
        self.mode_combo.setEnabled(True)
        self.start_btn.setEnabled(True)
        self.start_btn.setText("Start Audit")
        self.start_btn.setIcon(ui_icon("media-playback-start", QStyle.StandardPixmap.SP_MediaPlay))
        self.progress_bar.setVisible(False)
        self.table.setSortingEnabled(True)

        if cancelled:
            self._populating_table = True
            for r in range(self.table.rowCount()):
                chk = self.table.item(r, self.COL_CHECK)
                if chk is None:
                    continue
                p = chk.data(Qt.ItemDataRole.UserRole)
                if p not in self._results_by_path:
                    vi = self.table.item(r, self.COL_VERDICT)
                    if vi is not None:
                        vi.setText("Stopped")
                        vi.setBackground(QBrush())
                        vi.setForeground(QBrush(QColor(135, 145, 160)))
            self._populating_table = False

        total = len(self._results)
        issues = sum(1 for r in self._results if r.is_problem)
        batch_suffix = ""
        if total >= 2:
            dr_vals = [r.dr_score for r in self._results if r.dr_score is not None]
            lufs_vals = [r.lufs_integrated for r in self._results if r.lufs_integrated is not None]
            parts = []
            if dr_vals:
                parts.append(f"Avg DR{int(round(sum(dr_vals) / len(dr_vals)))}")
            if lufs_vals:
                parts.append(f"Avg {sum(lufs_vals) / len(lufs_vals):.1f} LUFS")
            if parts:
                batch_suffix = " · " + " · ".join(parts)

        if cancelled:
            self.status_lbl.setText(f"Stopped — {total} analyzed ({issues} issue(s)){batch_suffix}.")
        else:
            self.status_lbl.setText(
                f"Completed — {total} audited: {issues} flagged, {total - issues} clean{batch_suffix}."
            )

        self._update_filter_counts()
        self._update_action_buttons()
        # Sort worst-first on completion so problems rise to the top immediately
        self.table.sortItems(self.COL_VERDICT, Qt.SortOrder.DescendingOrder)
        if self.table.rowCount() > 0 and self.table.currentRow() < 0:
            self.table.selectRow(0)

    # ------------------------------------------------------------------
    # Filtering & Table Management
    # ------------------------------------------------------------------

    def _matches_filter(self, res: AudioQualityResult) -> bool:
        f = self._active_filter
        if f == "problems" and not res.is_problem:
            return False
        if f == "fake" and not any(fl in res.flags for fl in ("transcode", "fake_hires", "fake_24bit", "suspect_cutoff")):
            return False
        if f == "corrupt" and "corrupt" not in res.flags:
            return False
        if f == "mastering" and not any(fl in res.flags for fl in ("clipped", "low_dr", "phase_issue", "dc_offset")):
            return False
        if f == "clean" and res.is_problem:
            return False

        q = self.search_edit.text().strip().lower()
        if q:
            hay = f"{res.verdict} {res.title} {res.artist} {res.album} {res.fmt} {res.summary}".lower()
            if q not in hay:
                return False
        return True

    def _set_filter(self, key: str) -> None:
        self._active_filter = key
        for k, btn in self._filter_btns.items():
            btn.setChecked(k == key)
        self._rebuild_table()

    def _update_filter_counts(self) -> None:
        total = len(self._results)
        probs = sum(1 for r in self._results if r.is_problem)
        fakes = sum(
            1
            for r in self._results
            if any(fl in r.flags for fl in ("transcode", "fake_hires", "fake_24bit", "suspect_cutoff"))
        )
        corrupt = sum(1 for r in self._results if "corrupt" in r.flags)
        mast = sum(
            1
            for r in self._results
            if any(fl in r.flags for fl in ("clipped", "low_dr", "phase_issue", "dc_offset"))
        )
        clean = total - probs
        labels = {
            "all": f"All ({total})",
            "problems": f"All Issues ({probs})",
            "fake": f"Fake / Transcode ({fakes})",
            "corrupt": f"Corrupt ({corrupt})",
            "mastering": f"Clipped / Low DR ({mast})",
            "clean": f"Clean ({clean})",
        }
        for k, txt in labels.items():
            if k in self._filter_btns:
                self._filter_btns[k].setText(txt)

    def _rebuild_table(self) -> None:
        was_sorting = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        self._populating_table = True
        self.table.setRowCount(0)
        if not self._results and not self._scan_active:
            q = self.search_edit.text().strip().lower()
            for tr in self._target_tracks():
                if tr.abs_path in self._trashed_paths:
                    continue
                if q:
                    hay = f"{tr.title} {tr.artist} {tr.album} {tr.fmt}".lower()
                    if q not in hay:
                        continue
                self._append_queued_row(tr, initial_label="Ready")
        else:
            for res in self._results:
                if self._matches_filter(res):
                    self._append_result_row(res)
            if self._scan_active and self._active_filter == "all":
                q = self.search_edit.text().strip().lower()
                for tr in getattr(self, "_scan_tracks", ()):
                    if tr.abs_path in self._results_by_path or tr.abs_path in self._trashed_paths:
                        continue
                    if q:
                        hay = f"{tr.title} {tr.artist} {tr.album} {tr.fmt}".lower()
                        if q not in hay:
                            continue
                    self._append_queued_row(tr)
        self._populating_table = False
        if not self._scan_active:
            self.table.setSortingEnabled(was_sorting)

    def _append_result_row(self, res: AudioQualityResult) -> None:
        was_sorting = self.table.isSortingEnabled()
        if was_sorting:
            self.table.setSortingEnabled(False)
        row = self.table.rowCount()
        self.table.insertRow(row)
        self._fill_row_with_result(row, res, manage_sorting=False)
        if was_sorting:
            self.table.setSortingEnabled(True)

    def _fill_row_with_result(
        self, row: int, res: AudioQualityResult, manage_sorting: bool = True
    ) -> None:
        was_sorting = self.table.isSortingEnabled() if manage_sorting else False
        if manage_sorting and was_sorting:
            self.table.setSortingEnabled(False)
        self._populating_table = True

        # Col 0: Checkbox
        chk_item = QTableWidgetItem()
        if res.abs_path in self._trashed_paths:
            chk_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            chk_item.setCheckState(Qt.CheckState.Unchecked)
        else:
            chk_item.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            chk_item.setCheckState(
                Qt.CheckState.Checked if res.abs_path in self._checked_paths else Qt.CheckState.Unchecked
            )
        chk_item.setData(Qt.ItemDataRole.UserRole, res.abs_path)
        self.table.setItem(row, self.COL_CHECK, chk_item)

        # Col 1: Verdict
        v_item = _SortableItem(res.verdict)
        v_item.setData(Qt.ItemDataRole.UserRole, (res.severity, 100 - res.quality_score))
        bg, fg = _verdict_colors(res.verdict, res.severity)
        v_item.setBackground(QBrush(bg))
        v_item.setForeground(QBrush(fg))
        f_bold = v_item.font()
        f_bold.setBold(True)
        v_item.setFont(f_bold)
        self.table.setItem(row, self.COL_VERDICT, v_item)

        # Col 2: Track / Artist
        tr_text = f"{res.title} — {res.artist}" if res.artist else res.title
        if res.abs_path in self._trashed_paths:
            tr_text = f"[Moved to Trash] {tr_text}"
        tr_item = _SortableItem(tr_text)
        tr_item.setData(Qt.ItemDataRole.UserRole, res.title.lower())
        tr_item.setToolTip(res.abs_path)
        if res.abs_path in self._trashed_paths:
            tr_item.setForeground(QBrush(QColor(229, 57, 53)))
        self.table.setItem(row, self.COL_TRACK, tr_item)

        # Col 3: Format / Spec
        spec_str = _format_res_spec(res)
        fmt_disp = f"{res.fmt} {spec_str}".strip()
        sp_item = _SortableItem(fmt_disp)
        sp_item.setData(Qt.ItemDataRole.UserRole, (1 if res.is_lossless else 0, res.sample_rate, res.bit_depth))
        self.table.setItem(row, self.COL_SPEC, sp_item)

        # Col 4: Cutoff
        cut_txt = f"{res.cutoff_khz:.1f} kHz" if res.cutoff_hz > 0 else "—"
        cut_item = _SortableItem(cut_txt)
        cut_item.setData(Qt.ItemDataRole.UserRole, res.cutoff_hz)
        cut_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table.setItem(row, self.COL_CUTOFF, cut_item)

        # Col 5: Effective Bits
        bits_txt = res.bit_depth_note or (f"{res.bit_depth}-bit" if res.bit_depth else "—")
        bits_item = _SortableItem(bits_txt)
        bits_item.setData(Qt.ItemDataRole.UserRole, res.effective_bit_depth)
        if "fake_24bit" in res.flags:
            bits_item.setForeground(QBrush(QColor(211, 47, 47)))
        self.table.setItem(row, self.COL_BITS, bits_item)

        # Col 6: DR
        dr_txt = f"DR{int(round(res.dr_score))}" if res.dr_score is not None else "—"
        dr_item = _SortableItem(dr_txt)
        dr_item.setData(Qt.ItemDataRole.UserRole, res.dr_score if res.dr_score is not None else -1.0)
        dr_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        dr_c = _dr_color(res.dr_score)
        if dr_c is not None:
            dr_item.setForeground(QBrush(dr_c))
        self.table.setItem(row, self.COL_DR, dr_item)

        # Col 7: True Peak
        tp_txt = f"{res.true_peak_dbtp:+.2f} dB" if res.true_peak_dbtp is not None else "—"
        tp_item = _SortableItem(tp_txt)
        tp_item.setData(Qt.ItemDataRole.UserRole, res.true_peak_dbtp if res.true_peak_dbtp is not None else -99.0)
        tp_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if res.true_peak_dbtp is not None and res.true_peak_dbtp > 0.5:
            tp_item.setForeground(QBrush(QColor(229, 57, 53)))
        self.table.setItem(row, self.COL_TP, tp_item)

        # Col 8: LUFS
        lufs_txt = f"{res.lufs_integrated:.1f}" if res.lufs_integrated is not None else "—"
        lufs_item = _SortableItem(lufs_txt)
        lufs_item.setData(Qt.ItemDataRole.UserRole, res.lufs_integrated if res.lufs_integrated is not None else -99.0)
        lufs_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table.setItem(row, self.COL_LUFS, lufs_item)

        # Col 9: Integrity
        int_item = _SortableItem(res.integrity_status)
        int_item.setData(Qt.ItemDataRole.UserRole, 0 if res.integrity_status == "OK" else 1)
        if res.integrity_status == "Corrupt":
            int_item.setForeground(QBrush(QColor(229, 57, 53)))
        elif res.integrity_status == "OK":
            int_item.setForeground(QBrush(QColor(76, 175, 80)))
        self.table.setItem(row, self.COL_INTEGRITY, int_item)

        # Col 10: Notes
        notes_item = _SortableItem(res.summary)
        notes_item.setToolTip("\n".join(res.details))
        self.table.setItem(row, self.COL_NOTES, notes_item)

        self._populating_table = False
        if manage_sorting and was_sorting:
            self.table.setSortingEnabled(True)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._populating_table or item.column() != self.COL_CHECK:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        if not path:
            return
        if item.checkState() == Qt.CheckState.Checked:
            self._checked_paths.add(path)
        else:
            self._checked_paths.discard(path)
        self._update_action_buttons()

    def _update_action_buttons(self) -> None:
        trash_busy = bool(self._trash_worker and self._trash_worker.isRunning())
        n_checked = len([p for p in self._checked_paths if p not in self._trashed_paths])
        self.isolate_btn.setEnabled(n_checked > 0 and not trash_busy)
        self.crate_btn.setEnabled(n_checked > 0 and not trash_busy)
        self.trash_btn.setEnabled(n_checked > 0 and not trash_busy)
        self.export_btn.setEnabled(len(self._results) > 0)
        if not self._scan_active:
            self.start_btn.setEnabled(not trash_busy)
            self.scope_combo.setEnabled(not trash_busy)
            self.mode_combo.setEnabled(not trash_busy)
        self.isolate_btn.setText(f"Isolate Checked ({n_checked})" if n_checked else "Isolate Checked")
        self.crate_btn.setText(f"Add to Crate ({n_checked})" if n_checked else "Add Checked to Crate")
        self.trash_btn.setText(f"Trash Checked ({n_checked})..." if n_checked else "Move Checked to Trash...")

    # ------------------------------------------------------------------
    # Selection, Diagnostics & On-Demand Spectrogram
    # ------------------------------------------------------------------

    def _selected_result(self) -> Optional[AudioQualityResult]:
        row = self.table.currentRow()
        if row < 0:
            return None
        chk = self.table.item(row, self.COL_CHECK)
        if chk is None:
            return None
        path = chk.data(Qt.ItemDataRole.UserRole)
        return self._results_by_path.get(path)

    def _on_selection_changed(self) -> None:
        res = self._selected_result()
        self._current_result = res
        self._update_diagnostics(res)
        self.psd_widget.set_result(res)
        self._sync_play_button_state()
        self.null_test_btn.setEnabled(res is not None and res.abs_path not in self._trashed_paths)
        if res is not None:
            self._request_spectrogram(res)
        else:
            self.spec_widget.set_empty()
            self.zoom_spec_btn.setEnabled(False)
            self.save_spec_btn.setEnabled(False)

    def _update_diagnostics(self, res: Optional[AudioQualityResult]) -> None:
        if res is None:
            self.diag_title_lbl.setText("Audio Quality Analysis")
            self.diag_verdict_lbl.setText("—")
            for k, vl in self._metric_vals.items():
                vl.setText("—")
                if k == "lossy_pat":
                    vl.setStyleSheet("font-size: 11px; font-weight: 600; color: gray;")
            self.diag_details_lbl.setText("Select a track from the table to inspect its audiophile breakdown.")
            return

        self.diag_title_lbl.setText(f"{res.title} — {res.artist}" if res.artist else res.title)
        bg, fg = _verdict_colors(res.verdict, res.severity)
        bg_rgba = f"rgba({bg.red()}, {bg.green()}, {bg.blue()}, {max(40, bg.alpha())})"
        self.diag_verdict_lbl.setText(
            f"<span style='background:{bg_rgba}; color:{fg.name()}; font-weight:700; "
            f"font-size:12px; padding:2px 8px; border-radius:4px;'>"
            f"{html.escape(res.verdict)}</span>&nbsp;&nbsp;"
            f"<span style='color:gray; font-size:11px;'>Score <b>{res.quality_score}/100</b></span>"
        )
        self.diag_scroll.verticalScrollBar().setValue(0)

        # Stream & File Specs
        self._metric_vals["codec"].setText(
            f"{res.fmt} ({'Lossless' if res.is_lossless else 'Lossy'})"
        )
        sr_khz = f"{res.sample_rate / 1000.0:.1f} kHz" if res.sample_rate else "—"
        nyq_khz = f"{res.nyquist_hz / 1000.0:.1f} kHz" if res.nyquist_hz else "—"
        self._metric_vals["sr"].setText(f"{sr_khz}  ·  Nyquist {nyq_khz}")
        self._metric_vals["bits"].setText(res.bit_depth_note or (f"{res.bit_depth}-bit" if res.bit_depth else "—"))
        ch_lbl = "2 (stereo)" if res.channels == 2 else ("1 (mono)" if res.channels == 1 else f"{res.channels} ch")
        br_lbl = f"{res.bitrate} kbps" if res.bitrate else "—"
        self._metric_vals["bitrate"].setText(f"{br_lbl}  ·  {ch_lbl}")
        samp_s = ""
        if res.total_samples > 0:
            samp_s = f"  ·  {res.total_samples / 1_000_000.0:.1f}M"
        self._metric_vals["dur_size"].setText(f"{format_duration(res.duration)}  ·  {format_size(res.size)}{samp_s}")

        # Mastering & Signal
        self._metric_vals["cutoff"].setText(
            f"{res.cutoff_khz:.1f} kHz (drop {res.shelf_drop_db:.1f} dB)" if res.cutoff_hz > 0 else "—"
        )
        lp_lbl = self._metric_vals["lossy_pat"]
        if not res.is_lossless or res.is_dsd:
            lp_lbl.setText("N/A")
            lp_lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: gray;")
        elif res.scan_mode != "full":
            lp_lbl.setText("— (Full Audit)")
            lp_lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: gray;")
        elif res.lossy_pattern_codec and res.lossy_pattern_strength >= 15.0:
            lp_lbl.setText(f"{res.lossy_pattern_codec} · str {res.lossy_pattern_strength:.1f}")
            lp_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #e53935;")
        elif res.lossy_pattern_codec and res.lossy_pattern_strength >= 11.0:
            lp_lbl.setText(f"{res.lossy_pattern_codec} hint · str {res.lossy_pattern_strength:.1f}")
            lp_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #f57c00;")
        else:
            lp_lbl.setText("None detected")
            lp_lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #4caf50;")
        self._metric_vals["dr"].setText(
            f"DR{int(round(res.dr_score))} ({res.dr_score:.1f} dB)"
            + (f"  ·  Crest {res.crest_factor_db:.1f} dB" if res.crest_factor_db is not None else "")
            if res.dr_score is not None
            else "— (Full Audit)"
        )
        rms_s = f"{res.rms_level_dbfs:.1f} dB" if res.rms_level_dbfs is not None else "—"
        lufs_s = f"{res.lufs_integrated:.1f} LUFS" if res.lufs_integrated is not None else "—"
        lra_s = f" (LRA {res.lra_lu:.1f})" if res.lra_lu is not None else ""
        self._metric_vals["rms_lufs"].setText(f"{rms_s}  ·  {lufs_s}{lra_s}")
        self._metric_vals["tp"].setText(
            (f"{res.true_peak_dbtp:+.2f} dBTP" if res.true_peak_dbtp is not None else "—")
            + (f"  /  {res.sample_peak_dbfs:+.2f} dBFS" if res.sample_peak_dbfs is not None else "")
        )
        clip_s = "No clipping" if res.clipped_samples == 0 else f"{res.clipped_samples} clipped"
        dc_str = f"DC {res.dc_offset:.4f}" if res.dc_offset is not None else "DC —"
        self._metric_vals["clip"].setText(f"{clip_s}  ·  {dc_str}")

        if res.phase_correlation is not None:
            ph_tag = "Dual-Mono" if res.is_dual_mono else f"{res.phase_correlation:+.2f}"
            bal_tag = f"L/R {res.lr_balance_db:+.1f} dB" if res.lr_balance_db is not None else ""
            self._metric_vals["phase"].setText(f"{ph_tag}  ·  {bal_tag}".strip(" ·"))
        else:
            self._metric_vals["phase"].setText("—")

        self._metric_vals["integrity"].setText(res.integrity_status)
        self._metric_vals["md5"].setText(res.flac_md5 if res.flac_md5 else "—")

        # Per-Channel Stats
        def _fmt_ch(pk: Optional[float], rms: Optional[float], dr: Optional[float], clips: int) -> str:
            if pk is None and rms is None and dr is None:
                return "— (Full Audit)"
            parts = []
            if pk is not None:
                parts.append(f"P {pk:+.1f}")
            if rms is not None:
                parts.append(f"R {rms:.1f}")
            if dr is not None:
                parts.append(f"DR {dr:.1f}")
            if clips > 0:
                parts.append(f"Clip {clips}")
            return "  /  ".join(parts)

        self._metric_vals["ch1"].setText(_fmt_ch(res.ch1_peak_db, res.ch1_rms_db, res.ch1_dr, res.ch1_clipped))
        self._metric_vals["ch2"].setText(_fmt_ch(res.ch2_peak_db, res.ch2_rms_db, res.ch2_dr, res.ch2_clipped))

        bullets = "".join(
            f"<li style='color:{_detail_bullet_color(d)};'>{html.escape(d)}</li>"
            for d in res.details
        )
        self.diag_details_lbl.setText(f"<ul style='margin:0; padding-left:16px;'>{bullets}</ul>")

    def _set_channel(self, ch_key: str) -> None:
        self._active_channel = ch_key
        for k, btn in self._ch_btns.items():
            btn.setChecked(k == ch_key)
        if self._current_result is not None:
            self._request_spectrogram(self._current_result)

    def _request_spectrogram(self, res: AudioQualityResult) -> None:
        cmap = str(self.cmap_combo.currentData() or "magma")
        fscale = str(self.fscale_combo.currentData() or "lin")
        ch = self._active_channel
        key = (res.abs_path, cmap, fscale, ch)
        if key in self._spec_cache:
            pix, nyq = self._spec_cache[key]
            self.spec_widget.set_spectrogram(
                pix, nyq, res.cutoff_hz, float(res.duration), fscale, cmap, res.sample_rate
            )
            self.zoom_spec_btn.setEnabled(True)
            self.save_spec_btn.setEnabled(True)
            return

        self.spec_widget.set_loading(f"Rendering spectrogram for {res.title}...")
        self.zoom_spec_btn.setEnabled(False)
        self.save_spec_btn.setEnabled(False)

        worker = SpectrogramWorker(
            file_path=res.abs_path,
            colormap=cmap,
            freq_scale=fscale,
            channel=ch,
            sample_rate=res.sample_rate,
            is_dsd=res.is_dsd,
            parent=self,
        )
        def _on_spec_done(w=worker):
            if w in self._spec_workers:
                self._spec_workers.remove(w)
            w.deleteLater()

        worker.finished_image.connect(self._on_spectrogram_ready)
        worker.finished.connect(_on_spec_done)
        self._spec_workers.append(worker)
        worker.start()

    def _on_spectrogram_ready(
        self, path: str, cmap: str, fscale: str, ch: str, png_bytes: bytes, nyq: float
    ) -> None:
        if png_bytes:
            pix = QPixmap()
            if pix.loadFromData(png_bytes, "PNG"):
                if len(self._spec_cache) > 40:
                    self._spec_cache.pop(next(iter(self._spec_cache)))
                self._spec_cache[(path, cmap, fscale, ch)] = (pix, nyq)
                if (
                    self._current_result is not None
                    and self._current_result.abs_path == path
                    and str(self.cmap_combo.currentData()) == cmap
                    and str(self.fscale_combo.currentData()) == fscale
                    and self._active_channel == ch
                ):
                    self.spec_widget.set_spectrogram(
                        pix,
                        nyq,
                        self._current_result.cutoff_hz,
                        float(self._current_result.duration),
                        fscale,
                        cmap,
                        self._current_result.sample_rate,
                    )
                    self.zoom_spec_btn.setEnabled(True)
                    self.save_spec_btn.setEnabled(True)
                return
        if self._current_result is not None and self._current_result.abs_path == path:
            self.spec_widget.set_empty("Could not render spectrogram for this file.")

    def _on_spec_options_changed(self) -> None:
        if self._current_result is not None:
            self._request_spectrogram(self._current_result)

    def _open_zoom_spectrogram(self) -> None:
        pix = self.spec_widget.current_pixmap()
        res = self._current_result
        if pix is None or res is None:
            return
        cmap = str(self.cmap_combo.currentData() or "magma")
        fscale = str(self.fscale_combo.currentData() or "lin")
        ch = self._active_channel
        nyq = self._spec_cache.get((res.abs_path, cmap, fscale, ch), (pix, res.nyquist_hz))[1]
        dlg = SpectrogramZoomDialog(
            title=res.title,
            pixmap=pix,
            nyquist_hz=nyq,
            cutoff_hz=res.cutoff_hz,
            duration_sec=float(res.duration),
            freq_scale=fscale,
            colormap=cmap,
            sample_rate=res.sample_rate,
            parent=self,
        )
        dlg.exec()

    def _save_spectrogram_png(self) -> None:
        pix = self.spec_widget.current_pixmap()
        res = self._current_result
        if pix is None or res is None:
            return
        safe = "".join(c if c.isalnum() or c in " -_()" else "_" for c in res.title).strip() or "spectrogram"
        out, _ = QFileDialog.getSaveFileName(
            self, "Save Spectrogram PNG", f"{safe}_spectrogram.png", "PNG Images (*.png)"
        )
        if out:
            pix.save(out, "PNG")
            self.status_lbl.setText(f"Saved spectrogram to {Path(out).name}")

    # ------------------------------------------------------------------
    # Actions: Check, Play, Isolate, Crate, Trash, Export, Context Menu
    # ------------------------------------------------------------------

    def _check_all_problems(self) -> None:
        self._populating_table = True
        for row in range(self.table.rowCount()):
            chk = self.table.item(row, self.COL_CHECK)
            if chk is None:
                continue
            path = chk.data(Qt.ItemDataRole.UserRole)
            res = self._results_by_path.get(path)
            if res is not None and res.is_problem and path not in self._trashed_paths:
                chk.setCheckState(Qt.CheckState.Checked)
                self._checked_paths.add(path)
        self._populating_table = False
        self._update_action_buttons()

    def _uncheck_all(self) -> None:
        self._checked_paths.clear()
        self._populating_table = True
        for row in range(self.table.rowCount()):
            chk = self.table.item(row, self.COL_CHECK)
            if chk is not None:
                chk.setCheckState(Qt.CheckState.Unchecked)
        self._populating_table = False
        self._update_action_buttons()

    def _selected_track_path(self) -> Optional[str]:
        row = self.table.currentRow()
        if row < 0:
            return None
        chk = self.table.item(row, self.COL_CHECK)
        if chk is None:
            return None
        p = chk.data(Qt.ItemDataRole.UserRole)
        return str(p) if p else None

    def _is_selected_track_playing(self) -> bool:
        pb = self._player_bar
        if pb is None or not pb.is_playing() or pb.current_track is None:
            return False
        sel_p = self._selected_track_path()
        return bool(sel_p and pb.current_track.abs_path == sel_p)

    def _sync_play_button_state(self) -> None:
        sel_p = self._selected_track_path()
        can_play = bool(
            sel_p
            and sel_p not in self._trashed_paths
            and sel_p in self._track_by_path
            and self._play_track_cb is not None
        )
        pb = self._player_bar
        any_playing = bool(pb is not None and pb.is_playing())
        self.play_btn.setEnabled(can_play or any_playing)
        if self._is_selected_track_playing() or (any_playing and not can_play):
            self.play_btn.setText("Stop")
            self.play_btn.setIcon(ui_icon("media-playback-stop", QStyle.StandardPixmap.SP_MediaStop))
        else:
            self.play_btn.setText("Play")
            self.play_btn.setIcon(ui_icon("media-playback-start", QStyle.StandardPixmap.SP_MediaPlay))

    def _toggle_play_stop_selected(self) -> None:
        if self._is_selected_track_playing() or self.play_btn.text() == "Stop":
            self._stop_preview()
        else:
            self._play_selected_track()
        self._sync_play_button_state()

    def _stop_preview(self) -> None:
        if self._stop_player_cb is not None:
            self._stop_player_cb()
        elif self._player_bar is not None:
            self._player_bar.stop_and_hide()
        self._sync_play_button_state()

    def _seek_rel(self, delta_ms: int) -> None:
        if self.search_edit.hasFocus():
            return
        if self._player_bar is not None:
            self._player_bar.seek_relative(delta_ms)

    def _adjust_vol(self, delta: int) -> None:
        if self._player_bar is not None:
            self._player_bar.adjust_volume(delta)

    def _step_table_row(self, delta: int) -> None:
        n = self.table.rowCount()
        if n <= 0:
            return
        cur = self.table.currentRow()
        nxt = (0 if delta > 0 else n - 1) if cur < 0 else max(0, min(n - 1, cur + delta))
        was_playing = bool(self._player_bar is not None and self._player_bar.is_playing())
        self.table.selectRow(nxt)
        if was_playing:
            self._play_selected_track()

    def _play_selected_track(self) -> None:
        sel_p = self._selected_track_path()
        if not sel_p or self._play_track_cb is None or sel_p in self._trashed_paths:
            return
        tr = self._track_by_path.get(sel_p)
        if tr is not None:
            self._play_track_cb(tr)
            self._sync_play_button_state()

    def _seek_spectrogram_ms(self, ms: int) -> None:
        res = self._current_result
        if res is None or self._play_track_cb is None or res.abs_path in self._trashed_paths:
            return
        tr = self._track_by_path.get(res.abs_path)
        if tr is None:
            return
        pb = self._player_bar
        same_playing = (
            pb is not None
            and pb.current_track is not None
            and pb.current_track.abs_path == tr.abs_path
            and pb.player is not None
        )
        if same_playing:
            pb.player.setPosition(max(0, ms))
            if not pb.is_playing():
                pb.player.play()
        else:
            self._play_track_cb(tr)
            if pb is not None:
                from PyQt6.QtCore import QTimer

                def _deferred_seek():
                    if (
                        pb.current_track is not None
                        and pb.current_track.abs_path == tr.abs_path
                        and pb.player is not None
                    ):
                        pb.player.setPosition(max(0, ms))

                QTimer.singleShot(160, _deferred_seek)
        self.status_lbl.setText(f"Playing {res.title} from {format_duration(ms // 1000)}")

    def _on_space_pressed(self) -> None:
        if self.search_edit.hasFocus():
            return
        sel_p = self._selected_track_path()
        pb = self._player_bar
        if (
            pb is not None
            and pb.isVisible()
            and pb.current_track is not None
            and (not sel_p or pb.current_track.abs_path == sel_p)
        ):
            pb.toggle_play_pause()
            self._sync_play_button_state()
        else:
            self._play_selected_track()

    def _on_row_double_clicked(self, item: QTableWidgetItem) -> None:
        if item.column() == self.COL_CHECK:
            return
        self._play_selected_track()

    def _isolate_checked(self) -> None:
        paths = [p for p in self._checked_paths if p not in self._trashed_paths]
        if paths:
            self.isolate_requested.emit(paths)
            self.status_lbl.setText(f"Isolated {len(paths)} checked track(s) in Riffle's main table.")

    def _add_checked_to_crate(self) -> None:
        tracks = [
            self._track_by_path[p]
            for p in self._checked_paths
            if p not in self._trashed_paths and p in self._track_by_path
        ]
        if tracks:
            self.add_to_crate_requested.emit(tracks)
            self.status_lbl.setText(f"Added {len(tracks)} checked track(s) to The Crate.")

    def _trash_checked(self) -> None:
        if self._trash_worker and self._trash_worker.isRunning():
            return
        paths = [p for p in self._checked_paths if p not in self._trashed_paths and os.path.exists(p)]
        if not paths:
            return
        reply = QMessageBox.question(
            self,
            "Move to System Trash",
            f"Move {len(paths)} checked audio file(s) to OS System Trash?\n\n"
            "You can restore them anytime using Ctrl+Z (Undo) in Riffle.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        target_tracks = [self._track_by_path[p] for p in paths if p in self._track_by_path]
        if not target_tracks:
            return

        if self._release_player_cb is not None:
            self._release_player_cb(target_tracks)

        self.trash_btn.setEnabled(False)
        self.status_lbl.setText(f"Moving {len(target_tracks)} file(s) to Trash...")
        self._trash_worker = TrashWorker(target_tracks)
        self._trash_worker.finished_trash.connect(self._on_trash_finished)
        self._trash_worker.start()
        self._update_action_buttons()

    def _on_trash_finished(
        self,
        trashed: int,
        failed: int,
        errors: list[str],
        trashed_paths: list[str],
    ) -> None:
        worker = self._trash_worker
        self._trash_worker = None
        trashed_pairs = list(worker.trashed_pairs) if worker is not None else []
        if worker is not None:
            worker.wait(3000)
            worker.deleteLater()
        if trashed_paths:
            self._trashed_paths.update(trashed_paths)
            for p in trashed_paths:
                self._checked_paths.discard(p)
            roots = [str(self._library_root)] if self._library_root else []
            self.tracks_trashed.emit(trashed_paths, trashed_pairs, False, roots)
            self._rebuild_table()
        self._update_action_buttons()
        if failed or errors:
            QMessageBox.warning(
                self,
                "Some Files Failed",
                f"Moved {trashed} file(s) to Trash, but {failed} failed:\n"
                + "\n".join(f"• {e}" for e in errors[:5]),
            )
        else:
            self.status_lbl.setText(f"Moved {trashed} file(s) to System Trash (Ctrl+Z to undo).")

    def _export_report(self) -> None:
        if not self._results:
            return
        out, sel_filter = QFileDialog.getSaveFileName(
            self,
            "Export Audio Quality Report",
            "riffle_audio_quality_report.html",
            "HTML Report (*.html);;CSV Spreadsheet (*.csv)",
        )
        if not out:
            return
        try:
            if out.lower().endswith(".csv") or "CSV" in sel_filter:
                export_quality_report_csv(self._results, out)
            else:
                export_quality_report_html(self._results, out)
            self.status_lbl.setText(f"Exported report to {Path(out).name}")
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))

    def _show_table_context_menu(self, pos) -> None:
        res = self._selected_result()
        if res is None:
            return
        menu = QMenu(self)
        play_act = QAction("Play Preview", self)
        play_act.triggered.connect(self._play_selected_track)
        play_act.setEnabled(res.abs_path not in self._trashed_paths and self._play_track_cb is not None)
        menu.addAction(play_act)

        zoom_act = QAction("Open Full-Size Spectrogram...", self)
        zoom_act.triggered.connect(self._open_zoom_spectrogram)
        zoom_act.setEnabled(self.spec_widget.current_pixmap() is not None)
        menu.addAction(zoom_act)

        # In-list Null Test submenu
        null_menu = menu.addMenu("Null Test Against")
        others = [
            r for r in self._results
            if r.abs_path != res.abs_path and r.abs_path not in self._trashed_paths
        ]
        # Prioritize tracks with matching title for quick duplicate/remaster comparison
        cur_t = res.title.strip().lower()
        others.sort(key=lambda r: (0 if r.title.strip().lower() == cur_t else 1, r.title.lower()))
        for other in others[:15]:
            lbl = f"{other.title} ({other.fmt} {_format_res_spec(other)})"
            o_act = QAction(lbl.replace("&", "&&"), null_menu)
            o_act.triggered.connect(
                lambda checked=False, p_b=other.abs_path: self._run_null_test_with_path(p_b)
            )
            null_menu.addAction(o_act)
        if others:
            null_menu.addSeparator()
        browse_null_act = QAction("Browse Any File...", null_menu)
        browse_null_act.triggered.connect(self._open_null_test_dialog)
        null_menu.addAction(browse_null_act)

        menu.addSeparator()

        reveal_act = QAction("Reveal in File Manager", self)
        reveal_act.triggered.connect(lambda: reveal_file_in_file_manager(res.abs_path))
        menu.addAction(reveal_act)

        copy_act = QAction("Copy Diagnostics Summary", self)
        copy_act.triggered.connect(lambda: self._copy_diagnostics(res))
        menu.addAction(copy_act)

        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _copy_diagnostics(self, res: AudioQualityResult) -> None:
        lines = [
            f"Track: {res.title} — {res.artist}" if res.artist else f"Track: {res.title}",
            f"Verdict: {res.verdict} (Score {res.quality_score}/100)",
            f"Format: {res.fmt} {_format_res_spec(res)}",
            f"Cutoff: {res.cutoff_khz:.1f} kHz (drop {res.shelf_drop_db:.1f} dB) | Bits: {res.bit_depth_note}",
            f"DR: {f'DR{int(round(res.dr_score))}' if res.dr_score is not None else 'N/A'} | "
            f"LUFS: {f'{res.lufs_integrated:.1f}' if res.lufs_integrated is not None else 'N/A'} | "
            f"True Peak: {f'{res.true_peak_dbtp:+.2f} dBTP' if res.true_peak_dbtp is not None else 'N/A'}",
            f"Integrity: {res.integrity_status}",
            "Notes: " + " ".join(res.details),
        ]
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText("\n".join(lines))
            self.status_lbl.setText("Copied diagnostics summary to clipboard.")


    def _run_null_test_with_path(self, other_path: str) -> None:
        res = self._current_result
        if res is None or res.abs_path in self._trashed_paths or not other_path:
            return
        dlg = NullTestDialog(
            path_a=res.abs_path,
            path_b=other_path,
            sample_rate=res.sample_rate or 44100,
            parent=self,
        )
        dlg.exec()

    def _open_null_test_dialog(self) -> None:
        res = self._current_result
        if res is None or res.abs_path in self._trashed_paths:
            return
        start_dir = str(Path(res.abs_path).parent)
        other, _ = QFileDialog.getOpenFileName(
            self,
            "Select Second Audio File for Null Test (A - B)",
            start_dir,
            "Audio Files (*.flac *.wav *.aiff *.aif *.wv *.ape *.m4a *.mp3 *.opus *.ogg *.aac *.dsf *.dff);;All Files (*)",
        )
        if not other:
            return
        self._run_null_test_with_path(other)


# ---------------------------------------------------------------------------
# Null Test (A - B Sample-Aligned Comparison) Dialog
# ---------------------------------------------------------------------------


class NullTestDialog(QDialog):
    """Sample-aligned A - B Null Test dialog with difference spectrogram."""

    def __init__(
        self,
        path_a: str,
        path_b: str,
        sample_rate: int = 44100,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Audio Null Test (A − B Comparison)")
        self.resize(860, 580)
        self._path_a = path_a
        self._path_b = path_b
        self._sr = sample_rate
        self._worker: Optional[NullTestWorker] = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)

        files_lbl = QLabel(
            f"<b>File A:</b> {html.escape(Path(path_a).name)}<br>"
            f"<b>File B:</b> {html.escape(Path(path_b).name)}"
        )
        files_lbl.setWordWrap(True)
        files_lbl.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(files_lbl)

        self.verdict_lbl = QLabel("Aligning audio streams and running sample-accurate subtraction...")
        self.verdict_lbl.setWordWrap(True)
        self.verdict_lbl.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.verdict_lbl)

        self.metrics_lbl = QLabel("")
        self.metrics_lbl.setWordWrap(True)
        self.metrics_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.metrics_lbl.setStyleSheet("font-size: 12px;")
        lay.addWidget(self.metrics_lbl)

        self.spec_widget = SpectrogramWidget(allow_zoom_click=False, allow_seek=False, allow_save=False, parent=self)
        self.spec_widget.set_loading("Computing aligned difference (A − B)...")
        lay.addWidget(self.spec_widget, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.setAutoDefault(False)
        close_btn.setDefault(False)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        self._worker = NullTestWorker(path_a, path_b, sample_rate=sample_rate, parent=self)
        self._worker.finished_null.connect(self._on_null_finished)
        self._worker.start()

    def _cleanup_worker(self) -> None:
        if self._worker is not None:
            w = self._worker
            self._worker = None
            cleanup_qthread(w, signals=(w.finished_null,), timeout_ms=1500)

    def done(self, result: int) -> None:
        self._cleanup_worker()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._cleanup_worker()
        super().closeEvent(event)

    def _on_null_finished(self, res: NullTestResult) -> None:
        if res.verdict == "Error":
            self.verdict_lbl.setText(
                f"<span style='color:#e53935; font-weight:700;'>Error:</span> {html.escape(res.error)}"
            )
            self.spec_widget.set_empty("Null test could not run.")
            return

        color = "#4caf50" if res.bit_identical else ("#f57c00" if "Lossy" in res.verdict else "#42a5f5")
        self.verdict_lbl.setText(
            f"<span style='color:{color}; font-weight:700; font-size:14px;'>"
            f"{html.escape(res.verdict)}</span> — {html.escape(res.summary)}"
        )
        self.metrics_lbl.setText(
            f"<b>Alignment Offset:</b> {res.offset_samples:+d} samples ({res.offset_ms:+.2f} ms) &nbsp;·&nbsp; "
            f"<b>Difference RMS:</b> {res.diff_rms_db:.1f} dB &nbsp;·&nbsp; "
            f"<b>Difference Peak:</b> {res.diff_peak_db:.1f} dB &nbsp;·&nbsp; "
            f"<b>Correlation:</b> {res.correlation:.5f}"
        )

        if res.bit_identical:
            self.spec_widget.set_empty("Bit-Identical — A − B is pure digital silence (-∞ dB).")
        elif res.diff_spec_png:
            pix = QPixmap()
            if pix.loadFromData(res.diff_spec_png, "PNG"):
                self.spec_widget.set_spectrogram(
                    pix,
                    nyquist_hz=res.sample_rate / 2.0,
                    cutoff_hz=0.0,
                    duration_sec=res.eval_duration_sec if res.eval_duration_sec > 0 else 25.0,
                    freq_scale="lin",
                    colormap="magma",
                    sample_rate=res.sample_rate,
                )
            else:
                self.spec_widget.set_empty("Could not display difference spectrogram.")
        else:
            self.spec_widget.set_empty("No difference spectrogram available.")
