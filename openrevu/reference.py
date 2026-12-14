"""Pin an open drawing alongside the editable tab; no duplicate PDF or undo state."""
from PyQt5 import QtCore, QtWidgets as W
from .canvas import Canvas


class ReferenceCanvas(Canvas):
    def __init__(self, doc):
        super().__init__(doc)
        self.set_tool('Pan')
        self.setContextMenuPolicy(QtCore.Qt.NoContextMenu)

    def keyPressEvent(self, event):
        W.QGraphicsView.keyPressEvent(self, event)

    def mouseDoubleClickEvent(self, event):
        event.accept()

    def _follow_link(self, pno, pt):
        pass


class Reference(W.QWidget):
    def __init__(self, window):
        super().__init__()
        self.hide()
        self.setObjectName('reference')
        self.main = window
        self.source = self.target = self.view = None
        self.connections = []
        self.busy = False
        self.link = W.QCheckBox('Sync pan and zoom', checked=True)
        self.link.toggled.connect(self.sync)
        self.label = W.QLabel()
        self.label.setMinimumWidth(0)
        self.label.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        self.layout_box = W.QVBoxLayout(self)
        self.layout_box.setContentsMargins(0, 0, 0, 0)
        bar = W.QHBoxLayout()
        bar.addWidget(self.label, 1)
        bar.addWidget(self.link)
        self.layout_box.addLayout(bar)
        close = W.QToolButton(text='×', toolTip='Close split view (F6)')
        close.clicked.connect(self.close)
        bar.addWidget(close)
        self.split = W.QSplitter(QtCore.Qt.Horizontal)
        self.split.addWidget(window.takeCentralWidget())
        self.split.addWidget(self)
        self.split.setChildrenCollapsible(False)
        window.setCentralWidget(self.split)
        window.tabs.currentChanged.connect(self.bind)

    def closeEvent(self, event):
        self.visibility(False)
        super().closeEvent(event)

    def visibility(self, visible):
        if visible and self.main.cv and not self.view:
            self.restore = [d for d in (self.main.left_dock, self.main.right_dock) if not d.isHidden()]
            for dock in self.restore:
                dock.hide()
            self.source = self.main.cv
            self.view = ReferenceCanvas(self.source.doc)
            self.layout_box.addWidget(self.view)
            self.label.setText('Reference · ' + self.main._title())
            self.label.setToolTip(self.label.text())
            self.show()
            self.split.setSizes([self.main.width() // 2] * 2)
            self.bind()
        elif not visible and self.view:
            self.disconnect_views()
            for dock in self.restore:
                dock.show()
            if self.view:
                self.view.deleteLater()
            self.view = self.target = self.source = None

    def disconnect_views(self):
        for signal, fn in self.connections:
            signal.disconnect(fn)
        self.connections.clear()

    def bind(self, *_):
        self.disconnect_views()
        self.target = self.main.cv
        if not self.view or not self.target:
            return
        for src, dest in ((self.target, self.view), (self.view, self.target)):
            for signal in (src.horizontalScrollBar().valueChanged, src.verticalScrollBar().valueChanged, src.zoom_changed):
                fn = lambda _, a=src, b=dest: self.transfer(a, b)
                signal.connect(fn)
                self.connections.append((signal, fn))
        self.sync()

    def refresh(self):
        if self.view and self.source is self.main.cv:
            self.busy = True
            try:
                self.view.reload()
            finally:
                self.busy = False
            self.sync()

    def sync(self):
        if self.view and self.target:
            self.transfer(self.target, self.view)

    def transfer(self, src, dest):
        # Preview transforms and intermediate layout scrolls aren't PDF positions.
        # zoom_changed triggers a single transfer once the anchor is restored.
        if self.busy or src._zooming or dest._zooming or not self.link.isChecked() or not src._rects or not dest._rects:
            return
        self.busy = True
        try:
            if dest.zoom != src.zoom:
                dest.set_zoom(src.zoom)
            top = src.verticalScrollBar().value()
            i = next((i for i, r in enumerate(src._rects) if r.bottom() >= top), len(src._rects) - 1)
            a, b = src._rects[i], dest._rects[min(i, len(dest._rects) - 1)]
            dest.verticalScrollBar().setValue(round(b.top() + (top - a.top()) * b.height() / a.height()))
            dest.horizontalScrollBar().setValue(round(src.horizontalScrollBar().value() + b.left() - a.left()))
        finally:
            self.busy = False


def toggle_reference(window):
    if not window._need_doc():
        return
    if not hasattr(window, 'reference'):
        window.reference = Reference(window)
    if window.reference.view:
        window.reference.close()
    else:
        window.reference.visibility(True)
