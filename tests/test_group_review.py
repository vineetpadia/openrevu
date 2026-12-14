import copy
import shutil
import time

import pytest
from PyQt5 import QtWidgets as W

from openrevu.core import Document
from openrevu.gui import Main
from openrevu.peer_transport import Peer, new_secret
from openrevu.peer_ui import open_review
from openrevu.review import Review
from .test_gui import app, win


def test_room_socket_limits_and_targeted_delivery():
    secret = new_secret()
    host = Peer(True, '127.0.0.1', 0, secret, max_clients=2)
    peers = [host]

    def event(peer, kind):
        actual, value = peer.events.get(timeout=3)
        assert actual == kind
        return value

    def join(code=secret):
        p = Peer(False, '127.0.0.1', port, code)
        peers.append(p)
        p.start()
        return p

    try:
        host.start()
        port = event(host, 'listening')
        a = join()
        first, _ = event(host, 'connected')
        event(a, 'connected')
        event(join(new_secret()), 'error')
        assert secret not in event(host, 'error')[1]
        b = join()
        second, _ = event(host, 'connected')
        event(b, 'connected')
        event(join(), 'error')
        assert not host.send({'untargeted': True})
        assert host.send({'for': 'b'}, second)
        assert event(b, 'message') == {'for': 'b'}
        for i in range(5):
            assert a.send({'flood': i})
        event(a, 'disconnected')
        assert b.send({'survived': True})
        for i in range(4):
            assert event(host, 'message') == (first, {'flood': i})
        assert event(host, 'disconnected')[0] == first
        assert event(host, 'message') == (second, {'survived': True})
        c = join()
        assert event(host, 'connected')[0] not in (first, second)
        event(c, 'connected')
        assert not host.send({}, first)
        host.stop()
        event(b, 'disconnected')
        event(c, 'disconnected')
    finally:
        for p in reversed(peers):
            p.stop()
            assert not p._thread.is_alive()


def test_three_loopback_guests_relay_reconnect_and_isolation(win, app, tmp_path):
    windows = [win]
    dialogs = [open_review(win)]
    h = dialogs[0]

    def wait(predicate):
        deadline = time.monotonic() + 8
        while not predicate():
            app.processEvents()
            time.sleep(.01)
            assert time.monotonic() < deadline, [d.status.text() for d in dialogs]

    def same_state(group):
        return all(d.review.records == h.review.records and d.member_count == len(group) for d in group)

    try:
        h.address.setCurrentText('127.0.0.1')
        h.start.click()
        wait(lambda: h.invite.text())
        assert h.invite.echoMode() == W.QLineEdit.Password
        for i in range(3):
            path = str(tmp_path / f'guest-{i}.pdf')
            shutil.copy(win.doc.path, path)
            guest = Main(path)
            windows.append(guest)
            guest.show()
            d = open_review(guest)
            dialogs.append(d)
            d.mode.setCurrentIndex(1)
            d.invite.setText(h.invite.text())
            d.start.click()
        _, a, b, c = dialogs
        wait(lambda: same_state(dialogs))
        assert all('4 members' in d.status.text() and h.secret not in d.status.text() for d in dialogs)
        a.cv.doc.add_note(0, (40, 40), 'from a')
        b.cv.doc.add_note(0, (90, 40), 'from b')
        wait(lambda: len(h.review.local) == 2 and same_state(dialogs))
        # Race on the same Lamport clock (including the member who goes offline).
        for d in (a, b, c):
            next(m for m in d.cv.doc.markups() if m.comment == 'from a').set_comment(str(d.review.writer))
        c.peer.stop()
        wait(lambda: not c.peer and same_state(dialogs[:3]))
        c.cv.doc.add_note(0, (20, 30), 'offline')
        b.cv.doc.delete(next(m for m in b.cv.doc.markups() if m.comment == 'from b'))
        wait(lambda: len(h.review.local) == 1 and same_state(dialogs[:3]))
        c.start.click()
        wait(lambda: len(h.review.records) == 3 and same_state(dialogs))
        expected = {'offline', str(max(d.review.writer for d in (a, b, c)))}
        for d in dialogs:
            assert {m.comment for m in d.cv.doc.markups()} == expected
        # A paired client cannot smuggle non-schema fields into the relay.
        bad = copy.deepcopy(c.review.state())
        next(v[2] for v in bad['records'].values() if v[2])['file'] = '/not/a/review/field'
        assert c.peer.send(bad)
        wait(lambda: not c.peer and same_state(dialogs[:3]))
        a.cv.doc.add_note(0, (100, 90), 'still live')
        wait(lambda: len(h.review.local) == 3 and same_state(dialogs[:3]))
    finally:
        for d in reversed(dialogs):
            d.stop('end')
            d.close()
        for w in reversed(windows):
            w.doc.modified = False
            w.close()


def test_host_validates_before_commit_and_checks_merged_quota(win, monkeypatch):
    from openrevu import review
    host = Review(win.doc, True)
    guest = Review(Document(win.doc.path), False)
    host.receive(guest.hello())
    host.doc.add_note(0, (10, 10), 'local')
    host.capture()
    guest.doc.add_note(0, (30, 30), 'remote')
    guest.capture()
    for mutation in ('writer', 'clock', 'missing', 'parent', 'kind', 'vertices'):
        bad = copy.deepcopy(guest.state())
        entry = next(iter(bad['records'].values()))
        if mutation == 'writer':
            entry[0][1] = host.writer
        elif mutation == 'clock':
            entry[0][0] = 2**53 - 1
        elif mutation == 'missing':
            del entry[2]['width']
        elif mutation == 'parent':
            entry[1] = list(entry[0])
        elif mutation == 'kind':
            entry[2]['kind'] = 'Stamp'
        else:
            entry[2]['vertices'] = [[1, 2]]
        with pytest.raises(ValueError):
            host.receive(bad)
    monkeypatch.setattr(review, '_LIMIT', max(map(review._size, (guest.state(), host.state()))))
    with pytest.raises(ValueError, match='full'):
        host.receive(guest.state())
    assert len(host.records) == 1 and host.clock == 1
    assert [m.comment for m in win.doc.markups()] == ['local']
