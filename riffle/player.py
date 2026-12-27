import math
import re
import sys
from typing import Optional

from PyQt6.QtCore import QSize, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QFontMetrics, QIcon, QMouseEvent
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from riffle.scanner import Track
from riffle.ui.common import ui_icon


def _theme_icon(theme_name: str, fallback: QStyle.StandardPixmap) -> QIcon:
    return ui_icon(theme_name, fallback)


def _fmt_ms(ms: int) -> str:
    if ms <= 0:
        return "0:00"
    total_secs = int(ms // 1000)
    mins, secs = divmod(total_secs, 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


class SeekSlider(QSlider):
    """Horizontal slider that jumps directly on click and supports smooth click-and-drag scrubbing."""

    seek_requested = pyqtSignal(int)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._dragging = False

    def _value_for_x(self, x: float) -> int:
        width = max(1, self.width())
        ratio = max(0.0, min(1.0, x / width))
        return self.minimum() + round(ratio * (self.maximum() - self.minimum()))

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton and self.maximum() > self.minimum():
            self._dragging = True
            self.setSliderDown(True)
            val = self._value_for_x(event.position().x())
            self.setValue(val)
            self.sliderPressed.emit()
            self.sliderMoved.emit(val)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        if (
            self._dragging
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and self.maximum() > self.minimum()
        ):
            val = self._value_for_x(event.position().x())
            self.setValue(val)
            self.sliderMoved.emit(val)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self.setSliderDown(False)
            val = self._value_for_x(event.position().x())
            self.setValue(val)
            self.sliderReleased.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def focusOutEvent(self, event):
        if self._dragging:
            self._dragging = False
            self.setSliderDown(False)
            self.sliderReleased.emit()
        super().focusOutEvent(event)

    def hideEvent(self, event):
        if self._dragging:
            self._dragging = False
            self.setSliderDown(False)
            self.sliderReleased.emit()
        super().hideEvent(event)


class ElidedLabel(QLabel):
    """Single-line label that elides cleanly and never forces parent layouts wider."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._full_text = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(60)
        if text:
            self.set_full_text(text)

    def minimumSizeHint(self) -> QSize:
        return QSize(60, super().minimumSizeHint().height())

    def sizeHint(self) -> QSize:
        return QSize(160, super().sizeHint().height())

    def setText(self, text: str):  # type: ignore[override]
        self.set_full_text(text)

    def set_full_text(self, text: str):
        self._full_text = text or ""
        self.setToolTip(self._full_text)
        self._update_elided()

    def full_text(self) -> str:
        return self._full_text

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_elided()

    def _update_elided(self):
        metrics = QFontMetrics(self.font())
        avail = max(40, self.width() - 4)
        elided = metrics.elidedText(self._full_text, Qt.TextElideMode.ElideRight, avail)
        super().setText(elided)


def _parse_rg_float(text: str) -> Optional[float]:
    if not text:
        return None
    m = re.match(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)", text)
    if not m:
        return None
    try:
        val = float(m.group(1))
        return val if math.isfinite(val) else None
    except ValueError:
        return None


def compute_rg_linear_scale(track: Optional[Track]) -> tuple[float, Optional[float], Optional[float]]:
    """Return (linear_scale, applied_gain_db, peak) using Track Gain (fallback Album Gain) with peak clipping guard."""
    if track is None:
        return 1.0, None, None
    gain_db = _parse_rg_float(track.rg_track_gain)
    peak = _parse_rg_float(track.rg_track_peak)
    if gain_db is None:
        gain_db = _parse_rg_float(track.rg_album_gain)
        peak = _parse_rg_float(track.rg_album_peak)
    if gain_db is None:
        return 1.0, None, None
    clamped_db = max(-60.0, min(60.0, gain_db))
    scale = 10.0 ** (clamped_db / 20.0)
    if peak is not None and peak > 0.0 and (scale * peak) > 1.0:
        scale = 1.0 / peak
    return max(0.0, scale), gain_db, peak


class PreviewPlayerBar(QFrame):
    """Compact read-only audio preview bar powered by PyQt6.QtMultimedia."""

    prev_requested = pyqtSignal()
    next_requested = pyqtSignal()
    play_requested = pyqtSignal()
    volume_changed = pyqtSignal(int)
    rg_toggled = pyqtSignal(bool)

    def __init__(
        self,
        initial_volume: int = 80,
        initial_rg_enabled: bool = False,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.current_track: Optional[Track] = None
        self._is_scrubbing = False
        self._duration_ms = 0
        self._muted = False

        # Lazy-initialized on first playback so startup stays instant & silent
        self.audio_output: Optional[QAudioOutput] = None
        self.player: Optional[QMediaPlayer] = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(4)

        self.prev_btn = QToolButton()
        self.prev_btn.setIcon(
            _theme_icon("media-skip-backward", QStyle.StandardPixmap.SP_MediaSkipBackward)
        )
        self.prev_btn.setToolTip("Previous Track (Alt+Left)")
        self.prev_btn.clicked.connect(self.prev_requested.emit)

        self.play_btn = QToolButton()
        self.play_btn.setIcon(
            _theme_icon("media-playback-start", QStyle.StandardPixmap.SP_MediaPlay)
        )
        self.play_btn.setToolTip("Play / Pause (Space)")
        self.play_btn.clicked.connect(self.play_requested.emit)

        self.next_btn = QToolButton()
        self.next_btn.setIcon(
            _theme_icon("media-skip-forward", QStyle.StandardPixmap.SP_MediaSkipForward)
        )
        self.next_btn.setToolTip("Next Track (Alt+Right)")
        self.next_btn.clicked.connect(self.next_requested.emit)

        self.stop_btn = QToolButton()
        self.stop_btn.setIcon(
            _theme_icon("media-playback-stop", QStyle.StandardPixmap.SP_MediaStop)
        )
        self.stop_btn.setToolTip("Stop Playback (Shift+Space)")
        self.stop_btn.clicked.connect(self.stop_and_hide)

        self.track_label = ElidedLabel("")
        self.track_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.track_label.setVisible(False)

        self.seek_slider = SeekSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setToolTip(
            "Seek (Ctrl+Left/Right: ±2s, Ctrl+Shift+Left/Right: ±5s)"
        )
        self.seek_slider.setRange(0, 0)
        self.seek_slider.setMinimumWidth(60)
        self.seek_slider.setFixedHeight(14)
        self.seek_slider.setStyleSheet(
            "QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: rgba(128,128,128,0.35); }"
            "QSlider::sub-page:horizontal { height: 4px; border-radius: 2px; background: palette(highlight); }"
            "QSlider::handle:horizontal { width: 10px; height: 10px; margin: -3px 0; border-radius: 5px; background: palette(highlight); }"
        )
        self.seek_slider.sliderPressed.connect(self._on_slider_pressed)
        self.seek_slider.sliderReleased.connect(self._on_slider_released)
        self.seek_slider.sliderMoved.connect(self._on_slider_moved)
        self.seek_slider.seek_requested.connect(self._seek_to)

        self.time_label = QLabel("0:00 / 0:00")
        self.time_label.setMinimumWidth(68)
        self.time_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        self.rg_btn = QPushButton("RG")
        self.rg_btn.setCheckable(True)
        self.rg_btn.setChecked(bool(initial_rg_enabled))
        self.rg_btn.setMaximumWidth(36)
        self.rg_btn.toggled.connect(self._on_rg_toggled)

        self.auto_next_btn = QPushButton("Auto")
        self.auto_next_btn.setCheckable(True)
        self.auto_next_btn.setChecked(False)
        self.auto_next_btn.setMaximumWidth(48)
        self.auto_next_btn.setToolTip("Auto-Next: automatically advance to the next track when finished")

        self.mute_btn = QToolButton()
        self.mute_btn.setIcon(
            _theme_icon("audio-volume-high", QStyle.StandardPixmap.SP_MediaVolume)
        )
        self.mute_btn.setToolTip("Mute / Unmute")
        self.mute_btn.clicked.connect(self.toggle_mute)

        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setFixedWidth(56)
        self.vol_slider.setToolTip("Preview Volume (Ctrl+Up / Ctrl+Down)")
        clamped_vol = max(0, min(100, initial_volume))
        self.vol_slider.setValue(clamped_vol)
        self.vol_slider.valueChanged.connect(self._on_volume_changed)

        for ctrl in (
            self.prev_btn,
            self.play_btn,
            self.next_btn,
            self.stop_btn,
            self.seek_slider,
            self.rg_btn,
            self.auto_next_btn,
            self.mute_btn,
            self.vol_slider,
        ):
            ctrl.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        layout.addWidget(self.prev_btn)
        layout.addWidget(self.play_btn)
        layout.addWidget(self.next_btn)
        layout.addWidget(self.stop_btn)
        layout.addWidget(self.seek_slider, 1)
        layout.addWidget(self.time_label)
        layout.addWidget(self.rg_btn)
        layout.addWidget(self.auto_next_btn)
        layout.addWidget(self.mute_btn)
        layout.addWidget(self.vol_slider)
        self._update_volume_icon()
        self._update_rg_tooltip()

    def _ensure_player(self):
        if self.player is not None:
            return
        self.audio_output = QAudioOutput(self)
        self.audio_output.setVolume(self.effective_volume())
        self.audio_output.setMuted(self._muted)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio_output)
        self.player.playbackStateChanged.connect(self._on_state_changed)
        self.player.positionChanged.connect(self._on_position_changed)
        self.player.durationChanged.connect(self._on_duration_changed)
        self.player.mediaStatusChanged.connect(self._on_media_status_changed)
        self.player.errorOccurred.connect(self._on_error)

    def play_track(self, track: Track):
        self._ensure_player()
        self.current_track = track
        artist_part = f"{track.artist} — " if track.artist else ""
        spec_parts = [track.fmt]
        if track.bitrate > 0:
            spec_parts.append(f"{track.bitrate} kbps")
        spec_str = " · ".join(p for p in spec_parts if p)
        label_text = f"{artist_part}{track.title}"
        if spec_str:
            label_text += f"  [{spec_str}]"
        self.track_label.set_full_text(label_text)
        self.track_label.setVisible(True)

        self.player.stop()
        self._is_scrubbing = False
        self.seek_slider._dragging = False
        self.seek_slider.setSliderDown(False)
        self._duration_ms = 0
        self.seek_slider.setRange(0, 0)
        self._update_time_label(0)
        self._apply_effective_volume()
        self.player.setSource(QUrl.fromLocalFile(track.abs_path))
        self.player.play()

    def is_playing(self) -> bool:
        return (
            self.player is not None
            and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        )

    def toggle_play_pause(self):
        if self.current_track is None or self.player is None:
            self.play_requested.emit()
            return
        if self.is_playing():
            self.player.pause()
        else:
            self.player.play()

    def stop_and_hide(self):
        self.shutdown()

    def shutdown(self):
        """Stops playback and releases any open file handle cleanly."""
        self._shutting_down = True
        try:
            self.current_track = None
            self._is_scrubbing = False
            self.seek_slider._dragging = False
            self.seek_slider.setSliderDown(False)
            self._duration_ms = 0
            self.seek_slider.setRange(0, 0)
            self.time_label.setText("0:00 / 0:00")
            self.track_label.set_full_text("")
            self.track_label.setVisible(False)
            self._update_rg_tooltip()
            if self.player is not None:
                self.player.stop()
                self.player.setSource(QUrl())
                if sys.platform == "win32":
                    import time
                    from PyQt6.QtCore import QEventLoop
                    from PyQt6.QtWidgets import QApplication

                    deadline = time.monotonic() + 0.2
                    while (
                        self.player.mediaStatus() != QMediaPlayer.MediaStatus.NoMedia
                        and time.monotonic() < deadline
                    ):
                        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
                        time.sleep(0.01)
        finally:
            self._shutting_down = False

    def effective_volume(self) -> float:
        base = self.vol_slider.value() / 100.0
        if self.rg_btn.isChecked() and self.current_track is not None:
            scale, _, _ = compute_rg_linear_scale(self.current_track)
            return max(0.0, min(1.0, base * scale))
        return max(0.0, min(1.0, base))

    def _apply_effective_volume(self):
        if self.audio_output is not None:
            self.audio_output.setVolume(self.effective_volume())
        self._update_rg_tooltip()

    def _update_rg_tooltip(self):
        if not self.rg_btn.isChecked():
            self.rg_btn.setToolTip(
                "ReplayGain: OFF — click to apply ReplayGain during preview playback"
            )
            return
        if self.current_track is None:
            self.rg_btn.setToolTip("ReplayGain: ON (applies Track/Album Gain with peak clipping guard)")
            return
        _scale, gain_db, peak = compute_rg_linear_scale(self.current_track)
        if gain_db is None:
            self.rg_btn.setToolTip("ReplayGain: ON (no ReplayGain tag on current track)")
        else:
            pk_txt = f", peak {peak:.6f}" if peak is not None else ""
            self.rg_btn.setToolTip(f"ReplayGain: ON (applying {gain_db:+.2f} dB{pk_txt})")

    def _on_rg_toggled(self, checked: bool):
        self._apply_effective_volume()
        self.rg_toggled.emit(checked)

    def refresh_current_track(self, track: Track):
        """Update cached metadata for the currently playing track and re-apply RG volume."""
        if self.current_track is not None and self.current_track.abs_path == track.abs_path:
            self.current_track = track
            self._apply_effective_volume()

    def toggle_mute(self):
        self._muted = not self._muted
        if self.audio_output is not None:
            self.audio_output.setMuted(self._muted)
        self._update_volume_icon()

    def adjust_volume(self, delta: int) -> int:
        """Adjusts preview volume by delta (-100..+100), clamped to 0..100."""
        new_vol = max(0, min(100, self.vol_slider.value() + int(delta)))
        if new_vol != self.vol_slider.value():
            self.vol_slider.setValue(new_vol)
        elif self._muted and new_vol > 0:
            self.toggle_mute()
        return self.vol_slider.value()

    def _on_volume_changed(self, value: int):
        if self._muted and value > 0:
            self._muted = False
            if self.audio_output is not None:
                self.audio_output.setMuted(False)
        self._apply_effective_volume()
        self._update_volume_icon()
        self.volume_changed.emit(value)

    def _update_volume_icon(self):
        if self._muted or self.vol_slider.value() == 0:
            self.mute_btn.setIcon(
                _theme_icon("audio-volume-muted", QStyle.StandardPixmap.SP_MediaVolumeMuted)
            )
        else:
            self.mute_btn.setIcon(
                _theme_icon("audio-volume-high", QStyle.StandardPixmap.SP_MediaVolume)
            )

    def _on_state_changed(self, state: QMediaPlayer.PlaybackState):
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self.play_btn.setIcon(
                _theme_icon("media-playback-pause", QStyle.StandardPixmap.SP_MediaPause)
            )
        else:
            self.play_btn.setIcon(
                _theme_icon("media-playback-start", QStyle.StandardPixmap.SP_MediaPlay)
            )

    def _on_duration_changed(self, duration_ms: int):
        self._duration_ms = max(0, duration_ms)
        self.seek_slider.setRange(0, self._duration_ms)
        pos = self.player.position() if self.player is not None else 0
        self._update_time_label(pos)

    def _on_position_changed(self, pos_ms: int):
        if not self._is_scrubbing:
            self.seek_slider.setValue(pos_ms)
            self._update_time_label(pos_ms)

    def _on_slider_pressed(self):
        self._is_scrubbing = True

    def _on_slider_moved(self, pos_ms: int):
        self._update_time_label(pos_ms)

    def _on_slider_released(self):
        self._is_scrubbing = False
        self._seek_to(self.seek_slider.value())

    def _seek_to(self, pos_ms: int):
        if self.player is not None:
            self.player.setPosition(max(0, pos_ms))
        self._update_time_label(pos_ms)

    def seek_relative(self, delta_ms: int) -> bool:
        """Seek forward or backward by delta_ms milliseconds, clamped to [0, duration]."""
        if self.current_track is None or self.player is None:
            return False
        dur = self._duration_ms
        if dur <= 0 and self.current_track.duration > 0:
            dur = int(self.current_track.duration * 1000)
        cur = self.player.position()
        target = max(0, cur + int(delta_ms))
        if dur > 0:
            target = min(dur, target)
        self._seek_to(target)
        self.seek_slider.setValue(target)
        return True

    def _update_time_label(self, pos_ms: int):
        dur = self._duration_ms
        if dur <= 0 and self.current_track and self.current_track.duration > 0:
            dur = self.current_track.duration * 1000
        self.time_label.setText(f"{_fmt_ms(pos_ms)} / {_fmt_ms(dur)}")

    def _on_media_status_changed(self, status: QMediaPlayer.MediaStatus):
        if (
            status == QMediaPlayer.MediaStatus.EndOfMedia
            and self.auto_next_btn.isChecked()
            and self.current_track is not None
            and not getattr(self, "_shutting_down", False)
        ):
            self.next_requested.emit()

    def _on_error(self, _error, error_string: str):
        if self.current_track and error_string:
            self.track_label.set_full_text(
                f"Cannot preview {self.current_track.fmt}: {error_string}"
            )
