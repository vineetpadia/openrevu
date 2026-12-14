"""Build the public demo PDF and capture individual OpenRevu widgets offscreen."""
import math
import os
from pathlib import Path
import tempfile

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
os.environ['OPENREVU_NO_SETTINGS'] = '1'
import pymupdf as pdf
from PyQt5 import QtCore, QtGui, QtWidgets as W

from openrevu.core import Document, Scale
from openrevu.gui import Main
from openrevu.peer_ui import open_review
from openrevu.project_db import Project
from openrevu.projects import ProjectDialog
from openrevu.reference import toggle_reference
from openrevu.takeoff import Assembly, add_space, open_workspace, set_assembly

OUT = Path(__file__).resolve().parent
INK = (.10, .19, .26)
MUTED = (.34, .45, .51)
LIGHT = (.66, .74, .79)
PAPER = (.94, .96, .97)
TEAL = (.00, .46, .47)
BLUE = (.08, .33, .81)
SHEETS = [('A-101', 'Floor plan'), ('A-102', 'Furniture plan'), ('E-101', 'Lighting plan')]


def plan(page, index, revision):
    """Synthetic office plan at 1/4 inch = 1 foot. All dimensions are in PDF points."""
    def line(a, b, width=1, color=MUTED):
        page.draw_line(a, b, color=color, width=width)

    def box(x, y, w, h, fill=None, color=MUTED, width=1):
        page.draw_rect((x, y, x+w, y+h), color=color, fill=fill, width=width)

    def text(x, y, s, size=13, color=INK, bold=False, center=False):
        font = 'hebo' if bold else 'helv'
        x -= pdf.get_text_length(s, font, size) / 2 if center else 0
        page.insert_text((x, y), s, fontsize=size, fontname=font, color=color)

    def chair(x, y):
        box(x-10, y-9, 20, 18, PAPER)
        line((x-8, y-6), (x+8, y-6), 2)

    number, title = SHEETS[index]
    box(18, 18, 1044, 654, color=INK, width=1.5)
    box(18, 18, 1044, 57, PAPER, INK)
    box(18, 18, 12, 57, TEAL, TEAL)
    text(47, 54, 'RIVERBEND  /  STUDIO', 22, INK, True)
    text(433, 53, 'LEVEL 01    /    ' + title.upper(), 17, MUTED, True)
    text(961, 55, number, 25, TEAL, True)
    split = 612 if revision == 'B' else 684
    for tag, x in enumerate([72, 360, split, 1008], 1):
        page.draw_circle((x, 110), 12, color=MUTED)
        text(x, 115, str(tag), 13, MUTED, True, True)
        page.draw_line((x, 123), (x, 582), color=LIGHT, dashes='[8 5]', width=.7)
    for x, end in [(72, 360), (360, split), (split, 1008)]:
        line((x, 139), (end, 139), .7)
        text((x+end)/2, 132, f"{(end-x)//18}'-0\"", 13, MUTED, center=True)
        for tick in (x, end):
            line((tick-4, 143), (tick+4, 135))
    box(72, 162, 936, 414, color=INK, width=8)
    for x in [360, split]:
        line((x, 162), (x, 396), 6, INK)
    for x in range(90, 940, 144):
        for y in [162, 576]:
            box(x, y-4, 96, 8, (1, 1, 1), INK)
            line((x, y), (x+96, y), 1.4, TEAL)
            line((x+48, y-4), (x+48, y+4))
    for start, end in [(72, 360), (360, split), (split, 1008)]:
        x = end-85
        line((start, 396), (x, 396), 6, INK)
        line((x+54, 396), (end, 396), 6, INK)
        line((x, 396), (x, 342), 2, INK)
        arc = [(x+54*math.cos(i*math.pi/40), 396-54*math.sin(i*math.pi/40)) for i in range(21)]
        page.draw_polyline(arc, color=MUTED, width=1)
    for x in (360, split):
        box(x-7, 458, 14, 14, INK, INK)
    if index != 2:
        for x in [109, 234, 390, split+36, split+155]:
            box(x, 237, 89, 40, PAPER)
            box(x+23, 244, 43, 5, LIGHT)
            chair(x+44, 289)
        box(416, 309, 74, 33, PAPER)
        for x in [431, 452, 473]:
            page.draw_circle((x, 325), 6, color=MUTED)
        for x in [126, 740]:
            box(x, 472, 166, 42, PAPER)
            for dx in [22, 81, 140]:
                chair(x+dx, 458); chair(x+dx, 527)
        for x in [106, 322, 392, 974]:
            page.draw_circle((x, 351), 14, color=TEAL)
            for angle in range(0, 360, 45):
                t = math.radians(angle)
                line((x, 351), (x+12*math.cos(t), 351+12*math.sin(t)), .8, TEAL)
    else:
        for x in range(144, 960, 144):
            for y in (252, 324, 504):
                box(x-22, y-9, 44, 18, PAPER, INK, 1.5)
                line((x-22, y-9), (x+22, y+9)); line((x-22, y+9), (x+22, y-9))
    for x, y, label in [(216, 208, '101    DESIGN'), ((360+split)/2, 208, '102    LAB'),
                        ((split+1008)/2, 208, '103    STUDIO'), (490, 448, '104    COMMONS')]:
        text(x, y, label, 15, INK, True, True)
    line((18, 613), (1062, 613), 1.5, INK)
    text(45, 649, '01', 20, TEAL, True)
    text(92, 647, 'DEMONSTRATION PLAN    /    NOT FOR CONSTRUCTION', 13, INK, True)
    text(619, 647, 'SCALE    1/4" = 1\'-0"', 14)
    text(940, 647, 'REV  ' + revision, 16, TEAL, True)


