"""View menu additions inspired by mdouglass95's OpenRevu fork (theme.py,
view_history.py and gui/menus.py). Keep OpenRevu's existing layout and controls.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from PyQt5 import QtCore, QtGui, QtWidgets as W

from . import icons
from .canvas import Canvas


@dataclass(frozen=True)
class _View:
    page: int
    zoom: float
    x: int
    y: int


class HistoryCanvas(Canvas):
    """Record explicit jumps, not incidental scroll/zoom updates or document edits."""

    history_changed = QtCore.pyqtSignal()

    def __init__(self, doc):
        super().__init__(doc)
        self._past = deque(maxlen=100)
        self._future = deque(maxlen=100)

    def _view(self):
        self._settle_wheel_zoom()
        return _View(self.current_page(), self.zoom, self.horizontalScrollBar().value(),
                     self.verticalScrollBar().value())

    def goto_page(self, i, y_offset=0.0):
        origin = self._view()
        super().goto_page(i, y_offset)
        if origin != self._view():
            self._past.append(origin)
            self._future.clear()
            self.history_changed.emit()

    def reload(self):
        # Structural edits can change page numbering even without changing page count.
        self._past.clear()
        self._future.clear()
        super().reload()
        self.history_changed.emit()

    @property
    def can_back(self):
        return bool(self._past)

    @property
    def can_forward(self):
        return bool(self._future)

    def back(self):
        self._move_view(self._past, self._future)

    def forward(self):
        self._move_view(self._future, self._past)

    def _move_view(self, source, dest):
        if not source:
            return
        dest.append(self._view())  # include any scrolling/zooming since the jump
        target = source.pop()
        if self.zoom != target.zoom:
            self.set_zoom(target.zoom)
        self.horizontalScrollBar().setValue(target.x)
        self.verticalScrollBar().setValue(target.y)
        self._cur_page = target.page
        self.render_visible()
        self.page_changed.emit(target.page)
        self.history_changed.emit()


@dataclass(frozen=True)
class _Theme:
    chrome: str
    panel: str
    raised: str
    border: str
    text: str
    muted: str
    accent: str
    hover: str
    checked: str
    ink: str
    blue: str


_LIGHT = _Theme('#eef1f5', '#ffffff', '#e3e8ef', '#bec9d7', '#202834', '#586779',
                '#1b65b1', '#e6eefb', '#cfe2ff', icons.INK, icons.BLUE)
_DARK = _Theme('#292e36', '#20252c', '#353d48', '#495567', '#e6ebf2', '#a4afbf',
               '#275f9e', '#3b4757', '#304e70', '#dce5ef', '#80bfff')
_THEMES = {'light': _LIGHT, 'dark': _DARK}


def _palette(t):
    P = QtGui.QPalette
    p = P()
    for role, color in ((P.Window, t.chrome), (P.WindowText, t.text), (P.Base, t.panel),
                        (P.AlternateBase, t.chrome), (P.Text, t.text), (P.Button, t.raised),
                        (P.ButtonText, t.text), (P.Highlight, t.accent), (P.HighlightedText, '#ffffff'),
                        (P.ToolTipBase, t.raised), (P.ToolTipText, t.text), (P.Link, t.blue),
                        (P.PlaceholderText, t.muted), (P.Light, t.raised), (P.Midlight, t.border),
                        (P.Mid, t.border), (P.Dark, t.border), (P.Shadow, t.panel)):
        p.setColor(role, QtGui.QColor(color))
    for role in (P.Text, P.WindowText, P.ButtonText):
        p.setColor(P.Disabled, role, QtGui.QColor(t.muted))
    return p


def tool_icon(name, size=24, color=None):
    """Use the active palette also for actions created later, e.g. context menus."""
    app = W.QApplication.instance()
    theme = _THEMES.get(app.property('openrevu-theme'), _LIGHT)
    return icons.tool_icon(name, size, color or (theme.blue if name in icons.MEASURE_TOOLS else theme.ink))


def _refresh_icons(window, t):
    # Only replace our own cached SVG icons, never PDF thumbnails or colour chips.
    known = {icon.cacheKey(): (name, size) for (name, size, color), icon in icons._cache.items()
             if color in (_LIGHT.ink, _LIGHT.blue, _DARK.ink, _DARK.blue)}
    for widget in window.findChildren(W.QAction) + window.findChildren(W.QPushButton):
        key = widget.icon().cacheKey()
        if key in known:
            widget.setIcon(tool_icon(*known[key]))
    tree = window.chest_tree
    for i in range(tree.topLevelItemCount()):
        group = tree.topLevelItem(i)
        for j in range(group.childCount()):
            item = group.child(j)
            key = item.icon(0).cacheKey()
            if key in known:
                item.setIcon(0, tool_icon(*known[key]))

    # The side tabs are already rotated, and the colour labels are pixmaps.
    def tint(pm):
        painter = QtGui.QPainter(pm)
        painter.setCompositionMode(QtGui.QPainter.CompositionMode_SourceIn)
        painter.fillRect(pm.rect(), QtGui.QColor(t.ink))
        painter.end()
        return pm

    for tabs in (window.left_tabs, window.right_tabs):
        for i in range(tabs.count()):
            tabs.setTabIcon(i, QtGui.QIcon(tint(tabs.tabIcon(i).pixmap(tabs.iconSize()))))
    if hasattr(window, 'props_bar'):
        for label in window.props_bar.findChildren(W.QLabel):
            if label.pixmap() is not None:
                label.setPixmap(tint(label.pixmap().copy()))


def prepare(prefs):
    """Set the palette before any child widgets or toolbar icons are created."""
    app = W.QApplication.instance()
    name = prefs.get('theme', 'light')
    if not isinstance(name, str) or name not in _THEMES:
        name = 'light'
    if app.property('openrevu-theme') != name:
        app.setProperty('openrevu-theme', name)
        app.setPalette(_palette(_THEMES[name]))


def _apply(window, base_style, name):
    t = _THEMES[name]
    app = W.QApplication.instance()
    changed = app.property('openrevu-theme') != name
    if changed:
        app.setProperty('openrevu-theme', name)
        app.setPalette(_palette(t))
    window.setStyleSheet(base_style + f'''
        QDockWidget::title {{ background: {t.raised}; color: {t.text}; }}
        QToolButton:hover, QTabBar::tab:hover {{ background: {t.hover}; }}
        QToolButton:checked {{ background: {t.checked}; border-color: {t.blue}; }}
        QToolBar#PropertiesBar QToolButton[popupMode="2"] {{ color: {_LIGHT.ink}; }}
        QTabBar::tab:selected {{ background: {t.checked}; }}
        QToolBar::separator {{ background: {t.border}; width: 1px; margin: 4px; }}
        QMenu {{ background: {t.panel}; border: 1px solid {t.border}; }}
        QMenu::item:selected {{ background: {t.accent}; color: white; }}
    ''')
    window.p_info.setStyleSheet(f'color: {t.muted};')
    for label in window.start.findChildren(W.QLabel):
        if 'color:' in label.styleSheet():
            label.setStyleSheet(f'color: {t.muted};' + (' font-size: 14px;' if 'font-size' in label.styleSheet() else ''))
    if changed:
        _refresh_icons(window, t)


def install(window, view_menu):
    """Install once at the end of Main._build_menus, before documents are attached."""
    view_menu.addSeparator()
    back = view_menu.addAction('Back', lambda: window.cv and window.cv.back(), QtGui.QKeySequence('Alt+Left'))
    forward = view_menu.addAction('Forward', lambda: window.cv and window.cv.forward(), QtGui.QKeySequence('Alt+Right'))

    def sync():
        cv = window.cv
        back.setEnabled(bool(cv and cv.can_back))
        forward.setEnabled(bool(cv and cv.can_forward))

    active = None

    def switch_tab():
        nonlocal active
        if active is not None:
            active.history_changed.disconnect(sync)
        active = window.cv
        if active is not None:
            active.history_changed.connect(sync)
        sync()

    window.tabs.currentChanged.connect(switch_tab)
    switch_tab()
    view_menu.addSeparator()
    menu = view_menu.addMenu('Theme')
    group = W.QActionGroup(menu)
    base_style = window.styleSheet()
    saved = window.prefs.get('theme', 'light')
    if not isinstance(saved, str) or saved not in _THEMES:
        saved = 'light'

    def choose(action):
        name = action.data()
        _apply(window, base_style, name)
        window.prefs.set('theme', name)

    for name in _THEMES:
        action = menu.addAction(name.title())
        action.setData(name)
        action.setCheckable(True)
        group.addAction(action)
        action.setChecked(name == saved)
    group.triggered.connect(choose)
    _apply(window, base_style, saved)
