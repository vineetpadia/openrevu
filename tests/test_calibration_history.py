"""Calibration edits, takeoff consistency and bounded history."""
import gc
import math
import tempfile

import pymupdf as fitz
import pytest

from openrevu.core import DEPTH_KEY, Document, Scale


@pytest.fixture
def doc():
    d = Document()
    d.doc.new_page()
    d.doc.new_page()
    d.set_scale(Scale("ft", 1))
    yield d
    d.clear_history()


def labels(d):
    return [m.comment for m in d.markups(include_children=True) if m.subject == "Label"]


def test_keep_then_recalculate_scope_and_undo(doc):
    d = doc
    for p in (0, 1):
        d.add_length(p, [(10, 10), (30, 10)])
    d.set_scale(Scale("in", 2), page=1)  # explicitly keep existing measurements (default)
    assert d.takeoff() == {("length", "ft"): 40}
    assert labels(d) == ["20.00 ft", "20.00 ft"]
    steps = len(d._undo)
    d.set_scale(Scale("m", 0.5))
    assert d.recalculate_measurements() == 1  # page 1 retains its override AND earlier kept value
    assert len(d._undo) == steps + 1
    assert labels(d) == ["10.00 m", "20.00 ft"]
    assert d.undo() and d.scale == Scale("ft", 1)
    assert labels(d) == ["20.00 ft", "20.00 ft"]
    assert d.redo() and d.takeoff() == {("length", "m"): 10, ("length", "ft"): 20}
    d.set_scale(Scale("cm", 2), reset_pages=True, recalculate=True)
    assert not d.page_scales and d.takeoff() == {("length", "cm"): 80}
    assert d.undo() and labels(d) == ["10.00 m", "20.00 ft"]


def test_viewport_add_remove_respects_centroid_nesting_and_kept_values(doc):
    d = doc
    for x in (30, 70, 150):
        d.add_length(0, [(x - 20, 10), (x + 20, 10)])
    d.set_scale(Scale("in", 1))  # keep old lengths
    d.add_viewport(0, (20, 0, 100, 100), Scale("m", .1))
    assert d.recalculate_measurements([0]) == 2
    assert labels(d) == ["40.00 ft", "4.00 m", "4.00 m"]
    d.add_viewport(0, (25, 0, 35, 100), Scale("cm", 2), recalculate=True)
    assert d.takeoff() == {("length", "ft"): 40, ("length", "m"): 4, ("length", "cm"): 80}
    d.remove_viewport(0, recalculate=True)
    assert d.takeoff() == {("length", "ft"): 40, ("length", "in"): 40, ("length", "cm"): 80}
    assert d.undo() and len(d.viewports) == 2
    d.remove_viewport(1)
    assert d.recalculate_measurements([0]) == 1
    assert d.takeoff() == {("length", "ft"): 40, ("length", "m"): 8}


def test_all_geometry_depth_and_roundtrip(doc, tmp_path):
    d = doc
    d.rotate_pages([0], 90)
    d.add_length(0, [(10, 10), (13, 10), (13, 14)], label=False)
    d.add_perimeter(0, [(10, 10), (13, 10), (13, 14)])
    d.add_rect_area(0, (20, 20, 50, 40), cutouts=[[(20, 20), (30, 20), (30, 30), (20, 30)]], depth=2)
    d.add_ellipse_area(0, (100, 100, 180, 140))
    d.add_diameter(0, (200, 200), (220, 200))
    d.add_angle(0, (10, 10), (10, 50), (50, 50))
    d.add_count(0, (80, 80))
    d.set_scale(Scale("in", .5), pages=[0])
    assert d.recalculate_measurements([0]) == 5
    assert d.takeoff() == pytest.approx({("length", "in"): 3.5, ("perimeter", "in"): 6,
                                        ("volume", "in"): 500 * .25 * 24, ("area", "in"): 200 * math.pi,
                                        ("diameter", "in"): 10, ("count", "ea"): 1, ("angle", "deg"): 90})
    assert len(labels(d)) == 5 and "3000.00 in³" in labels(d) and "Ø 10.00 in" in labels(d)
    path = str(tmp_path / "recalibrated.pdf")
    d.save(path)
    reopened = Document(path)
    reopened.set_scale(Scale("ft", 1), page=0, recalculate=True)
    assert reopened.takeoff()[("volume", "ft")] == pytest.approx(1000)
    assert len(labels(reopened)) == 5 and "1000.00 ft³" in labels(reopened)


