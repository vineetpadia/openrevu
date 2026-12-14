"""Revu-compatible structures; synthetic data inspired by mdouglass95/openrevu's RevuTest."""
import pymupdf as fitz
import pytest

from openrevu import pdfmeasure
from openrevu.core import Document, Scale


def blank():
    d = Document()
    d.doc.new_page(width=600, height=800)
    return d


def obj(doc, source):
    ref = doc.get_new_xref()
    doc.update_object(ref, source)
    return f'{ref} 0 R'


@pytest.fixture
def revu(tmp_path):
    path = tmp_path / 'foreign.pdf'
    with fitz.open() as doc:
        page = doc.new_page(width=600, height=800)
        page.set_cropbox(fitz.Rect(50, 100, 550, 700))
        page.set_rotation(90)
        scale = obj(doc, "<</Subtype/RL/X[<</U(')/C .125>>]>>")
        detail = obj(doc, '<</Subtype/RL/X[<</U(m)/C .25>>]>>')
        whole = obj(doc, f'<</BBox[0 0 600 500]/Measure {scale}>>')
        # PDF x=100..200, y=300..400 -> visual x=200..300, y=50..150.
        array = obj(doc, f'[{whole} <</BBox[100 300 200 400]/Name(Detail)/Measure {detail}>>'
                         ' <</BBox[0 0 10 10]/Measure<</Subtype/GEO>>/Extra(keep me)>>]')
        doc.xref_set_key(page.xref, 'VP', array)
        for a, intent in [(page.add_line_annot((60, 310), (140, 310)), 'LineDimension'),
                          (page.add_polyline_annot([(10, 10), (10, 50), (40, 50)]), 'PolyLineDimension'),
                          (page.add_polygon_annot([(10, 20), (30, 20), (30, 60)]), 'PolygonDimension')]:
            doc.xref_set_key(a.xref, 'IT', '/' + intent)
            doc.xref_set_key(a.xref, 'Measure', scale)
        doc.save(path)
    return path


def test_import_geometry_and_metadata(revu, tmp_path):
    d = Document(revu)
    assert d.scale_for(0) == Scale('ft', .125)
    assert d.viewports == [(0, fitz.Rect(200, 50, 300, 150), Scale('m', .25))]
    line, poly, area = d.markups()
    assert d.scale_at(0, line.points()).unit == 'm'
    assert line.measurement() == ('length', 10, 'ft')  # own dictionary overrides viewport
    assert poly.measurement() == ('length', 8.75, 'ft')
    assert area.measurement() == ('area', 6.25, 'ft')
    d.remove_viewport(0)
    d.set_scale(Scale('mm', 1), page=0)
    assert d.undo() and d.undo() and len(d.viewports) == 1
    assert d.redo() and d.redo()
    path = tmp_path / 'edited.pdf'
    d.save(path)
    reopened = Document(path)
    assert not reopened.viewports and reopened.scale_for(0) == Scale('mm', 1)
    assert reopened.takeoff() == {('length', 'ft'): 18.75, ('area', 'ft'): 6.25}
    assert pdfmeasure.key(reopened.doc, reopened.doc.page_xref(0), 'VP')[-1]['Extra'] == 'keep me'


def test_reordered_insert_extract_and_transform(revu, tmp_path):
    d = blank()
    d.add_viewport(0, (0, 0, 100, 100), Scale('yd', 1))
    d.insert_pdf(revu, at=0, pages=[0])
    assert d.scale_at(1, [(10, 10)]).unit == 'yd'
    d.rotate_pages([0], 90)
    d.crop_page(0, (10, 20, 460, 590))
    assert d.scale_at(0, [(390, 230)]).unit == 'm'
    assert d.scale_at(0, [(230, 100)]).unit == 'ft'
    d.move_page(0, 1)
    d.delete_pages([0])
    out = tmp_path / 'extract.pdf'
    d.extract_pages([0], out)
    e = Document(out)
    assert e.viewports == [(0, fitz.Rect(340, 180, 440, 280), Scale('m', .25))]
    assert pdfmeasure.key(e.doc, e.doc.page_xref(0), 'VP')[-1]['Extra'] == 'keep me'
    assert e.takeoff() == {('length', 'ft'): 18.75, ('area', 'ft'): 6.25}


