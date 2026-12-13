import pymupdf as fitz
import pytest
from PyQt5 import QtCore as C, QtWidgets as W, QtTest

from openrevu import visual_search as search
from openrevu.visual_match import Match, add_counts, find_matches, uncounted
from .test_gui import app, drag, win


def test_match_scope_seams_rotation_and_sensitivity():
    pdf = fitz.open()
    for _ in range(2):
        page = pdf.new_page(width=600, height=300)
        for x in (64, 510):
            page.draw_circle((x, 80), 10)
        page.draw_line((500, 80), (520, 80))
    for page in pdf:
        page.set_rotation(90)
    box = (204, 48, 236, 80)
    strict = find_matches(pdf, 0, box, [1], sensitivity=0)
    assert [(m.page, m.x, m.y) for m in strict] == [(1, 220, 64)]
    loose = find_matches(pdf, 0, box, [0, 1, 1], sensitivity=80)
    assert [(m.page, m.x, m.y) for m in loose] == [(i, 220, y) for i in (0, 1) for y in (64, 510)]
    with pytest.raises(ValueError, match='distinct'):
        find_matches(pdf, 0, (10, 10, 42, 42), [0])


def test_review_duplicate_suppression_undo_and_redo(win):
    doc = win.doc
    doc.add_count(0, (102, 100))
    rect = fitz.Rect(90, 90, 110, 110)
    matches = [Match(0, 100, 100, 1), Match(1, 100, 100, .99), Match(1, 101, 102, .95),
               Match(2, 100, 100, .9), Match(1, 140, 100, .8)]
    candidates = uncounted(doc, matches, rect)
    assert candidates == [matches[i] for i in (1, 3, 4)]
    review = search._Review(win, candidates, rect)
    assert not review.preview.pixmap().isNull()
    review._all(C.Qt.Unchecked)
    assert not review.apply.isEnabled()
    review._all(C.Qt.Checked)
    review.items.item(2).setCheckState(C.Qt.Unchecked)
    assert add_counts(doc, review.checked(), rect, 'Outlets') == 2
    assert doc.takeoff()[('count', 'ea')] == 3
    assert add_counts(doc, review.checked(), rect, 'Outlets') == 0
    assert doc.undo() and len(doc.markups()) == 1
    assert doc.redo() and sum(m.subject == 'Outlets' for m in doc.markups()) == 2


def test_failed_batch_restores_document_and_history(win, monkeypatch):
    doc = win.doc
    doc.add_count(0, (80, 100))
    assert doc.undo()
    place = doc.add_count

    def fail_second(page, *args, **kwargs):
        if page == 1:
            raise RuntimeError('failed placement')
        return place(page, *args, **kwargs)

    monkeypatch.setattr(doc, 'add_count', fail_second)
    matches = [Match(i, 100, 100, 1) for i in (0, 1)]
    with pytest.raises(RuntimeError, match='failed placement'):
        add_counts(doc, matches, fitz.Rect(90, 90, 110, 110), 'Lights')
    assert not doc.markups() and doc.redo() and len(doc.markups()) == 1


def test_picker_search_and_review(win, app, monkeypatch):
    for x in (100, 200):
        win.doc.doc[0].draw_circle((x, 200), 10)
    search.start_search(win)
    QtTest.QTest.keyClick(win.cv, C.Qt.Key_Escape)
    assert win.cv.tool == 'Select'
    calls = []

    def accept(dialog):
        calls.append(dialog.windowTitle())
        if isinstance(dialog, search._Review):
            dialog.items.item(1).setCheckState(C.Qt.Unchecked)
        return W.QDialog.Accepted

    monkeypatch.setattr(W.QDialog, 'exec_', accept)
    search.start_search(win)
    drag(win, 0, (84, 184), (116, 216))
    assert calls == [search._TITLE, 'Review symbol matches']
    assert win.cv.tool == 'Select'
    assert win.doc.takeoff() == {('count', 'ea'): 1}
    assert win.doc.undo() and not win.doc.markups()


def test_cancel_job(win):
    C.QTimer.singleShot(0, lambda: win.findChild(W.QProgressDialog).reject())
    assert search._run_search(win, source=0, rect=(50, 80, 180, 120), pages=[0, 1]) is None
    assert not win.doc.markups()