def sample(path, revision):
    d = Document()
    for i in range(len(SHEETS)):
        plan(d.doc.new_page(width=1080, height=690), i, revision)
    d.set_scale(Scale.from_ratio(.25, 1, 'ft'))
    for i, (number, title) in enumerate(SHEETS):
        d.set_sheet(i, number, title, 'Electrical' if i == 2 else 'Architecture')
        d.add_revision(i, 'A', 'Issued for review', date='2026-09-01')
        if revision == 'B':
            d.add_revision(i, 'B', 'Lab partition relocated', date='2026-10-02')
    d.auto_bookmarks()
    d.save(str(path), no_new_id=True)
    d.doc.close()


def annotate(d):
    d.author = 'Morgan Lee'
    for x, end, name, color in [(72, 360, 'Design', TEAL), (360, 612, 'Lab', (.94, .53, .02)), (612, 1008, 'Studio', BLUE)]:
        add_space(d, 0, (x, 162, end, 396), name)
        d.add_area(0, [(x, 162), (end, 162), (end, 396), (x, 396)], color=color, subject='Carpet tile')
    d.add_length(0, [(72, 548), (1008, 548)], color=BLUE, subject='Base trim')
    for x in (302, 554, 950):
        d.add_count(0, (x, 388), group='Door')
    d.add_cloud(0, (579, 435, 645, 494), (.86, .15, .13))
    d.add_callout(0, (682, 410, 896, 443), 'Verify column clearance', (622, 455), color=(.77, .08, .1), fontsize=15)
    cloud = next(m for m in d.markups() if m.subject == 'Cloud')
    cloud.set_status('Reviewed')
    cloud.set_comment('Verify column clearance before issue.')
    d.author = 'Alex Chen'
    d.add_reply(cloud, 'Confirmed.')
    for a in [Assembly('Floor finishes', 'Carpet tile', 'area', 'ft', 3.5, 1.25),
              Assembly('Wood base', 'Base trim', 'length', 'ft', 2, 1.5),
              Assembly('Interior door', 'Door', 'count', 'ea', 325, 90)]:
        set_assembly(d, a)
    return cloud


