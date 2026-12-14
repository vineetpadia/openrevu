"""Per-user layouts, independent of the active PDF and review session."""
from PyQt5 import QtWidgets as W


LAYOUTS = {'Reading': (), 'Review': ('Thumbnails', 'Properties', 'Markups List'),
           'Estimating': ('Sheets', 'Measurements', 'Markups List')}


def apply(window, name):
    if name in LAYOUTS:
        for dock in (window.left_dock, window.right_dock, window.d_markups):
            dock.hide()
        for panel in LAYOUTS[name]:
            window.show_panel(panel)
    else:
        profile = window.prefs.get('workspaces', {}).get(name)
        if not profile or not window.restoreState(profile['state']):
            window.statusBar().showMessage('Could not restore workspace', 5000)
            return
        for tabs, key in ((window.left_tabs, 'left'), (window.right_tabs, 'right')):
            tabs.setCurrentIndex(profile[key])
    window.statusBar().showMessage(f'Workspace: {name}', 3000)


def install(window, view):
    menu = view.addMenu('Workspace')

    def save():
        name, ok = W.QInputDialog.getText(window, 'Save workspace', 'Layout name:')
        name = name.strip()
        if not ok or not name:
            return
        profiles = dict(window.prefs.get('workspaces', {}))
        if name in LAYOUTS:
            return W.QMessageBox.information(window, 'Workspace', 'Choose a different name from the built-in layouts.')
        if name in profiles and W.QMessageBox.question(window, 'Workspace', 'Replace this layout?') != W.QMessageBox.Yes:
            return
        profiles[name] = dict(state=window.saveState(), left=window.left_tabs.currentIndex(),
                              right=window.right_tabs.currentIndex())
        window.prefs.set('workspaces', profiles)

    def remove(name):
        profiles = dict(window.prefs.get('workspaces', {}))
        profiles.pop(name, None)
        window.prefs.set('workspaces', profiles)

    def refresh():
        menu.clear()
        profiles = window.prefs.get('workspaces', {})
        for name in [*LAYOUTS, *sorted(profiles)]:
            window._act(menu, name.replace('&', '&&'), lambda n=name: apply(window, n))
        menu.addSeparator()
        window._act(menu, 'Save current layout…', save)
        if profiles:
            sub = menu.addMenu('Remove layout')
            for name in sorted(profiles):
                window._act(sub, name.replace('&', '&&'), lambda n=name: remove(n))

    menu.aboutToShow.connect(refresh)