def test_bad_depth_rolls_back_entire_calibration(doc):
    d = doc
    d.add_length(0, [(0, 0), (10, 0)])
    a, _ = d.add_rect_area(0, (10, 10, 20, 20), depth=2)
    d.doc.xref_set_key(a.xref, DEPTH_KEY, "null")
    before = (d.scale, labels(d), d.takeoff(), len(d._undo))
    with pytest.raises(ValueError, match="depth"):
        d.set_scale(Scale("cm", 3), recalculate=True)
    assert (d.scale, labels(d), d.takeoff(), len(d._undo)) == before


def test_history_shared_memory_budget_and_spill_disposal(doc):
    d = doc
    d.clear_history()
    d.MAX_UNDO_BYTES = len(d._snapshot()) + 50
    d.MAX_UNDO = 2
    d.add_count(0, (10, 10))
    d.add_count(0, (20, 20))
    assert isinstance(d._undo[0], bytes)
    spilled = d._undo[-1]
    assert d.undo() and spilled.closed
    assert sum(len(s) for s in d._undo + d._redo if isinstance(s, bytes)) <= d.MAX_UNDO_BYTES
    redo = d._redo[-1]
    with pytest.raises(ValueError):
        d.add_area(0, [(1, 1), (10, 1), (10, 10)], depth=-1)
    assert not redo.closed and d.redo() and redo.closed
    d.add_count(0, (30, 30))
    evicted = d._undo[0]
    d.add_count(0, (40, 40))
    assert evicted.closed
    assert d.undo()
    abandoned = d._redo[-1]
    d.add_count(0, (50, 50))
    assert abandoned.closed and not d.redo()
    handles = list(d._undo)
    d.clear_history()
    assert all(h.closed for h in handles) and not d.undo()


def test_document_disposal_closes_spills():
    d = Document()
    d.doc.new_page()
    d.MAX_UNDO_BYTES = 0
    d.add_count(0, (10, 10))
    handle = d._undo[0]
    del d
    gc.collect()
    assert handle.closed


def test_protected_spills_and_recovery(doc, tmp_path):
    path = str(tmp_path / "protected.pdf")
    doc.save_encrypted(path, "pass")
    d = Document(path, password="pass")
    d.MAX_UNDO_BYTES = 0
    d.add_length(0, [(0, 0), (10, 0)])
    d.set_scale(Scale("cm", 3), recalculate=True)
    assert d.undo()
    for handle in d._undo + d._redo:
        handle.seek(0)
        with fitz.open("pdf", handle.read()) as pdf:
            assert pdf.needs_pass and pdf.authenticate("pass")
    assert d.redo() and d.takeoff() == {("length", "cm"): 30}
    assert fitz.open("pdf", d._snapshot()).needs_pass
    d.clear_history()


def test_spill_failure_cannot_lose_an_edit_or_undo(doc, monkeypatch):
    d = doc
    d.MAX_UNDO_BYTES = 0
    d.add_count(0, (10, 10))
    prior = list(d._undo)

    def disk_full():
        raise OSError("disk full")

    monkeypatch.setattr(tempfile, "TemporaryFile", disk_full)
    with pytest.raises(OSError):
        d.add_count(0, (20, 20))
    with pytest.raises(OSError):
        d.undo()
    assert d._undo == prior and not d._redo and len(d.markups()) == 1