def capture(app, temp):
    old, new = temp/'Riverbend A.pdf', temp/'Riverbend B.pdf'
    sample(old, 'A'); sample(new, 'B')
    (OUT/'riverbend.pdf').write_bytes(new.read_bytes())
    w = Main()
    w.resize(1480, 980)
    w.show()

    def settle():
        for _ in range(10):
            app.processEvents()
            QtCore.QThread.msleep(15)

    def snap(widget, name):
        settle()
        if not widget.grab().save(str(OUT/(name+'.png'))):
            raise IOError(name)

    snap(w, 'start-page')
    w.open(str(new)); settle()
    annotate(w.doc)
    w.cv.reload(); w.refresh_all()
    w.show_panel('Measurements'); w.left_dock.hide()
    w.resizeDocks([w.right_dock], [400], QtCore.Qt.Horizontal)
    w.meas_table.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
    w.resizeDocks([w.d_markups], [190], QtCore.Qt.Vertical)
    w.mk_filter.setText('Carpet tile')
    settle(); w.cv.fit_page(); w.cv.goto_page(0)
    w.statusBar().clearMessage()
    snap(w, 'main-window')
    themes = next(menu for menu in w.findChildren(W.QMenu) if menu.title() == 'Theme')
    light, dark = themes.actions()
    dark.trigger()
    snap(w, 'dark-theme')
    light.trigger()
    workspace = open_workspace(w)
    workspace.resize(1024, 545); workspace.tabs.setCurrentIndex(1)
    workspace.assembly.setCurrentText('Floor finishes'); workspace._load_assembly()
    workspace.table.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
    workspace.table.horizontalHeader().setSectionResizeMode(6, W.QHeaderView.ResizeToContents)
    snap(workspace, 'takeoff'); workspace.close()
    w.mk_filter.clear(); w.cv.select(None)
    w.show_panel('Sheets'); w.show_panel('Properties'); w.refresh_sheets()
    w.cv.select(next(m for m in w.doc.markups() if m.subject == 'Callout'))
    w.resizeDocks([w.left_dock, w.right_dock], [438, 325], QtCore.Qt.Horizontal)
    w.d_markups.hide(); w.resize(1540, 756); settle(); w.cv.fit_page()
    snap(w, 'sheets-panel')
    w.cv.select(None); w.show_panel('Bookmarks'); w.show_panel('Tool Chest')
    w.resizeDocks([w.left_dock, w.right_dock], [244, 305], QtCore.Qt.Horizontal)
    settle(); w.cv.fit_page(); w.cv.goto_page(1)
    snap(w, 'bookmarks-and-page2')

    def summary():
        dlg = app.activeModalWidget()
        dlg.resize(618, 214)
        dlg.findChild(W.QTableWidget).horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
        snap(dlg, 'measurement-summary'); dlg.accept()

    QtCore.QTimer.singleShot(100, summary)
    w.show_summary()
    w.cv.goto_page(0); w.open(str(old)); settle()
    toggle_reference(w); w.tabs.setCurrentIndex(0); w.resize(1580, 663)
    settle(); w.cv.fit_page(); w.cv.goto_page(0); w.statusBar().clearMessage()
    snap(w, 'split-view'); toggle_reference(w)
    project = Project(str(temp/'Riverbend.orproj'))
    first = project.add(old, 'A'); project.add(new, 'B', previous=first)
    dlg = ProjectDialog(w, project, 'Riverbend'); dlg.resize(920, 362)
    dlg.query.setText('plan'); dlg.refresh(); dlg.show()
    snap(dlg, 'projects'); dlg.close(); project.close()
    peer = open_review(w); peer.mode.setCurrentIndex(1); peer.adjustSize()
    snap(peer, 'peer-review'); peer.close()
    w.doc.modified = False
    w.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        os.environ['HOME'] = os.environ['XDG_CONFIG_HOME'] = folder
        app = W.QApplication([])
        app.setStyle('Fusion'); app.setFont(QtGui.QFont('DejaVu Sans', 10))
        capture(app, Path(folder))
