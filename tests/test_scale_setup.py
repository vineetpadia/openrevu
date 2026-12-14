"""Shared scale choices, page targets and viewport management."""
import pytest

from openrevu.core import Document, Scale
from openrevu.scale_setup import PRESETS, describe, is_calibrated, set_viewport_scale, update_scale_labels


@pytest.fixture
def doc():
    d = Document()
    for _ in range(3):
        d.doc.new_page()
    yield d
    d.clear_history()


@pytest.fixture
def app():
    W = pytest.importorskip('PyQt5.QtWidgets')
    return W.QApplication.instance() or W.QApplication([])


def test_preset_dimensions():
    for name, sc in PRESETS.items():
        assert describe(sc) == name
    assert PRESETS['Architectural · 1/4″ = 1′'].length([(0, 0), (18, 0)]) == 1
    assert PRESETS['Engineering · 1″ = 50′'].length([(0, 0), (72, 0)]) == 50
    assert PRESETS['Metric · 1:100 (m)'].length([(0, 0), (72, 0)]) == pytest.approx(2.54)


def test_status_and_explicit_paper_scale(doc, app):
    from types import SimpleNamespace
    from PyQt5.QtWidgets import QLabel
    window = SimpleNamespace(lbl_scale=QLabel(), scale_lbl=QLabel())
    doc.add_viewport(0, (0, 0, 10, 10), Scale('m', 1))
    update_scale_labels(window, doc, 0)
    assert 'UNCALIBRATED' in window.lbl_scale.text() and 'background' in window.lbl_scale.styleSheet()
    assert 'Viewports on this page: 1' in window.scale_lbl.text()
    doc.set_scale(Scale(), page=0)
    update_scale_labels(window, doc, 0)
    assert 'Calibrated' in window.lbl_scale.text() and 'background' not in window.lbl_scale.styleSheet()
    assert not is_calibrated(doc, 1)
    doc.set_scale(Scale())
    assert is_calibrated(doc, 1)
    assert doc.undo() and not is_calibrated(doc, 1)
    assert doc.redo() and is_calibrated(doc, 1)


def test_explicit_default_survives_reopen_and_insert(doc, tmp_path):
    doc.set_scale(Scale())
    path = str(tmp_path / 'explicit.pdf')
    doc.save(path)
    assert is_calibrated(Document(path), 0)
    other = Document()
    other.doc.new_page()
    other.insert_pdf(path)
    assert not is_calibrated(other, 0) and is_calibrated(other, 1)


def test_preset_range_and_cancel(doc, app, monkeypatch):
    from PyQt5 import QtWidgets as W
    from openrevu.gui_ops import DocumentOps
    from types import SimpleNamespace
    from openrevu.scale_prompt import scale_targets

    class Owner(DocumentOps):
        cv = SimpleNamespace(current_page=lambda: 0)

        def _need_doc(self):
            return True

        def _run(self, fn, *args, msg=None, **kwargs):
            fn(*args, **kwargs)

    win = Owner()
    win.doc = doc
    metric = 'Metric · 1:50 (m)'
    monkeypatch.setattr(W.QInputDialog, 'getItem', lambda p, t, l, items, *a: (metric if metric in items else items[-1], True))
    monkeypatch.setattr(W.QInputDialog, 'getText', lambda *a, **k: ('2-3,3', True))
    win.scale_preset()
    assert doc.page_scales == {1: PRESETS[metric], 2: PRESETS[metric]}
    assert doc.undo() and not doc.page_scales
    monkeypatch.setattr(W.QInputDialog, 'getText', lambda *a, **k: ('1-4', True))
    monkeypatch.setattr(W.QMessageBox, 'warning', lambda *a: None)
    assert scale_targets(None, doc, 0) is None
    monkeypatch.setattr(W.QInputDialog, 'getText', lambda *a, **k: ('1', False))
    assert scale_targets(None, doc, 0) is None


def test_viewport_manager_selection(doc, app, monkeypatch):
    from PyQt5 import QtWidgets as W
    from openrevu.scale_prompt import scale_manager
    doc.set_scale(Scale('m', 1), page=1)
    doc.add_viewport(0, (0, 0, 100, 100), Scale('ft', 1))
    doc.add_viewport(1, (0, 0, 100, 100), Scale('m', 2))

    def select(dialog):
        tree = dialog.findChild(W.QTreeWidget)
        button = next(b for b in dialog.findChildren(W.QPushButton) if 'Viewport presets' in b.text())
        tree.setCurrentItem(tree.topLevelItem(0))
        assert not button.isEnabled()
        tree.setCurrentItem(tree.topLevelItem(2))
        button.click()
    monkeypatch.setattr(W.QDialog, 'exec_', select)
    assert scale_manager(None, doc, 0) == ('preset', 1)


def test_edit_preserves_order_recalculates_and_undoes(doc):
    doc.add_viewport(1, (0, 0, 100, 100), Scale('m', 1))
    doc.add_viewport(1, (50, 0, 100, 100), Scale('ft', 2))
    for x in (10, 60):
        doc.add_length(1, [(x, 20), (x + 20, 20)])
    old = doc.takeoff()
    set_viewport_scale(doc, 0, Scale('cm', 3), recalculate=True)
    assert doc.takeoff() == {('length', 'cm'): 60, ('length', 'ft'): 40}
    assert doc.undo() and doc.takeoff() == old
    assert doc.viewports[0][2] == Scale('m', 1)
