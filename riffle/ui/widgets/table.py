"""Inline tag autocomplete delegate and TrackTableView."""

from __future__ import annotations

import json

from PyQt6.QtCore import (
    QEvent,
    QItemSelection,
    QItemSelectionModel,
    QMimeData,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QPoint,
    QStringListModel,
    QTimer,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QDrag,
    QDragEnterEvent,
    QDropEvent,
    QMouseEvent,
    QPainter,
    QPalette,
)
from PyQt6.QtWidgets import (
    QAbstractItemDelegate,
    QAbstractItemView,
    QApplication,
    QCompleter,
    QLineEdit,
    QStyle,
    QStyleOptionViewItem,
    QStyledItemDelegate,
    QTableView,
    QWidget,
)
from pathlib import Path
from riffle.scanner import SUPPORTED_EXTENSIONS
from riffle.ui.common import RIFFLE_TRACKS_MIME
from typing import (
    Callable,
    Optional,
)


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

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex):
        view = option.widget if isinstance(option.widget, QAbstractItemView) else self.parent()
        is_current = isinstance(view, QAbstractItemView) and view.currentIndex() == index
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        has_focus = bool(option.state & QStyle.StateFlag.State_HasFocus)

        opt = QStyleOptionViewItem(option)
        opt.state &= ~QStyle.StateFlag.State_HasFocus
        active_purple = QColor(147, 93, 201) if has_focus else QColor(174, 103, 245)
        if is_current and is_selected:
            pal = QPalette(opt.palette)
            pal.setColor(QPalette.ColorRole.Highlight, active_purple)
            pal.setColor(QPalette.ColorRole.HighlightedText, QColor(255, 255, 255))
            opt.palette = pal

        super().paint(painter, opt, index)

        if not is_current or is_selected:
            return

        rect = option.rect.adjusted(1, 1, -1, -1)
        if rect.width() <= 0 or rect.height() <= 0:
            return

        painter.save()
        wash = QColor(active_purple)
        wash.setAlpha(48 if has_focus else 26)
        painter.fillRect(option.rect, wash)
        painter.restore()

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
        self._press_index: QPersistentModelIndex = QPersistentModelIndex()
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
        if (
            model is None
            or sel_model is None
            or not self._press_index.isValid()
            or self._press_index.model() is not model
        ):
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
        if (
            self._drag_mode != "select"
            or self._last_drag_pos is None
            or not (QApplication.mouseButtons() & Qt.MouseButton.LeftButton)
        ):
            self._drag_mode = ""
            self._last_drag_pos = None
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

    def focusOutEvent(self, event):
        self._autoscroll_timer.stop()
        if self._drag_mode == "select":
            self._drag_mode = ""
            self._last_drag_pos = None
        super().focusOutEvent(event)

    def mousePressEvent(self, event: QMouseEvent):
        self._autoscroll_timer.stop()
        self._drag_mode = ""
        self._press_pos = None
        self._press_index = QPersistentModelIndex()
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
        self._press_index = QPersistentModelIndex(idx)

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
        self.pressed.emit(idx)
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
            press_idx = QModelIndex(self._press_index)
            if (
                self._pending_collapse_on_release
                and press_idx.isValid()
                and press_idx.model() is self.model()
                and self.selectionModel() is not None
            ):
                self.selectionModel().setCurrentIndex(
                    press_idx,
                    QItemSelectionModel.SelectionFlag.ClearAndSelect
                    | QItemSelectionModel.SelectionFlag.Rows,
                )
            self._drag_mode = ""
            self._press_pos = None
            self._press_index = QPersistentModelIndex()
            self._pending_collapse_on_release = False
            self._last_drag_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        self._autoscroll_timer.stop()
        self._drag_mode = ""
        self._press_pos = None
        self._press_index = QPersistentModelIndex()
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

    _HORIZONTAL_SCROLL_SINGLE_STEP = 20

    def updateGeometries(self):
        super().updateGeometries()
        if self.horizontalScrollMode() == QAbstractItemView.ScrollMode.ScrollPerPixel:
            self.horizontalScrollBar().setSingleStep(self._HORIZONTAL_SCROLL_SINGLE_STEP)

