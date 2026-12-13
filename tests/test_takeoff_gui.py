from .test_gui import app, drag, win
from openrevu import takeoff


def test_workspace_and_placement(win, app):
    win.doc.add_count(0, (100, 100))
    dlg = takeoff.open_workspace(win)
    assert dlg is takeoff.open_workspace(win) and not dlg.isModal()
    dlg.formula.setEditText('Pairs')
    dlg.expression.setText('Value / 2')
    dlg._formula()
    assert dlg.table.item(0, 10).text() == '0.5'
    dlg.assembly.setEditText('Install')
    dlg.material.setValue(12)
    dlg.labor.setValue(7)
    dlg._assembly()
    assert dlg.table.item(0, 9).text() == '19.00'
    dlg._load_assembly()
    assert dlg.target.currentData() == ('Count', 'count', 'ea')
    dlg.space.setText('Garage')
    dlg._space()
    drag(win, 0, (50, 50), (150, 150))
    assert win.cv.tool == 'Select'
    assert dlg.table.item(0, 1).text() == 'Garage'
    dlg._legend()
    drag(win, 0, (60, 180), (270, 280))
    assert '$19.00' in win.doc.markups()[-1].comment
    dlg.close()
    win.doc.add_count(0, (120, 120))
    takeoff.refresh(win)
    assert '$38.00' in win.doc.markups()[2].comment
