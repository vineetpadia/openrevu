"""Direct, paired TCP transport. No discovery, relays or persistent identity.

Share new_secret() over a separate trusted channel. Anyone with the code can
impersonate either endpoint until you replace it. This is not a password protocol.
Traffic lengths/timing are visible; applications must validate message contents.
"""

from __future__ import annotations

import asyncio
import base64
import hmac
import json
import queue
import re
import secrets
import threading

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_MAGIC = b'OpenRevu-peer-v1\x00'
_CONNECT_TIMEOUT = 8
_HANDSHAKE_TIMEOUT = 5
_FRAME_TIMEOUT = 15
_HEARTBEAT = 20
_MAX_MESSAGE = 1024 * 1024
_QUEUE_SIZE = 16


def new_secret() -> str:
    """Return a fresh 256-bit pairing code (43 unpadded URL-safe characters)."""
    return secrets.token_urlsafe(32)


async def _handshake(reader, writer, host, secret):
    # Both send ephemeral keys. Bind their ordered encodings and protocol version
    # into HKDF. Separate confirmation keys prevent reflection and key reuse.
    private = X25519PrivateKey.generate()
    local = private.public_key().public_bytes(serialization.Encoding.Raw,
                                               serialization.PublicFormat.Raw)
    writer.write(_MAGIC + local)
    await writer.drain()
    if await reader.readexactly(len(_MAGIC)) != _MAGIC:
        raise ValueError('incompatible protocol')
    remote = await reader.readexactly(32)
    shared = private.exchange(X25519PublicKey.from_public_bytes(remote))
    transcript = _MAGIC + (local + remote if host else remote + local)
    keys = HKDF(algorithm=hashes.SHA256(), length=128, salt=secret,
                info=transcript).derive(shared)
    host_proof = hmac.digest(keys[:32], transcript, 'sha256')
    join_proof = hmac.digest(keys[32:64], transcript, 'sha256')
    # Join proves possession first; it won't report success on a wrong code.
    if not host:
        writer.write(join_proof)
        await writer.drain()
    proof = await reader.readexactly(32)
    if not hmac.compare_digest(proof, join_proof if host else host_proof):
        raise ValueError('authentication failed')
    if host:
        writer.write(host_proof)
        await writer.drain()
    down, up = ChaCha20Poly1305(keys[64:96]), ChaCha20Poly1305(keys[96:])
    return (down, up) if host else (up, down)


def _frame(cipher, counter, payload):
    # TCP supplies ordering. Implicit per-direction counters reject replay and
    # reordering. Authenticate the length (including the 16-byte tag) as AAD.
    header = (len(payload) + 16).to_bytes(4, 'big')
    return header + cipher.encrypt(counter.to_bytes(12, 'big'), payload, header)


async def _receive(reader, cipher, events):
    counter = 0
    while True:
        header = await asyncio.wait_for(reader.readexactly(4), 3 * _HEARTBEAT)
        size = int.from_bytes(header, 'big')
        if not 16 <= size <= _MAX_MESSAGE + 16:
            raise ValueError('invalid frame size')
        data = await asyncio.wait_for(reader.readexactly(size), _FRAME_TIMEOUT)
        payload = cipher.decrypt(counter.to_bytes(12, 'big'), data, header)
        counter += 1
        if not payload:  # authenticated heartbeat
            continue
        message = json.loads(payload.decode('utf-8'))
        if not isinstance(message, dict):
            raise ValueError('expected JSON object')
        # Sole producer during a session; reserve space for disconnected.
        if events.qsize() >= events.maxsize - 1:
            raise queue.Full
        events.put_nowait(('message', message))


async def _transmit(writer, cipher, outbox, ready):
    counter = 0
    while True:
        ready.clear()
        try:
            payload = outbox.get_nowait()
        except queue.Empty:
            try:
                await asyncio.wait_for(ready.wait(), _HEARTBEAT)
                continue
            except asyncio.TimeoutError:
                payload = b''
        writer.write(_frame(cipher, counter, payload))
        counter += 1
        await asyncio.wait_for(writer.drain(), _FRAME_TIMEOUT)


