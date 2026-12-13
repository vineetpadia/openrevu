import os
import sqlite3

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pymupdf as fitz
import pytest
from PyQt5 import QtCore, QtWidgets as W

from openrevu.compare import compare_documents
from openrevu.compare_worker import run_compare
from openrevu.projects import Project, ProjectDialog
from tests.test_sheets import make_set, SET_V1


@pytest.fixture(scope='module')
def app():
    return W.QApplication.instance() or W.QApplication([])


def drawing(path, shift=0, edits=False):
    with fitz.open() as doc:
        p = doc.new_page(width=420, height=350)
        p.draw_rect((55 + shift, 80 - shift, 310 + shift, 275 - shift), width=4)
        p.draw_line((55 + shift, 80 - shift), (310 + shift, 275 - shift), width=2)
        if edits:
            for x, y in [(90, 200), (390, 320)]:
                p.draw_rect((x + shift, y - shift, x + shift + 12, y - shift + 12), width=3)
        doc.save(path)
    return str(path)


def test_registration_and_clouds(tmp_path):
    a = drawing(tmp_path / 'old.pdf')
    b = drawing(tmp_path / 'new.pdf', 15)
    c = drawing(tmp_path / 'changed.pdf', 15, True)
    assert compare_documents(a, b, dpi=72)[0].status == 'changed'
    aligned, = compare_documents(a, b, dpi=72, align=True)
    assert aligned.status == 'unchanged' and aligned.offset == (-15, 15) and not aligned.regions
    manual, = compare_documents(a, b, dpi=72, align=(-15, 15))
    assert manual == aligned
    overlay = tmp_path / 'overlay.pdf'
    events = []
    result, = compare_documents(a, c, overlay, dpi=72, align=True, clouds=True,
                                progress=lambda *args: events.append(args))
    assert events == [(0, 1), (1, 1)]
    assert result.offset == (-15, 15) and len(result.regions) == 2
    assert fitz.Point(411, 326) in fitz.Rect(result.regions[1])
    with fitz.open(overlay) as doc:
        page = doc[0]
        assert [a.info['subject'] for a in page.annots()] == ['Cloud', 'Cloud']


def test_compare_cancel_preserves_destination(app, tmp_path):
    a = drawing(tmp_path / 'old.pdf')
    dest = tmp_path / 'overlay.pdf'
    dest.write_bytes(b'previous')
    parent = W.QWidget()
    ran = []

    def cancel():
        ran.append(True)
        parent.findChild(W.QProgressDialog).findChild(W.QPushButton).click()

    QtCore.QTimer.singleShot(0, cancel)
    assert run_compare(parent, a, a, dest) is None and ran
    assert dest.read_bytes() == b'previous'
    with pytest.raises(ValueError):
        run_compare(parent, a, a, a)


def test_persistent_project(tmp_path):
    old = make_set(tmp_path / 'old.pdf', SET_V1)
    new = make_set(tmp_path / 'new.pdf', [('B-200', 'South', 'étage two')])
    another = drawing(tmp_path / 'third.pdf')
    path = tmp_path / 'site.orproj'
    project = Project(path)
    original = project.add(old)
    second = project.add(new, 'Issue 2', previous=original)
    project.add(another)
    with pytest.raises(sqlite3.IntegrityError):
        project.add(old)
    project.close()
    project = Project(path)
    assert len(project.search()) == 3 and len(project.search(latest=True)) == 2
    assert project.search('A-102')[0].page == 1
    assert not project.search('A-102', latest=True)
    assert project.search('ÉTAGE')[0].id == project.search('Issue 2')[0].id == second
    assert project.previous(second) == old
    drawing(new)
    project.reindex(second)
    assert not project.search('ÉTAGE')
    project.remove(second)
    assert os.path.exists(new) and project.search('A-102', latest=True)
    os.remove(old)
    assert project.search('A-102')[0].state == 'Missing'
    project.close()


def test_project_search_and_open(app, tmp_path):
    from openrevu.gui import Main
    path = make_set(tmp_path / 'old.pdf', SET_V1)
    project = Project(':memory:')
    w = Main()
    dlg = ProjectDialog(w, project, 'Local')
    dlg.index([path])
    dlg.query.setText('A-102')
    dlg.refresh()
    assert dlg.table.rowCount() == 1 and dlg.selected().page == 1
    dlg.open_hit()
    app.processEvents()
    assert w.doc.path == path
    project.close()
