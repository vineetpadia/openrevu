"""Menu entry point: start_search(main_window)."""
from __future__ import annotations

from .background import run_job

import pymupdf as fitz
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W

from .gui_ops import parse_pages
from .visual_match import add_counts, uncounted, worker

_TITLE = 'Visual symbol search'


def start_search(window):
    if not window._need_doc():
        return
    workspace = getattr(window, '_takeoff', None)
    if workspace:
        workspace._cancel()
    previous = getattr(window, '_symbol_picker', None)
    if previous:
        previous.cancel()
    window._symbol_picker = _Picker(window)


class _Picker(C.QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window, self.cv = window, window.cv
        window.set_tool('Rectangle')
        self.cv.installEventFilter(self)
        self.cv.viewport().installEventFilter(self)
        window.tabs.currentChanged.connect(self.cancel)
        window.statusBar().showMessage('Drag a tight box around one symbol, including a little background · Esc to cancel')
        self.cv.setFocus()

    def cancel(self):
        if self.window._symbol_picker is not self:
            return
        self.window._symbol_picker = None
        self.window.tabs.currentChanged.disconnect(self.cancel)
        self.cv.removeEventFilter(self)
        self.cv.viewport().removeEventFilter(self)
        if self.cv.tool == 'Rectangle':
            self.window.set_tool('Select')
        self.deleteLater()

    def eventFilter(self, obj, event):
        cv = self.cv
        if cv.tool != 'Rectangle' or (event.type() == C.QEvent.KeyPress and event.key() == C.Qt.Key_Escape):
            self.cancel()
        elif (event.type() == C.QEvent.MouseButtonRelease and event.button() == C.Qt.LeftButton
              and cv._start is not None and cv._pg is not None):
            page, start = cv._pg, cv._start
            point = cv._to_pdf(page, cv.mapToScene(event.pos()))
            end = cv._precision(page, point, event.modifiers(), start)
            self.cancel()
            try:
                rect = fitz.Rect(start, end).normalize() & cv.doc.doc[page].rect
                if min(rect.width, rect.height) < 4:
                    raise ValueError('Draw a larger box around the symbol.')
                _search(self.window, page, rect)
            except (ValueError, RuntimeError, OSError, IndexError) as exc:
                W.QMessageBox.warning(self.window, _TITLE, str(exc))
            return True
        return False


def _preview(page, box, size, context=False):
    clip = fitz.Rect(box)
    if context:
        margin = max(box.width, box.height)
        clip = (box + (-margin, -margin, margin, margin)) & page.rect
    scale = min(size / clip.width, size / clip.height)
    matrix = fitz.Matrix(scale, scale)
    pix = page.get_pixmap(matrix=matrix, clip=clip, annots=False)
    image = G.QImage(pix.samples_mv, pix.width, pix.height, pix.stride, G.QImage.Format_RGB888)
    result = G.QPixmap.fromImage(image)
    if context:
        r = box * matrix
        painter = G.QPainter(result)
        painter.setPen(G.QPen(G.QColor('#ec4a22'), 2))
        painter.drawRect(C.QRectF(r.x0 - pix.x, r.y0 - pix.y, r.width, r.height))
        painter.end()
    return result


def _search(window, page, rect):
    doc = window.doc
    dialog = W.QDialog(window, windowTitle=_TITLE)
    form = W.QFormLayout(dialog)
    sample = W.QLabel(alignment=C.Qt.AlignCenter)
    sample.setPixmap(_preview(doc.doc[page], rect, 120))
    form.addRow(sample)
    form.addRow(W.QLabel('Find symbols of the same size and orientation. Markups are ignored.'))
    scope = W.QComboBox()
    scope.addItems([f'Current page ({page + 1})', 'All pages', 'Page range'])
    pages = W.QLineEdit(placeholderText='e.g. 1-3,5', enabled=False)
    scope.currentIndexChanged.connect(lambda index: pages.setEnabled(index == 2))
    form.addRow('Search', scope)
    form.addRow('Pages', pages)
    sensitivity = W.QSpinBox(maximum=100, value=50, suffix='%')
    form.addRow('Sensitivity (higher finds more)', sensitivity)
    group = W.QLineEdit(window.cv.count_group or 'Count')
    form.addRow('Count group', group)
    buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
    buttons.button(W.QDialogButtonBox.Ok).setText('Search')
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    try:
        while dialog.exec_():
            try:
                selected = ([page] if scope.currentIndex() == 0 else range(doc.page_count)
                            if scope.currentIndex() == 1 else parse_pages(pages.text(), doc.page_count))
            except ValueError as exc:
                W.QMessageBox.warning(window, _TITLE, str(exc))
                continue
            matches = _run_search(window, source=page, rect=tuple(rect), pages=selected, sensitivity=sensitivity.value())
            if matches is None or window.doc is not doc:
                return
            matches = uncounted(doc, matches, rect)
            if not matches:
                W.QMessageBox.information(window, _TITLE, 'No uncounted matches. Try increasing sensitivity.')
                continue
            review = _Review(window, matches, rect)
            if review.exec_() and window.doc is doc:
                n = window._run(add_counts, doc, review.checked(), rect, group.text())
                if n is not None:
                    window.statusBar().showMessage(f'Added {n} count markers.')
            review.deleteLater()
            return
    finally:
        dialog.deleteLater()


def _run_search(window, **options):
    doc = window.doc
    return run_job(window, _TITLE, worker, doc._dump(), doc._password, options)


class _Review(W.QDialog):
    def __init__(self, window, matches, rect):
        super().__init__(window, windowTitle='Review symbol matches')
        self.doc, self.matches, self.rect = window.doc, matches, rect
        layout = W.QGridLayout(self)
        layout.addWidget(W.QLabel('Check the symbols to count. The original is included if in scope.'), 0, 0, 1, 2)
        self.items = W.QListWidget()
        self.items.setMinimumWidth(280)
        for m in matches:
            item = W.QListWidgetItem(f'Page {m.page + 1}    {m.score:.0%}    ({m.x:.0f}, {m.y:.0f}) pt', self.items)
            item.setCheckState(C.Qt.Checked)
        layout.addWidget(self.items, 1, 0)
        self.preview = W.QLabel(alignment=C.Qt.AlignCenter)
        self.preview.setFixedSize(324, 324)
        layout.addWidget(self.preview, 1, 1)
        bar = W.QDialogButtonBox(W.QDialogButtonBox.Cancel)
        self.apply = bar.addButton('Add counts', W.QDialogButtonBox.AcceptRole)
        bar.addButton('Check all', W.QDialogButtonBox.ActionRole).clicked.connect(lambda: self._all(C.Qt.Checked))
        bar.addButton('Clear all', W.QDialogButtonBox.ActionRole).clicked.connect(lambda: self._all(C.Qt.Unchecked))
        bar.accepted.connect(self.accept)
        bar.rejected.connect(self.reject)
        layout.addWidget(bar, 2, 0, 1, 2)
        self.items.currentRowChanged.connect(self._show)
        self.items.itemChanged.connect(self._update)
        self.items.setCurrentRow(0)
        self._update()

    def _show(self, index):
        m = self.matches[index]
        dx, dy = self.rect.width / 2, self.rect.height / 2
        box = fitz.Rect(m.x - dx, m.y - dy, m.x + dx, m.y + dy)
        try:
            self.preview.setPixmap(_preview(self.doc.doc[m.page], box, 320, context=True))
        except (ValueError, RuntimeError, IndexError):
            self.preview.setText('Preview unavailable')

    def checked(self):
        return [m for i, m in enumerate(self.matches) if self.items.item(i).checkState() == C.Qt.Checked]

    def _update(self):
        count = len(self.checked())
        self.apply.setText(f'Add counts ({count})')
        self.apply.setEnabled(bool(count))

    def _all(self, state):
        with C.QSignalBlocker(self.items):
            for i in range(len(self.matches)):
                self.items.item(i).setCheckState(state)
        self._update()
