"""Host-side review protocol, driven from the PDF owner's thread."""
import time


class ReviewHost:
    """Authenticate the PDF per connection and relay only validated merged state.

    Connection IDs change on reconnect; the guest's version writer ID doesn't.
    A missing guest never blocks the remaining members.
    """
    def __init__(self, review, peer):
        self.review = review
        self.peer = peer
        self.pending = {}  # connection -> hello deadline
        self.members = {}  # connection -> writer
        self.initial = set()
        self.announced = 1
        self.warning = ''

    def _remove(self, client, warning=''):
        self.pending.pop(client, None)
        self.members.pop(client, None)
        self.initial.discard(client)
        if warning:
            self.warning = warning
            self.peer.drop(client)

    def handle(self, kind, client, value):
        if kind == 'connected':
            self.pending[client] = time.monotonic() + 15
            if not self.peer.send(self.review.hello(reset=False), client):
                self._remove(client, 'Guest disconnected during pairing.')
        elif kind == 'disconnected':
            self._remove(client)
        elif kind == 'message':
            try:
                if client in self.pending:
                    writer = self.review.identify(value)
                    if writer in self.members.values():
                        raise ValueError('Duplicate writer')
                    del self.pending[client]
                    self.members[client] = writer
                    self.initial.add(client)
                    self.warning = ''
                elif client in self.members:
                    return self.review.merge(value, self.members[client])
                # Ignore remaining queued messages from a rejected socket.
            except ValueError:
                self._remove(client, 'Guest disconnected: incompatible PDF, invalid data or review full.')
        return False

    def flush(self, changed):
        """Coalesce local and remote edits into one snapshot per polling cycle."""
        for client, deadline in list(self.pending.items()):
            if time.monotonic() >= deadline:
                self._remove(client, 'Guest pairing timed out.')
        if changed or self.initial:
            state = self.review.state()
            for client in list(self.members if changed else self.initial):
                if not self.peer.send(state, client):
                    self._remove(client, 'Guest disconnected: connection unavailable or too slow.')
        count = len(self.members) + 1
        for client in list(self.members):
            if self.announced != count or client in self.initial:
                if not self.peer.send({'type': 'members', 'count': count}, client):
                    self._remove(client, 'Guest disconnected: connection unavailable or too slow.')
        self.announced = count
        self.initial.clear()
        self.review.ready = bool(self.members)
