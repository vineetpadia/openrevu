import csv

import pytest

from openrevu.core import Document
from openrevu import takeoff_model as t


@pytest.fixture
def doc():
    d = Document()
    d.doc.new_page()
    d.doc.new_page()
    return d


def test_live_formulas(doc, tmp_path):
    doc.add_count(0, (100, 50))
    doc.add_column('Unit cost', 'number')
    m, = doc.markups()
    t.set_formula(doc, 'Extended', 'Value * [Unit cost]')
    t.set_formula(doc, 'Total price', 'Extended + (Extended / 5)')
    assert t.values(m)['Extended'] == '#ERR'
    m.set_custom('Unit cost', 10)
    assert t.values(m)['Total price'] == 12
    for bad in ['Extended', '[Total price]', 'bogus + 2', 'open("bad")', 'Value.__class__',
                '2 ** 50', '[1,2]', 'True', '1e999', '1;2']:
        with pytest.raises(ValueError):
            t.set_formula(doc, 'Extended', bad)
    t.set_formula(doc, 'Extended', '1 / (Value - 1)')
    assert t.values(m)['Total price'] == '#ERR'
    doc.undo()
    assert t.values(doc.markups()[0])['Total price'] == 12
    path = str(tmp_path / 'formulas.pdf')
    doc.save(path)
    restored = Document(path)
    m, = restored.markups()
    m.set_custom('Unit cost', 5)
    assert t.values(m)['Total price'] == 6


def test_spaces_follow_geometry(doc):
    doc.doc[0].set_rotation(90)
    t.add_space(doc, 0, (20, 20, 100, 100), 'Inner')
    t.add_space(doc, 0, (10, 10, 400, 400), 'Outer')
    doc.add_count(0, (50, 50))
    doc.add_count(1, (50, 50))
    assert [row[1] for row in t.rows(doc)] == ['Inner', '']
    doc.markups()[2].move(100, 100)
    assert next(t.rows(doc))[1] == 'Outer'
    doc.markups()[1].set_comment('Office')
    assert next(t.rows(doc))[1] == 'Office'
    doc.delete(doc.markups()[1])
    assert next(t.rows(doc))[1] == ''


def test_assemblies_and_legend_pdf(doc, tmp_path):
    doc.add_count(0, (100, 100), group='Light')
    doc.add_count(1, (100, 100), group='Light')
    t.add_space(doc, 0, (50, 50, 200, 200), 'Lobby')
    t.add_legend(doc, 0, (100, 250, 400, 370))
    t.add_legend(doc, 1, (100, 250, 400, 370), whole_document=True)
    for name, unit, mat, labor in [('Lamp', 'ea', 8, 1), ('Cable', 'ea', 2, 4), ('Wrong', 'm', 99, 99)]:
        t.set_assembly(doc, t.Assembly(name, 'Light', 'count', unit, mat, labor))
    assert next(t.rows(doc))[6:] == ['Lamp + Cable', 10, 5, 15]
    before = len(doc._undo)
    assert t.render_legends(doc) == {0, 1}
    assert t.render_legends(doc) == set()
    assert len(doc._undo) == before
    legends = [m.comment for m in doc.markups() if m.kind == 'FreeText']
    assert 'Lobby / Light' in legends[0] and '$15.00' in legends[0] and '$30.00' in legends[1]
    t.set_assembly(doc, remove='Lamp')
    assert next(t.rows(doc))[9] == 6
    assert doc.undo()
    assert next(t.rows(doc))[9] == 15
    path = str(tmp_path / 'estimate.pdf')
    doc.save(path)
    d = Document(path)
    assert next(t.rows(d))[1] == 'Lobby'
    assert t.assemblies(d) == t.assemblies(doc)
    d.add_count(1, (120, 120), group='Light')
    assert t.render_legends(d) == {1}
    legend = next(m for m in d.markups() if m.kind == 'FreeText' and m.page_no == 1)
    assert '$45.00' in legend.comment
    assert legend.annot.get_pixmap().width > 0
    t.set_formula(d, 'Twice', 'Value * 2')
    path = tmp_path / 'estimate.csv'
    t.export_csv(d, path)
    with path.open(encoding='utf-8-sig') as f:
        data = list(csv.DictReader(f))
    assert len(data) == 3
    assert data[0]['Space'] == 'Lobby' and float(data[0]['Twice']) == 2
    assert sum(float(row['Total']) for row in data) == 45
