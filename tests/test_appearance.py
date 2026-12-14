"""Offscreen checks for View menu themes and navigation."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pymupdf as fitz
import pytest

pytest.importorskip('PyQt5')
from PyQt5 import QtCore, QtTest, QtWidgets as W

from openrevu import gui


@pytest.fixture
def windows(monkeypatch, tmp_path):
    monkeypatch.setenv('OPENREVU_NO_SETTINGS', '1')
    app = W.QApplication.instance() or W.QApplication([])
    original = app.palette(), app.property('openrevu-theme')
    prefs = gui.Prefs()
    created = []
    class Window(gui.Main):
        def _build_menus(self):
            super()._build_menus()
            self.view_menu = next(a.menu() for a in self.menuBar().actions() if a.text().replace('&', '') == 'View')

    def create():
        w = Window(prefs=prefs)
        created.append(w)
        view = w.view_menu
        w.show()
        w.activateWindow()
        app.processEvents()
        return w, {a.text(): a for a in view.actions()}

    def attach(w):
        path = tmp_path / f'{w.tabs.count()}.pdf'
        with fitz.open() as pdf:
            for _ in range(4):
                pdf.new_page()
            pdf.save(path)
        w.open(str(path))
        app.processEvents()
        return w.cv

    yield create, attach
    for window in created:
        window.close()
        window.deleteLater()
    app.processEvents()
    app.setPalette(original[0])
    app.setProperty('openrevu-theme', original[1])


def test_theme_persists_and_recolors_without_changing_tools(windows):
    create, attach = windows
    w, view = create()
    cv = attach(w)
    light, dark = view['Theme'].menu().actions()
    assert light.isChecked()
    initial = w.tool_actions['Select'].icon().cacheKey()
    swatch = w.btn_stroke.styleSheet()
    dark.trigger()
    assert dark.isChecked() and not light.isChecked()
    assert w.tool_actions['Select'].icon().cacheKey() != initial
    assert w.btn_stroke.styleSheet() == swatch
    assert not cv.can_back and not cv.can_forward
    assert w.palette().window().color().lightness() < 100
    assert w.palette().windowText().color().lightness() > 180
    w.close()
    other, view = create()
    light, dark = view['Theme'].menu().actions()
    assert dark.isChecked()
    assert other.tool_actions['Select'].icon().cacheKey() != initial
    assert other.thumbs.palette().base().color().lightness() < 100
    light.trigger()
    assert other.tool_actions['Select'].icon().cacheKey() == initial
    assert other.palette().window().color().lightness() > 180


def test_view_actions_shortcuts_live_positions_and_branching(windows):
    create, attach = windows
    w, view = create()
    back, forward = view['Back'], view['Forward']
    assert not back.isEnabled() and not forward.isEnabled()
    cv = attach(w)
    cv.set_zoom(2.5)
    cv.horizontalScrollBar().setValue(81)
    cv.verticalScrollBar().setValue(103)
    assert not back.isEnabled()
    origin = cv._view()
    cv.goto_page(2, 25)
    assert back.isEnabled() and not forward.isEnabled()
    cv.set_zoom(2)
    cv.verticalScrollBar().setValue(cv.verticalScrollBar().value() + 51)
    live = cv._view()
    QtTest.QTest.keyClick(cv, QtCore.Qt.Key_Left, QtCore.Qt.AltModifier)
    assert cv._view() == origin
    assert forward.isEnabled() and not back.isEnabled()
    QtTest.QTest.keyClick(cv, QtCore.Qt.Key_Right, QtCore.Qt.AltModifier)
    assert cv._view() == live
    back.trigger()
    cv.goto_page(1)
    cv.goto_page(1)
    assert not forward.isEnabled()
    back.trigger()
    assert cv._view() == origin and not back.isEnabled()


def test_history_is_per_tab_and_cleared_on_layout_reload(windows):
    create, attach = windows
    w, view = create()
    first = attach(w)
    first.goto_page(1)
    second = attach(w)
    assert not view['Back'].isEnabled()
    second.goto_page(3)
    view['Back'].trigger()
    assert view['Forward'].isEnabled()
    w.tabs.setCurrentWidget(first)
    assert view['Back'].isEnabled() and not view['Forward'].isEnabled()
    first.reload()
    assert not view['Back'].isEnabled()
    w.close_tab(0)
    view['Forward'].trigger()
    assert second.current_page() == 3
    w.close_tab(0)
    assert not view['Back'].isEnabled() and not view['Forward'].isEnabled()
