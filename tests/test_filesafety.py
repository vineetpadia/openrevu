"""Regression tests for destructive saves, encryption and GUI confirmation."""
import os

import pymupdf as fitz
import pytest
from PyQt5 import QtWidgets as W

from openrevu.core import Document, FileChangedError
from openrevu.gui import Main


@pytest.fixture
def pdf(tmp_path):
    path = tmp_path / 'sample.pdf'
    with fitz.open() as f:
        f.new_page()
        f.save(path)
    return path


@pytest.fixture(scope='module')
def app():
    return W.QApplication.instance() or W.QApplication([])


def test_external_rewrite_and_deletion_require_consent_for_current_version(pdf):
    d = Document(pdf)
    d.add_rect(0, (5, 5, 30, 40))
    before = pdf.stat()
    modified = pdf.read_bytes().replace(b'%PDF-1.7', b'%PDF-1.6')
    pdf.write_bytes(modified)
    os.utime(pdf, ns=(before.st_atime_ns, before.st_mtime_ns))
    with pytest.raises(FileChangedError, match='changed') as exc:
        d.save(os.path.join(str(pdf.parent), '.', pdf.name))
    assert pdf.read_bytes() == modified and d.modified
    pdf.unlink()
    with pytest.raises(FileChangedError, match='deleted') as deleted:
        d.save(force=exc.value)
    assert not pdf.exists()
    d.save(force=deleted.value)
    d.save()
    assert len(Document(pdf).markups()) == 1


@pytest.mark.parametrize('save_as', [False, True])
def test_failed_replace_preserves_pdf_cached_pages_and_history(pdf, tmp_path, monkeypatch, save_as):
    d = Document(pdf)
    d.add_rect(0, (5, 5, 30, 40))
    page, generation = d._page(0), d.generation
    dest = tmp_path / 'other.pdf' if save_as else pdf
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    def locked(*args):
        raise PermissionError('locked')
    with monkeypatch.context() as patch:
        patch.setattr(os, 'replace', locked)
        with pytest.raises(PermissionError, match='locked'):
            d.save(dest)
    assert before == {p: p.read_bytes() for p in tmp_path.iterdir()}
    assert d.path == str(pdf) and d.modified and d.generation == generation
    assert d._page(0) is page and page.rect and len(d.markups()) == 1
    assert d.undo() and not d.markups() and d.redo()
    d.save(dest)
    assert len(Document(dest).markups()) == 1


def test_change_while_saving_does_not_get_overwritten(pdf, monkeypatch):
    d = Document(pdf)
    save = fitz.Document.save
    def race(*args, **kwargs):
        save(*args, **kwargs)
        pdf.write_bytes(b'external write')
    monkeypatch.setattr(fitz.Document, 'save', race)
    with pytest.raises(FileChangedError, match='during saving'):
        d.save(force=True)
    assert pdf.read_bytes() == b'external write' and d.page_count == 1
    assert list(pdf.parent.iterdir()) == [pdf]


@pytest.mark.parametrize('user,credential', [('read', 'read'), ('read', 'owner'), ('', None), ('', 'owner')])
def test_preserve_encryption_permissions_and_both_passwords(pdf, tmp_path, user, credential):
    enc = tmp_path / 'protected.pdf'
    copy = tmp_path / 'saved.pdf'
    with fitz.open(pdf) as f:
        f.save(enc, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=user, owner_pw='owner', permissions=4)
    d = Document(enc, credential)
    permissions = d.doc.xref_get_key(-1, 'Encrypt/P')
    d.add_rect(0, (5, 5, 30, 40))
    assert d.undo() and d.redo()
    with fitz.open('pdf', d._snapshot()) as snapshot:
        assert snapshot.authenticate(user) == 2 and snapshot.authenticate('owner') == 4
    d.doc.tobytes()  # a plaintext export may alter the live trailer
    d.save()
    d.save(copy)
    for path in enc, copy:
        with fitz.open(path) as f:
            assert bool(f.needs_pass) == bool(user)
            assert f.authenticate(user) == 2 and f.authenticate('owner') == 4
            assert f.xref_get_key(-1, 'Encrypt/P') == permissions
            assert f[0].first_annot.info['id']
    assert len(Document(copy, user).markups()) == 1