class Peer:
    """One-shot worker. Host binds address (port 0 selects a free port), accepts
    one session at a time and keeps listening. Join connects once; create a new
    Peer to retry. Use a specific bind IP to restrict listening interfaces.

    Drain events (bounded queue.Queue) regularly: ('listening', actual_port),
    ('connected', None), ('message', dict), ('disconnected', reason_str), or
    ('error', reason_str) for setup/handshake failures. Consumer overload closes
    the session; new sessions are refused until queue space returns.
    """

    def __init__(self, host: bool, address: str, port: int, secret: str):
        if not isinstance(secret, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}', secret):
            raise ValueError('expected a pairing code from new_secret()')
        self._secret = base64.urlsafe_b64decode(secret + '=')
        if base64.urlsafe_b64encode(self._secret)[:-1] != secret.encode():
            raise ValueError('invalid pairing code')
        if not isinstance(port, int) or not (0 if host else 1) <= port <= 65535:
            raise ValueError('invalid TCP port')
        self.events = queue.Queue(maxsize=_QUEUE_SIZE + 2)
        self._host, self._address, self._port = host, address, port
        self._thread = threading.Thread(target=self._run, daemon=True, name='OpenRevu Peer')
        self._lock = threading.Lock()
        self._stopped = False
        self._worker = None
        self._session = None
        self._active = None

    def start(self) -> None:
        """Start once, without waiting for network I/O."""
        with self._lock:
            if self._stopped:
                raise RuntimeError('peer already stopped')
            self._thread.start()

    def stop(self) -> None:
        """Cancel I/O and discard unsent messages. Idempotent; wait at most 1s."""
        with self._lock:
            if not self._stopped and self._worker:
                loop, task = self._worker
                loop.call_soon_threadsafe(self._cancel, task)
            self._stopped = True
        if self._thread.is_alive():
            self._thread.join(timeout=1)

    def _cancel(self, worker):
        # Server shutdown can wait for all accepted streams to close.
        if self._active:
            self._active.cancel()
        worker.cancel()

    def send(self, message: dict) -> bool:
        """Queue a JSON object (<=1 MiB UTF-8) for the current session only.

        True means queued, not delivered. False if disconnected, stopped, full,
        oversized or not JSON encodable. Never waits for network I/O.
        """
        with self._lock:
            session = self._session
        if session is None or not isinstance(message, dict):
            return False
        try:
            payload = json.dumps(message, ensure_ascii=False, allow_nan=False,
                                 separators=(',', ':')).encode('utf-8')
        except (TypeError, ValueError, RecursionError, OverflowError):
            return False
        if len(payload) > _MAX_MESSAGE:
            return False
        loop, outbox, ready = session
        with self._lock:
            if self._stopped or self._session is not session:
                return False
            try:
                outbox.put_nowait(payload)
            except queue.Full:
                return False
            loop.call_soon_threadsafe(ready.set)
            return True

    def _run(self):
        asyncio.run(self._main())

    async def _main(self):
        with self._lock:
            if self._stopped:
                return
            self._worker = asyncio.get_running_loop(), asyncio.current_task()
        try:
            if self._host:
                server = await asyncio.start_server(self._accept, self._address, self._port)
                async with server:
                    self.events.put_nowait(('listening', server.sockets[0].getsockname()[1]))
                    await server.serve_forever()
            else:
                connection = asyncio.open_connection(self._address, self._port)
                reader, writer = await asyncio.wait_for(connection, _CONNECT_TIMEOUT)
                await self._serve(reader, writer)
        except asyncio.CancelledError:
            pass
        except (OSError, ValueError, asyncio.TimeoutError) as exc:
            self.events.put_nowait(('error', str(exc) or 'Connection timed out'))
        finally:
            with self._lock:
                self._worker = None

    async def _accept(self, reader, writer):
        if self._stopped or self._active or self.events.qsize() >= self.events.maxsize - 1:
            writer.close()
            return
        self._active = asyncio.current_task()
        try:
            await self._serve(reader, writer)
        finally:
            self._active = None

    async def _serve(self, reader, writer):
        tasks = []
        connected = False
        reason = 'Stopped'
        try:
            tx, rx = await asyncio.wait_for(
                _handshake(reader, writer, self._host, self._secret), _HANDSHAKE_TIMEOUT)
            outbox, ready = queue.Queue(maxsize=_QUEUE_SIZE), asyncio.Event()
            with self._lock:
                if self._stopped:
                    return
                self._session = asyncio.get_running_loop(), outbox, ready
            connected = True
            self.events.put_nowait(('connected', None))
            tasks = [asyncio.create_task(_transmit(writer, tx, outbox, ready)),
                     asyncio.create_task(_receive(reader, rx, self.events))]
            await asyncio.gather(*tasks)
        except (asyncio.TimeoutError, TimeoutError):
            reason = 'Connection timed out'
        except queue.Full:
            reason = 'Incoming message queue full'
        except (InvalidTag, ValueError, RecursionError):
            reason = 'Invalid encrypted message' if connected else 'Pairing failed'
        except (OSError, asyncio.IncompleteReadError):
            reason = 'Connection closed' if connected else 'Pairing failed or host busy'
        finally:
            with self._lock:
                self._session = None
            for task in tasks:
                task.cancel()
            # Never let a peer that stopped reading stall shutdown while
            # asyncio flushes buffered writes from a failed session.
            writer.transport.abort()
            if connected:
                self.events.put_nowait(('disconnected', reason))
            elif not self._stopped:
                self.events.put_nowait(('error', reason))
