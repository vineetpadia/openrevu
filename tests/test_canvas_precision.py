"""Interactions on the bare canvas (independent of window-level shortcuts)."""
import pytest

pytest.importorskip('PyQt5')
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QMenu

from openrevu.canvas import Canvas
from openrevu.core import Document
from openrevu.geometry import SnapIndex, constrain, intersection
from openrevu.selection import group_id


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def cv(app):
    d = Document()
    d.doc.new_page(width=400, height=400)
    c = Canvas(d)
    c.resize(600, 600)
    c.show()
    app.processEvents()
    yield c
    c.close()


def drag(cv, start, end, mods=Qt.NoModifier):
    a, b = [cv.mapFromScene(cv._to_scene(0, pt)) for pt in (start, end)]
    QTest.mousePress(cv.viewport(), Qt.LeftButton, mods, a)
    QTest.mouseMove(cv.viewport(), b)
    QTest.mouseRelease(cv.viewport(), Qt.LeftButton, mods, b)


def test_vectors_rotated_and_finite(cv):
    page = cv.doc._page(0)
    page.draw_line((10, 20), (100, 20))
    page.draw_line((60, 5), (60, 80))
    page.draw_rect((120, 120, 200, 180))
    page.set_rotation(90)
    index = SnapIndex(page)
    assert index.nearest((382, 59), 4) == ((380, 60), 'Intersection')
    assert index.nearest((281, 121), 4) == ((280, 120), 'Endpoint')
    assert index.nearest((370, 60), 4)[1] is None
    assert intersection(((1, 1), (2, 2)), ((3, 0), (3, 8))) is None
    assert constrain((1, 5), (11, 13)) == (10, 14)


def test_snap_toggle_cues_shift_and_alt(cv):
    page = cv.doc._page(0)
    page.draw_line((40, 80), (240, 80))
    page.draw_line((160, 60), (160, 100))
    cv.set_tool('Line')
    QTest.keyClick(cv, Qt.Key_F8)
    assert cv.snap_enabled
    assert cv._precision(0, (42, 80), Qt.NoModifier, show=True) == (40, 80)
    assert cv._cue is not None
    assert cv._precision(0, (42, 80), Qt.AltModifier) == (42, 80)
    assert cv._cue is None
    drag(cv, (41, 81), (161, 82))
    assert cv.doc.markups()[0].points() == [(40, 80), (160, 80)]
    QTest.keyClick(cv, Qt.Key_F8)
    drag(cv, (40, 40), (60, 180), Qt.ShiftModifier)
    assert cv.doc.markups()[1].points() == [(40, 40), (40, 180)]


def test_group_drag_history_save_and_delete(cv, tmp_path):
    d = cv.doc
    for x in [20, 120]:
        d.add_rect(0, (x, 20, x + 40, 60))
        drag(cv, (x + 20, 40), (x + 20, 40), Qt.ControlModifier)
    assert len(cv.selection) == 2
    QTest.keyClick(cv, Qt.Key_G, Qt.ControlModifier)
    key = group_id(cv.selected)
    assert key and all(group_id(m) == key for m in cv.selection)
    cv.select(None)
    drag(cv, (40, 40), (40, 60))
    assert [m.rect.y0 for m in cv.selection] == [39, 39]
    assert d.undo()
    cv.reload()
    assert [m.rect.y0 for m in cv.selection] == [19, 19]
    path = str(tmp_path / 'grouped.pdf')
    d.save(path)
    reopened = Document(path)
    assert [group_id(m) for m in reopened.markups()] == [key, key]
    cv.select(d.markups()[0])
    QTest.keyClick(cv, Qt.Key_G, Qt.ControlModifier | Qt.ShiftModifier)
    assert not any(map(group_id, cv.selection))
    QTest.keyClick(cv, Qt.Key_Delete)
    assert not d.markups()
    assert d.undo() and len(d.markups()) == 2


def test_marquee_alignment_nudge_and_toggle(cv):
    for x in [20, 100, 240]:
        cv.doc.add_rect(0, (x, x, x + 40, x + 40))
    drag(cv, (10, 10), (300, 300), Qt.ShiftModifier)
    assert len(cv.selection) == 3
    cv.align_selection('horizontal')
    cv.align_selection('top')
    QTest.keyClick(cv, Qt.Key_Down, Qt.ShiftModifier)
    assert [(m.rect.x0, m.rect.y0) for m in cv.selection] == [(19, 29), (129, 29), (239, 29)]
    drag(cv, (40, 40), (40, 40), Qt.ControlModifier)
    assert len(cv.selection) == 2


@pytest.mark.parametrize('rotation', [0, 90, 180, 270])
def test_area_vertex_handles_menu_remeasurement_and_undo(cv, rotation):
    page = cv.doc._page(0)
    page.set_cropbox((10, 20, 350, 340))
    page.set_rotation(rotation)
    cv.reload()
    cv.doc.add_area(0, [(40, 40), (120, 40), (120, 120)])
    cv.select(cv.doc.markups()[0])
    old = cv.selected.measurement()[1]
    drag(cv, (120, 120), (120, 200))
    assert cv.selected.measurement()[1] == pytest.approx(2 * old)
    assert cv.selected._children_markups()[0].comment == cv.doc.fmt(*cv.selected.measurement())
    menu = QMenu()
    cv.add_selection_actions(menu, (80, 40))
    assert menu.actions()[0].text() == 'Insert vertex'
    menu.actions()[0].trigger()
    assert cv.selected.points()[1] == (80, 40)
    drag(cv, (80, 40), (80, 40), Qt.AltModifier)
    assert len(cv.selected.points()) == 3
    assert cv.doc.undo()
    cv.reload()
    assert cv.selected.points()[1] == (80, 40)


def test_bad_vertex_edit_rolls_back_and_keeps_history(cv):
    cv.doc.add_length(0, [(40, 40), (120, 40)])
    cv.select(cv.doc.markups()[0])
    before = len(cv.doc._undo)
    assert not cv.set_vertices([(40, 40), (40, 40)])
    assert cv.doc.markups()[0].points() == [(40, 40), (120, 40)]
    assert len(cv.doc._undo) == before
