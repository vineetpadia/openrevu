"""Regression tests for clipped pages and anchored zoom (inspired by mdouglass95's fork)."""
from types import SimpleNamespace

import pytest

pytest.importorskip('PyQt5')
from PyQt5 import QtCore, QtGui, QtTest, QtWidgets as W

from openrevu.canvas import BACKDROP_PX, ZOOM_MAX, Canvas
from openrevu.core import Document
from openrevu.reference import Reference, ReferenceCanvas


@pytest.fixture(scope='module')
def app():
    return W.QApplication.instance() or W.QApplication([])


@pytest.fixture
def cv(app):
    doc = Document()
    doc.doc.new_page(width=1100, height=800)
    page = doc.doc.new_page(width=900, height=700)
    page.draw_rect((398, 298, 402, 302), fill=(0, 0, 0))
    page.set_rotation(90)
    view = Canvas(doc)
    view.resize(520, 400)
    view.show()
    app.processEvents()
    view.centerOn(view._to_scene(1, (400, 400)))
    yield view
    view.close()


def wheel(view, pos, delta=120):
    event = QtGui.QWheelEvent(QtCore.QPointF(pos), QtCore.QPointF(view.viewport().mapToGlobal(pos)),
                              QtCore.QPoint(), QtCore.QPoint(0, delta), QtCore.Qt.NoButton,
                              QtCore.Qt.ControlModifier, QtCore.Qt.NoScrollPhase, False)
    W.QApplication.sendEvent(view.viewport(), event)


def assert_anchor(view, pos, point):
    at = view.viewportTransform().map(view._to_scene(1, point))
    assert (at.x(), at.y()) == pytest.approx((pos.x(), pos.y()), abs=1)


def test_large_sheet_detail_scale_position_and_eviction(cv, monkeypatch):
    monkeypatch.setattr(Canvas, 'devicePixelRatioF', lambda self: 2.0)
    render = cv.doc.render

    def bounded_render(i, scale, clip=None):
        bounds = clip if clip is not None else cv.doc._page(i).rect
        budget = BACKDROP_PX if clip is None else 520 * 400 * 1.5 ** 2 * 4
        assert bounds.width * bounds.height * scale ** 2 <= budget + 1
        return render(i, scale, clip)

    monkeypatch.setattr(cv.doc, 'render', bounded_render)
    pos = cv.viewport().rect().center()
    point = cv._to_pdf(1, cv.mapToScene(pos))
    cv.set_zoom(ZOOM_MAX)
    assert_anchor(cv, pos, point)
    detail = cv._detail[1]
    assert detail.pixmap().devicePixelRatio() == 2
    # Black square centred at displayed (400,400) after rotation. Check actual pixels.
    local = detail.mapFromScene(cv._to_scene(1, (400, 400))) * 2
    assert detail.pixmap().toImage().pixelColor(local.toPoint()).lightness() == 0
    for bar in (cv.horizontalScrollBar(), cv.verticalScrollBar()):
        bar.setValue(bar.value() + 10)
        assert cv._detail[1] is detail
        bar.setValue(bar.value() + 600)
        assert detail.scene() is None
        detail = cv._detail[1]
        assert detail.sceneBoundingRect().contains(cv.mapToScene(cv.viewport().rect()).boundingRect())
    backdrop = cv._pix[1]
    cv.invalidate([1])
    assert detail.scene() is None and backdrop.scene() is None
    cv.goto_page(0)
    assert set(cv._pix) == set(cv._detail) == {0}


def test_wheel_preview_and_settle(cv, monkeypatch):
    pos = QtCore.QPoint(140, 100)
    point = cv._to_pdf(1, cv.mapToScene(pos))
    renders = []
    render = cv.doc.render
    monkeypatch.setattr(cv.doc, 'render', lambda *args: renders.append(args) or render(*args))
    changed = QtTest.QSignalSpy(cv.zoom_changed)
    for _ in range(10):
        wheel(cv, pos)
        assert_anchor(cv, pos, point)
    assert not renders and not changed and not cv.transform().isIdentity()
    assert changed.wait(1000)
    assert len(changed) == 1 and cv.zoom == pytest.approx(1.25 * 1.15 ** 10)
    assert cv.transform().isIdentity() and len(renders) == len(cv._pix) + len(cv._detail)
    assert_anchor(cv, pos, point)
    cv.fit_page()
    W.QApplication.processEvents()  # allow the horizontal scrollbar to disappear
    assert cv.current_page() == 1
    assert cv.viewport().rect().contains(cv.mapFromScene(cv._rects[1]).boundingRect())


def test_edit_flushes_preview_preserving_selection_and_hits(cv):
    cv.doc.add_rect(1, (380, 380, 420, 420))
    cv.select(cv.doc.markups()[0])
    selected = cv.selected
    cv.set_hits([(1, selected.rect)])
    cv.set_tool('Line')
    cv.set_snap_enabled(True)
    cv._precision(1, (400, 400), QtCore.Qt.NoModifier, show=True)
    assert cv._snap_index is not None
    wheel(cv, QtCore.QPoint(130, 180), -120)
    cv.invalidate([1])
    assert not cv._settle_timer.isActive() and cv.transform().isIdentity()
    assert cv._snap_index is cv._cue is None
    assert cv.selected is selected and cv._overlay
    assert cv._hit_items[0].rect() == cv._srect(1, selected.rect)


def test_linked_views_transfer_only_settled_scrollbars(cv, app):
    other = ReferenceCanvas(cv.doc)
    other.resize(cv.size())
    other.show()
    app.processEvents()
    ref = SimpleNamespace(busy=False, link=W.QCheckBox(checked=True))
    ref.transfer = lambda src, dest: Reference.transfer(ref, src, dest)
    for src, dest in ((cv, other), (other, cv)):
        for signal in (src.horizontalScrollBar().valueChanged, src.verticalScrollBar().valueChanged, src.zoom_changed):
            signal.connect(lambda _, a=src, b=dest: ref.transfer(a, b))
    ref.transfer(cv, other)

    def state(view):
        return view.zoom, view.horizontalScrollBar().value(), view.verticalScrollBar().value()

    for src, dest in ((cv, other), (other, cv)):
        before = state(dest)
        wheel(src, QtCore.QPoint(140, 110))
        assert state(dest) == before
        src._settle_wheel_zoom()
        assert state(src) == state(dest) != before
    other.close()