def test_reencrypted_history_never_silently_replaces_credentials(pdf, tmp_path):
    enc = tmp_path / 'protected.pdf'
    Document(pdf).save_encrypted(enc, 'secret', owner_pw='owner')
    d = Document(enc, 'secret')
    # A snapshot with a different encryption dictionary no longer has the original owner.
    snapshot = d.doc.tobytes(**d._encryption_kwargs())
    d._reopen(snapshot)
    with pytest.raises(FileChangedError, match='owner password'):
        d.save()
    assert Document(enc, 'owner').page_count == 1


def test_unknown_owner_not_derived_from_user_password(pdf, tmp_path):
    enc = tmp_path / 'protected.pdf'
    Document(pdf).save_encrypted(enc, 'secret', owner_pw='owner')
    d = Document(enc, 'secret')
    args = d._encryption_kwargs()
    assert args['user_pw'] == 'secret' and args['owner_pw'] not in ('owner', 'secret-owner', 'secret')
    assert args['permissions'] == d.doc.permissions


@pytest.mark.parametrize('save_as', [False, True])
def test_signed_target_gui_cancel_and_save_elsewhere(app, pdf, monkeypatch, tmp_path, save_as):
    other = tmp_path / 'other.pdf'
    prefix = pdf.read_bytes() + b'\n% '
    original = prefix + b'<ABCD>' + f' /ByteRange [0 {len(prefix)} {len(prefix) + 6} 20]'.encode()
    pdf.write_bytes(original)
    win = Main(str(pdf))
    assert win.doc.signed
    win.doc.add_rect(0, (5, 5, 30, 40))
    prompts = []
    choices = iter(['Cancel', 'Save As…'])
    def question(box):
        prompts.append(box.text())
        label = next(choices)
        box.clicked = next(b for b in box.buttons() if b.text() == label)
    monkeypatch.setattr(W.QMessageBox, 'exec_', question)
    monkeypatch.setattr(W.QMessageBox, 'clickedButton', lambda box: box.clicked)
    targets = iter([pdf, pdf, other] if save_as else [other])
    monkeypatch.setattr(W.QFileDialog, 'getSaveFileName', lambda *a: (str(next(targets)), ''))
    save = win.save_as if save_as else win.save
    save()
    assert win.doc.modified and pdf.read_bytes() == original
    save()
    assert len(prompts) == 2 and all('signature' in text for text in prompts)
    assert pdf.read_bytes() == original and win.doc.path == str(other) and not win.doc.modified
    win.close()


def test_save_as_protects_another_signed_file_even_after_saving_a_copy(pdf, tmp_path):
    pytest.importorskip('pyhanko')
    from tests.test_features import _selfsigned
    from openrevu.sign import sign_pdf
    p12, _ = _selfsigned(tmp_path)
    signed = tmp_path / 'signed.pdf'
    sign_pdf(str(pdf), str(signed), p12, 'pw')
    before = signed.read_bytes()
    d = Document(signed)
    assert d.signed
    d.save(tmp_path / 'copy.pdf')
    assert not d.signed
    with pytest.raises(FileChangedError, match='signature') as conflict:
        d.save(signed)
    assert signed.read_bytes() == before
    d.save(signed, force=conflict.value)
    assert not d.signed and signed.read_bytes() != before


def test_gui_external_delete_save_as_also_needs_consent(app, pdf, monkeypatch):
    win = Main(str(pdf))
    win.doc.add_rect(0, (5, 5, 30, 40))
    pdf.unlink()
    from tests.test_recovery import choose
    monkeypatch.setattr(W.QFileDialog, 'getSaveFileName', lambda *a: (str(pdf), ''))
    choose(monkeypatch, 'Cancel')
    win.save_as()
    assert not pdf.exists() and win.doc.modified
    choose(monkeypatch, 'Overwrite')
    win.save()
    assert len(Document(pdf).markups()) == 1 and not win.doc.modified
    win.close()