def test_export_import_and_recalculate(tmp_path):
    d = blank()
    d.set_scale(Scale('ft', .125))
    d.add_viewport(0, (10, 10, 100, 100), Scale('m', .25))
    pts = [(20, 20), (80, 20), (80, 80)]
    d.add_length(0, pts, label=False)
    d.add_area(0, pts, label=False)
    d.add_area(0, pts, depth=2, label=False)
    d.add_area(0, pts, cutouts=[[(40, 30), (50, 30), (50, 35)]], label=False)
    d.remove_viewport(0, recalculate=True)
    d.add_viewport(0, (10, 10, 100, 100), Scale('m', .25))
    d.rotate_pages([0], 90)
    d.crop_page(0, (5, 5, 800, 600))
    out = tmp_path / 'export.pdf'
    d.save(out)
    e = Document(out)
    assert len(pdfmeasure.page_viewports(e.doc, 0)) == 2
    line, area, volume, cut = e.markups()
    for m in (volume, cut):
        assert e.doc.xref_get_key(m.xref, 'Measure')[0] == 'null'
    for m in (line, area):
        value = m.measurement()
        e.doc.xref_set_key(m.xref, 'OR_Measure', 'null')
        assert m.measurement() == value and value[-1] == 'ft'
    e.doc.set_metadata({})  # another reader sees the same detail and page scale
    plain = tmp_path / 'plain.pdf'
    e.doc.save(plain)
    f = Document(plain)
    assert f.viewports == e.viewports and f.scale_for(0) == e.scale_for(0)
    target = blank()
    target.insert_pdf(out)
    assert target.scale_for(1) == e.default_scale
    assert target.viewports[0][1:] == e.viewports[0][1:]


def test_imported_resize_uses_own_scale_and_explicit_recalculation_is_undoable(revu):
    d = Document(revu)
    d.set_scale(Scale('mm', 2), page=0)
    d.remove_viewport(0)
    line = d.markups()[0]
    r = line.rect
    line.resize((r.x0, r.y0, r.x1, r.y1 + 8))
    assert line.measurement() == ('length', 11, 'ft')
    assert d.recalculate_measurements() == 3
    assert line.measurement() == ('length', 176, 'mm')
    assert d.undo() and d.markups()[0].measurement() == ('length', 11, 'ft')


def test_modified_standard_objects_are_not_replaced(tmp_path):
    d = blank()
    d.set_scale(Scale('ft', .25), page=0)
    a, _ = d.add_length(0, [(10, 10), (20, 10)], label=False)
    d._store_scales()
    p = d.doc.page_xref(0)
    d.doc.xref_set_key(p, 'VP', '[<</Measure<</Subtype/GEO>>>>]')
    d.doc.xref_set_key(a.xref, 'Measure', '<</Subtype/GEO>>')
    d.set_scale(Scale('mm', 1), page=0, recalculate=True)
    out = tmp_path / 'edited.pdf'
    d.save(out)
    e = Document(out)
    assert pdfmeasure.key(e.doc, e.doc.page_xref(0), 'VP')[0]['Measure']['Subtype'] == 'GEO'
    line = e.markups()[0]
    assert pdfmeasure.key(e.doc, line.xref, 'Measure')['Subtype'] == 'GEO'
    assert line.measurement() == ('length', 10, 'mm')


def test_unsupported_data_is_not_replaced(revu, tmp_path):
    d = Document(revu)
    line, poly, area = d.markups()
    for m, value in [(line, '<</Subtype/GEO>>'), (poly, '<</Subtype/RL/X[<</U(foo)/C 1>>]>>'),
                     (area, '<</Subtype/RL/X[<</U(ft)/C 1>>]/Y[<</U(ft)/C 2>>]>>')]:
        d.doc.xref_set_key(m.xref, 'Measure', value)
    assert not d.takeoff()
    before = [d.doc.xref_get_key(m.xref, 'Measure') for m in d.markups()]
    d.set_scale(Scale('cm', 3), page=0, recalculate=True)
    out = tmp_path / 'unsupported.pdf'
    d.save(out)
    e = Document(out)
    assert [e.doc.xref_get_key(m.xref, 'Measure') for m in e.markups()] == before
