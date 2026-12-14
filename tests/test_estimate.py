import csv
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from openrevu import takeoff_model as t
from openrevu.core import Document


@pytest.fixture
def estimate():
    doc = Document()
    doc.doc.new_page()
    doc.add_count(0, (60, 60), group='Lamp')
    doc.add_count(0, (220, 60), group='Lamp')
    doc.add_count(0, (60, 90), group='=2+3')
    t.add_space(doc, 0, (10, 10, 120, 120), 'Lobby & Hall')
    t.set_assembly(doc, t.Assembly('Glass', 'Lamp', 'count', 'ea', 10, 3, waste_pct=15))
    t.set_assembly(doc, t.Assembly('Wire', 'Lamp', 'count', 'ea', 2, .015))
    t.set_assembly(doc, t.Assembly('Other', 'Lamp', 'length', 'ft', 999, 99, 25))
    return doc


def test_material_only_waste_and_cost_groups(estimate, tmp_path):
    data = list(t.rows(estimate))
    assert data[0][5:] == [1, 'Glass + Wire', 13.5, 3.02, 16.52]
    assert t.cost_summary(data, 'Space') == [
        ['', 1, 0, 13.5, 3.02, 16.52], ['Lobby & Hall', 2, 1, 13.5, 3.02, 16.52]]
    assert t.cost_summary(data, 'Subject') == [
        ['=2+3', 1, 1, 0, 0, 0], ['Lamp', 2, 0, 27, 6.04, 33.04]]
    path = tmp_path / 'rates.pdf'
    estimate.save(str(path))
    restored = Document(str(path))
    assert t.assemblies(restored)[0].waste_pct == 15
    assert list(t.rows(restored)) == data
    path = tmp_path / 'rates.csv'
    t.export_csv(restored, path)
    with path.open(encoding='utf-8-sig') as f:
        rows = list(csv.reader(f))
    assert rows[0] == t.HEADERS
    assert rows[1][7:10] == ['13.5', '3.02', '16.52']
    assert rows[-1][2] == "'=2+3"


@pytest.mark.parametrize('waste', [-1, float('nan'), float('inf'), '5', True])
def test_waste_validation(waste):
    with pytest.raises(ValueError):
        t.Assembly('Glass', 'Lamp', 'count', 'ea', 1, 2, waste)


def test_excel_uses_live_links_and_safe_strings(estimate, tmp_path):
    estimate.add_column('Unit cost', 'number')
    estimate.markups()[0].set_custom('Unit cost', 5)
    t.set_formula(estimate, 'Extension', 'Value * [Unit cost]')
    t.set_formula(estimate, 'Twice', 'Extension * 2')
    path = tmp_path / 'rates.xlsx'
    t.export_xlsx(estimate, path)
    with ZipFile(path) as z:
        parts = {name: ET.fromstring(z.read(name)) for name in z.namelist()}
    assert [s.get('name') for s in parts['xl/workbook.xml'].iterfind('.//{*}sheet')] == ['Summary', 'Takeoff', 'Rates']
    summary, detail, rates = ({c.get('r'): c for c in parts[f'xl/worksheets/sheet{i}.xml'].iterfind('.//{*}c')}
                              for i in range(1, 4))
    assert rates['F2'].findtext('{*}v') == '0.15'
    assert rates['H2'].findtext('{*}f') == 'E2*(1+F2)'
    assert 'F2*SUM(Rates!$H$2:$H$3)' in detail['H2'].findtext('{*}f')
    assert 'F2*SUM(Rates!$G$2:$G$3)' in detail['I2'].findtext('{*}f')
    assert detail['J2'].findtext('{*}v') == '16.52'
    assert 'F2*K2' in detail['L2'].findtext('{*}f')
    assert 'L2*2' in detail['M2'].findtext('{*}f')
    assert detail['M2'].findtext('{*}v') == '10.0'
    assert detail['L3'].findtext('{*}v') == '#ERR'
    assert detail['C4'].get('t') == 'inlineStr' and detail['C4'].findtext('.//{*}t') == '=2+3'
    assert rates['A5'].findtext('.//{*}t') == '(No assembly)'
    assert 'F4*SUM(Rates!$H$5:$H$5)' in detail['H4'].findtext('{*}f')
    assert summary['F2'].findtext('{*}v') == '33.04'
    assert 'SUM(Takeoff!J2:J4)' in summary['F2'].findtext('{*}f')
    assert 'SUMIF(Takeoff!$N$2:$N$4' in summary['D8'].findtext('{*}f')
    assert 'SUMIF(Takeoff!$O$2:$O$4' in summary['D12'].findtext('{*}f')
