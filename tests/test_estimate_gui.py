from openrevu import takeoff
from .test_gui import app, win


def test_waste_views_and_excel(win, app, tmp_path, monkeypatch):
    win.doc.add_count(0, (100, 100))
    win.doc.add_count(0, (160, 100))
    dlg = takeoff.open_workspace(win)
    assert '2 unpriced' in dlg.status.text()
    dlg.assembly.setEditText('Tile')
    dlg.material.setValue(10)
    dlg.waste.setValue(5)
    dlg.labor.setValue(3)
    dlg._assembly()
    assert dlg.table.item(0, 9).text() == '13.50'
    dlg.waste.setValue(0)
    dlg._load_assembly()
    assert dlg.waste.value() == 5
    dlg.view.setCurrentIndex(1)
    assert dlg.table.item(0, 0).text() == '(Unassigned)'
    dlg.view.setCurrentIndex(2)
    assert dlg.table.item(0, 0).text() == 'Count'
    assert dlg.table.item(0, 5).text() == '27.00'
    path = tmp_path / 'estimate'
    monkeypatch.setattr(takeoff.W.QFileDialog, 'getSaveFileName', lambda *args: (str(path), ''))
    dlg._excel()
    assert path.with_suffix('.xlsx').is_file()
    dlg.view.setCurrentIndex(0)
    assert dlg.table.rowCount() == 2
    dlg.close()
