"""Cover art zoom dialog, clickable cover label, thumbnail, and ArtworkPanel."""

from __future__ import annotations

from PyQt6.QtCore import (
    QRect,
    QRectF,
    QSize,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QCursor,
    QDragEnterEvent,
    QDropEvent,
    QImage,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QTransform,
)
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)
from pathlib import Path
from riffle.player import ElidedLabel
from riffle.scanner import Track
from riffle.tag_editor import (
    ArtworkPayload,
    extract_track_artwork,
)
from riffle.ui.common import (
    _warning_theme_color,
    audit_artwork_warnings,
    format_size,
    ui_icon,
)
from typing import Optional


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

