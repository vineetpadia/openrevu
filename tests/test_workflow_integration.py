from PyQt5 import QtWidgets as W
from .test_gui import app, win
from openrevu.background import apply_text, recognize, run_job
from openrevu.core import Scale
from openrevu.scale_prompt import confirm_boundary
from openrevu.reference import toggle_reference


def test_ocr_worker_and_history_without_tesseract(win):
    # All pages have native text, so the worker should not invoke Tesseract.
    assert run_job(win, 'OCR', recognize, win.doc._dump(), None) == {}
    assert apply_text(win.doc, {0: [(10, 10, 50, 20, 'sample')]}) == 1
    assert 'sample' in win.doc.doc[0].get_text()
    win.doc.undo()
    assert 'sample' not in win.doc.doc[0].get_text()


def test_mixed_scale_warning_and_viewport_removal(win, monkeypatch):
    doc = win.doc
    doc.add_viewport(0, (100, 100, 200, 200), Scale('ft', 1.0))
    monkeypatch.setattr(W.QMessageBox, 'question', lambda *a: W.QMessageBox.Cancel)
    assert not confirm_boundary(win.cv, doc, 0, [(30, 120), (300, 120)])
    assert confirm_boundary(win.cv, doc, 0, [(120, 120), (180, 120)])
    monkeypatch.setattr(W.QInputDialog, 'getItem', lambda *a: (a[3][0], True))
    win.remove_viewport()
    assert not doc.viewports
    win.undo()
    assert len(doc.viewports) == 1


def test_reference_restores_panels(win, app):
    win.left_dock.hide()
    for _ in range(2):
        toggle_reference(win)
        app.processEvents()
        assert win.right_dock.isHidden()
        assert abs(win.tabs.width() - win.reference.width()) < 10
        toggle_reference(win)
        app.processEvents()
        assert win.left_dock.isHidden() and not win.right_dock.isHidden()
