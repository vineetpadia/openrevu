import asyncio
import base64
import re
import socket

import pytest

from openrevu import peer_transport as transport
from openrevu.peer_transport import Peer, new_secret


_LOCAL = '127.0.0.1'


def event(peer, kind):
    actual, value = peer.events.get(timeout=3)
    assert actual == kind, value
    if kind in ('error', 'disconnected'):
        assert isinstance(value, str) and value
    if kind == 'connected':
        assert value is None
    return value


@pytest.fixture
def network():
    peers = []
    secret = new_secret()

    def start(host, port, code=secret):
        peer = Peer(host, _LOCAL, port, code)
        peers.append(peer)
        peer.start()
        return peer

    host = start(True, 0)
    port = event(host, 'listening')
    assert 0 < port <= 65535
    try:
        yield host, port, secret, lambda code=secret: start(False, port, code)
    finally:
        for peer in reversed(peers):
            peer.stop()
            assert not peer._thread.is_alive()


def test_pairing_code():
    secret = new_secret()
    assert re.fullmatch('[a-zA-Z0-9_-]{43}', secret)
    assert new_secret() != secret
    for invalid in ('password', secret + '=', secret[:-1] + '!', 'a' * 43):
        with pytest.raises(ValueError):
            Peer(True, _LOCAL, 0, invalid)


def test_bidirectional_and_reconnect(network):
    host, _, _, join = network
    assert not host.send({'old': True})
    for attempt in range(2):
        peer = join()
        event(host, 'connected')
        event(peer, 'connected')
        payload = {'attempt': attempt, 'data': ['α' * 100000, None, 3.5]}
        assert host.send(payload)
        payload['attempt'] = -1
        assert peer.send({})
        assert host.send({'second': True})
        assert event(peer, 'message') == dict(payload, attempt=attempt)
        assert event(peer, 'message') == {'second': True}
        assert event(host, 'message') == {}
        peer.stop()
        event(host, 'disconnected')
        assert not host.send({'old': True})


def test_reject_wrong_secret_and_busy_host(network):
    host, _, secret, join = network
    wrong = join(new_secret())
    assert secret not in event(host, 'error')
    event(wrong, 'error')
    peer = join()
    event(host, 'connected')
    event(peer, 'connected')
    event(join(), 'error')
    assert peer.send({'still': 'paired'})
    assert event(host, 'message') == {'still': 'paired'}
    host.stop()
    event(peer, 'disconnected')


def test_handshake_timeout_and_stop(network, monkeypatch):
    host, port, _, join = network
    monkeypatch.setattr(transport, '_HANDSHAKE_TIMEOUT', 0.2)
    with socket.create_connection((_LOCAL, port), timeout=2) as sock:
        sock.sendall(b'O')
        assert 'timed out' in event(host, 'error')
    peer = join()
    event(peer, 'connected')
    event(host, 'connected')
    host.stop()
    host.stop()
    assert not host._thread.is_alive()
    event(peer, 'disconnected')


def test_outbox_backpressure(network, monkeypatch):
    host, _, _, join = network

    async def stalled(*args):
        await asyncio.Event().wait()

    monkeypatch.setattr(transport, '_transmit', stalled)
    peer = join()
    event(peer, 'connected')
    event(host, 'connected')
    for i in range(transport._QUEUE_SIZE):
        assert host.send({'i': i})
    assert not host.send({'overflow': True})


def test_limits(network):
    host, _, _, join = network
    peer = join()
    event(host, 'connected')
    event(peer, 'connected')
    for invalid in ([], {'large': 'x' * transport._MAX_MESSAGE}, {'a': object()},
                    {'bad': float('nan')}):
        assert not peer.send(invalid)
    # Drain replies but not host events; overflow must not silently lose data.
    for i in range(host.events.maxsize):
        assert peer.send({'i': i})
        if i < host.events.maxsize - 1:
            assert host.send({'ack': i})
            event(peer, 'message')
    event(peer, 'disconnected')
    for i in range(host.events.maxsize - 1):
        assert event(host, 'message') == {'i': i}
    assert 'full' in event(host, 'disconnected')


@pytest.mark.parametrize('attack', ['replay', 'tamper', 'oversize', 'nonobject'])
def test_reject_bad_frames(network, attack):
    host, port, secret, _ = network

    async def inject():
        reader, writer = await asyncio.open_connection(_LOCAL, port)
        try:
            key = base64.urlsafe_b64decode(secret + '=')
            cipher, _ = await transport._handshake(reader, writer, False, key)
            frame = transport._frame(cipher, 0, b'{"marker":"private-data"}')
            assert b'private-data' not in frame
            if attack == 'replay':
                writer.write(frame + frame)
            elif attack == 'tamper':
                writer.write(frame[:-1] + bytes([frame[-1] ^ 1]))
            elif attack == 'oversize':
                writer.write((transport._MAX_MESSAGE + 17).to_bytes(4, 'big'))
            else:
                writer.write(transport._frame(cipher, 0, b'[]'))
            await writer.drain()
            assert await reader.read(1) == b''
        finally:
            writer.close()
            await writer.wait_closed()

    asyncio.run(asyncio.wait_for(inject(), 3))
    event(host, 'connected')
    if attack == 'replay':
        assert event(host, 'message') == {'marker': 'private-data'}
    assert 'Invalid' in event(host, 'disconnected')
