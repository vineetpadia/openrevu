import copy
import time

import pytest
from PyQt5 import QtWidgets as W
from openrevu.core import Document
from openrevu.peer_ui import open_review
from openrevu.review import Review
from .test_gui import app, win


def pair(path):
    a, b = [Review(Document(str(path)), host) for host in (True, False)]
    hello = a.hello()
    a.receive(b.hello())
    b.receive(hello)
    return a, b


def test_review_history_and_validation(win):
    a, b = pair(win.doc.path)
    d = a.doc
    d.add_count(0, (20, 20))
    d.add_rect(0, (10, 10, 50, 50))
    d.add_freehand(0, [(10, 10), (20, 20), (30, 15)])
    d.add_cloud(0, (30, 40, 90, 80))
    d.add_note(0, (10, 10), 'hello')
    d.add_text(0, (10, 20, 130, 50), 'Review')
    d.add_ellipse(0, (70, 80, 90, 100))
    d.add_line(1, (30, 30), (50, 50), arrow=True)
    a.capture()
    bad = copy.deepcopy(a.state())
    next(iter(bad['records'].values()))[2]['rect'] = [float('nan')] * 4
    with pytest.raises(ValueError):
        b.receive(bad)
    assert not b.doc.markups()
    assert b.receive(a.state()) and len(b.doc.markups()) == 7
    assert not b.receive(a.state()) and not b.capture()
    assert b.doc.undo() and b.capture() and a.receive(b.state())
    assert len(a.doc.markups()) == 1 and not b.doc.markups()
    assert b.doc.redo() and b.capture() and a.receive(b.state())
    assert len(a.doc.markups()) == 8


def test_review_rejects_different_copy(win, tmp_path):
    a = Review(win.doc, True)
    win.doc.add_note(0, (40, 40), 'test')
    path = str(tmp_path / 'different.pdf')
    win.doc.save(path)
    b = Review(Document(path), False)
    with pytest.raises(ValueError, match='Different starting'):
        b.receive(a.hello())


def test_concurrent_edits_do_not_ping_pong(win):
    a, b = pair(win.doc.path)
    a.doc.add_rect(0, (20, 20, 40, 40))
    a.capture(); b.receive(a.state())
    a.doc.markups()[0].set_comment('host')
    b.doc.markups()[0].set_comment('guest')
    a.capture(); b.capture()
    assert not a.receive(b.state())
    assert b.receive(a.state()) and b.conflicts == 1
    assert a.local == b.local and not a.capture() and not b.capture()
    assert b.doc.markups()[0].comment == 'host'


def test_two_windows_live_and_offline(win, app, tmp_path):
    from openrevu.gui import Main
    import shutil
    path = str(tmp_path / 'second.pdf')
    shutil.copy(win.doc.path, path)
    guest = Main(path); guest.show()
    h, g = open_review(win), open_review(guest)
    def wait(predicate):
        until = time.monotonic() + 8
        while not predicate():
            app.processEvents()
            time.sleep(.01)
            assert time.monotonic() < until, (h.status.text(), g.status.text())
    try:
        h.address.setCurrentText('127.0.0.1'); h.start.click()
        wait(lambda: h.invite.text())
        g.mode.setCurrentIndex(1); g.invite.setText(h.invite.text()); g.start.click()
        wait(lambda: h.review.ready and g.review.ready)
        win.doc.add_rect(0, (50, 70, 120, 180)); win._after_change()
        wait(lambda: guest.doc.markups())
        m = guest.doc.markups()[0]
        m.set_status('Accepted'); guest.doc.add_reply(m, 'ok')
        wait(lambda: win.doc.markups()[0].replies())
        assert win.doc.markups()[0].status == 'Accepted'
        g.peer.stop()
        wait(lambda: not h.review.ready and not g.peer)
        guest.doc.add_note(0, (20, 20), 'offline')
        win.doc.add_line(0, (100, 100), (110, 200))
        g.start.click()
        wait(lambda: len(win.doc.markups()) == len(guest.doc.markups()) == 3)
        win.save(); guest.save()
        guest.doc.delete(next(m for m in guest.doc.markups() if m.kind == 'Text'))
        wait(lambda: len(win.doc.markups()) == 2)
        assert len(g.review.records) == 3
    finally:
        for dialog in (g, h):
            dialog.stop('end'); dialog.close()
        for w in (win, guest):
            w.doc.modified = False
            w.close()
