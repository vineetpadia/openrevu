import pytest

W = pytest.importorskip('PyQt5.QtWidgets')
from openrevu.gui import Main
from openrevu import workspaces


def test_layout_profiles_and_menu_hooks(qt_lifetime, monkeypatch):
    window = Main()
    menu = next(m for m in window.findChildren(W.QMenu) if m.title() == 'Workspace')
    workspaces.apply(window, 'Estimating')
    assert not window.right_dock.isHidden()
    assert window.panel_name(window.right_tabs, window.right_tabs.currentIndex()) == 'Measurements'
    monkeypatch.setattr(W.QInputDialog, 'getText', lambda *a: ('Field', True))
    menu.aboutToShow.emit()
    next(a for a in menu.actions() if a.text().startswith('Save current')).trigger()
    workspaces.apply(window, 'Reading')
    assert window.right_dock.isHidden()
    menu.aboutToShow.emit()
    next(a for a in menu.actions() if a.text() == 'Field').trigger()
    assert not window.right_dock.isHidden()
    actions = {a.text() for a in window.findChildren(W.QAction)}
    assert {'Dynamic stamp…', 'Scale presets…', 'Manage scales…'} <= actions
    window.close()
