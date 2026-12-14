import os
from pathlib import Path
import zipfile

import pymupdf as fitz
import pytest
from PyQt5 import QtCore, QtWidgets as W

from openrevu.project_archive import preflight_archive, preflight_restore
from openrevu.project_batch import preflight_batch
from openrevu.projects import Project, ProjectDialog
from tests.test_sheets import make_set, SET_V1


@pytest.fixture
def project(tmp_path):
    project = Project(':memory:')
    old = project.add(make_set(tmp_path / 'old.pdf', SET_V1))
    project.add(make_set(tmp_path / 'new.pdf', [('A-101', 'First floor', 'See A-103.'),
                                                ('A-103', 'Roof', 'See A-101')]), 'B', old)
    project.add(make_set(tmp_path / 'other.pdf', SET_V1))
    yield project
    project.close()


def test_round_trip_without_originals(tmp_path, project):
    plan = preflight_archive(project)
    assert '3 PDF' in plan.preview
    path = plan.run(tmp_path / 'shared')
    hashes = {h.revision + h.name: Path(h.path).read_bytes() for h in project.search()}
    with zipfile.ZipFile(path) as z:
        assert str(tmp_path).encode() not in z.read('manifest.json')
    for hit in project.search():
        Path(hit.path).unlink()
    restore = preflight_restore(path)
    target = tmp_path / 'restored'
    db = Project(restore.run(target))
    try:
        assert len(db.search(latest=True)) == 2
        new, = [h for h in db.search('A-103', latest=True) if h.sheet == 'A-103']
        assert new.name == 'old.pdf' and new.revision == 'B'
        assert db.previous(new.id) == db.search('stairs')[0].path
        for hit in db.search():
            assert not hit.state and Path(hit.path).parent == target
            assert Path(hit.path).read_bytes() == hashes[hit.revision + hit.name]
    finally:
        db.close()


@pytest.mark.parametrize('member', ['../bad.pdf', '/absolute.pdf', r'C:\bad.pdf', 'bad/evil.pdf', 'symlink', 'corrupt'])
def test_bad_archive(tmp_path, project, member):
    path = preflight_archive(project).run(tmp_path / 'out')
    with zipfile.ZipFile(path) as z, zipfile.ZipFile(tmp_path / 'bad.zip', 'w') as bad:
        for name in z.namelist():
            data = z.read(name)
            if name == 'drawing-00001.pdf':
                if member == 'symlink':
                    name = zipfile.ZipInfo(name)
                    name.external_attr = 0o120777 << 16
                elif member == 'corrupt':
                    data = data[:-1] + b'!'
                else:
                    name = member
            bad.writestr(name, data)
    with pytest.raises(ValueError):
        preflight_restore(tmp_path / 'bad.zip')
    assert not (tmp_path / 'bad.pdf').exists()


def test_batches(tmp_path, project):
    before = {h.path: Path(h.path).read_bytes() for h in project.search()}
    slip = preflight_batch(project, 'slip')
    assert 'Replace: A-101' in slip.preview and 'Append: A-103' in slip.preview and '1 skipped' in slip.preview
    links = preflight_batch(project, 'links')
    assert '2 new internal links' in links.preview
    assert not list(tmp_path.glob('*/'))
    folder = links.run(tmp_path / 'links')
    assert len(list(folder.glob('*.pdf'))) == 2
    assert (folder / 'batch.txt').read_text(encoding='utf-8').strip() == links.preview
    with fitz.open(folder / links.jobs[0].output) as doc:
        for i, page in enumerate(doc):
            link, = page.get_links()
            assert link['kind'] == fitz.LINK_GOTO and link['page'] == 1 - i
    with fitz.open(slip.run(tmp_path / 'slip') / slip.jobs[0].output) as doc:
        assert len(doc) == 4 and 'See A-103' in doc[0].get_text() and 'stairs' in doc[1].get_text()
    assert before == {h.path: Path(h.path).read_bytes() for h in project.search()}


def test_preserve_existing_links(tmp_path, project):
    plan = preflight_batch(project, 'links')
    folder = plan.run(tmp_path / 'first')
    linked = Project(':memory:')
    try:
        linked.add(folder / plan.jobs[0].output)
        rerun = preflight_batch(linked, 'links')
        assert '0 new internal links, 2 overlaps skipped' in rerun.preview
    finally:
        linked.close()


def test_reject_stale_input(tmp_path, project):
    plans = [preflight_batch(project, 'links'), preflight_archive(project)]
    path = tmp_path / 'new.pdf'
    stamp = path.stat().st_mtime_ns
    path.write_bytes(path.read_bytes() + b'\n')
    os.utime(path, ns=(stamp, stamp))
    for plan in plans:
        with pytest.raises(ValueError):
            plan.run(tmp_path / 'out')
        assert not (tmp_path / 'out').exists()


def test_new_destination_only_and_cancel(tmp_path, project):
    archive = preflight_archive(project)
    restore = preflight_restore(archive.run(tmp_path / 'out'))
    for plan in (archive, restore, preflight_batch(project, 'links'), preflight_batch(project, 'slip')):
        with pytest.raises(FileExistsError):
            plan.run(tmp_path / 'out')
        assert (tmp_path / 'out' / 'project.zip').exists()

        def cancel(message):
            if any((tmp_path / 'new').iterdir()):
                raise InterruptedError()

        with pytest.raises(InterruptedError):
            plan.run(tmp_path / 'new', cancel)
        assert not (tmp_path / 'new').exists()


def test_ambiguous_sheet_rejected(tmp_path, project):
    project.add(make_set(tmp_path / 'ambiguous.pdf', SET_V1 + SET_V1))
    with pytest.raises(ValueError, match='ambiguous'):
        preflight_batch(project, 'links')


def test_menu_and_cancel(tmp_path, project, monkeypatch):
    app = W.QApplication.instance() or W.QApplication([])
    dialog = ProjectDialog(None, project, 'Example')
    menu, = dialog.findChildren(W.QMenu)
    QtCore.QTimer.singleShot(0, lambda: app.activeModalWidget().reject())
    assert not dialog._confirm(preflight_archive(project))
    previews = []
    monkeypatch.setattr(dialog, '_confirm', lambda plan: previews.append(plan.preview))
    menu.actions()[0].trigger()
    assert '3 PDF' in previews[0]
    QtCore.QTimer.singleShot(0, lambda: dialog.findChildren(W.QProgressDialog)[-1].cancel())
    dialog.run_tool('links')
    assert len(previews) == 1
    dialog.close()
