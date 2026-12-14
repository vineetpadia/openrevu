"""Opt-in direct group review. Network work is isolated from the Qt/PDF thread."""
import ipaddress
import queue
from PyQt5 import QtCore, QtNetwork, QtWidgets as W
from .peer_transport import MAX_GUESTS, Peer, new_secret
from .review import Review
from .review_host import ReviewHost


def open_review(window):
    if not window._need_doc():
        return
    if not getattr(window, 'peer_dialog', None):
        window.peer_dialog = PeerDialog(window)
    dialog = window.peer_dialog
    dialog.showNormal()
    dialog.raise_()
    dialog.activateWindow()
    return dialog


class PeerDialog(W.QDialog):
    def __init__(self, window):
        super().__init__(window, windowTitle='Peer review')
        self.main = window
        self.cv = self.peer = self.review = self.room = None
        self.member_count = 0
        self.timer = QtCore.QTimer(self, interval=200)
        self.timer.timeout.connect(self.tick)
        self.badge = W.QPushButton('Peer review', window)
        self.badge.clicked.connect(lambda: open_review(window))
        window.statusBar().addPermanentWidget(self.badge)
        self.badge.hide()
        self.setFixedWidth(465)
        layout = W.QVBoxLayout(self)
        layout.addWidget(W.QLabel(f'Up to {MAX_GUESTS + 1} people · Open identical saved PDFs. The host relays new '
                                  'shapes, ink, notes, text, replies and statuses to the group. PDFs, existing '
                                  'markups and measurements are not sent.', wordWrap=True))
        self.mode = W.QComboBox()
        self.mode.addItems(['Host a review', 'Join with an invitation'])
        self.mode.currentIndexChanged.connect(self.configure)
        layout.addWidget(self.mode)
        self.address = W.QComboBox()
        for ip in QtNetwork.QNetworkInterface.allAddresses():
            if ip.protocol() == QtNetwork.QAbstractSocket.IPv4Protocol and not ip.isLoopback():
                self.address.addItem(ip.toString())
        self.address.addItem('127.0.0.1')
        layout.addWidget(self.address)
        self.invite = W.QLineEdit(placeholderText='Paste invitation')
        self.invite.setEchoMode(W.QLineEdit.Password)
        self.invite.setMaxLength(128)
        layout.addWidget(self.invite)
        self.copy = W.QPushButton('Copy invitation')
        self.copy.clicked.connect(lambda: W.QApplication.clipboard().setText(self.invite.text()))
        layout.addWidget(self.copy)
        layout.addWidget(W.QLabel('Use a trusted LAN or VPN. Share invitations privately: anyone with one can '
                                  'read and edit the review until the host disconnects. Keep the review tab active. '
                                  'Each person saves their own PDF.', wordWrap=True))
        self.status = W.QLabel(wordWrap=True, textFormat=QtCore.Qt.PlainText)
        layout.addWidget(self.status)
        bar = W.QHBoxLayout()
        layout.addLayout(bar)
        self.start = W.QPushButton()
        self.start.clicked.connect(self.connect_peer)
        self.end = W.QPushButton('Disconnect')
        self.end.clicked.connect(lambda: self.stop('Review ended. Your changes remain in the PDF.'))
        close = W.QPushButton('Hide')
        close.clicked.connect(self.hide)
        for b in (self.start, self.end, close):
            bar.addWidget(b)
        self.configure()

    def configure(self):
        host = not self.mode.currentIndex()
        self.address.setVisible(host)
        self.invite.clear()
        self.invite.setReadOnly(host)
        self.invite.setVisible(not host)
        self.copy.hide()
        self.start.setText('Start hosting' if host else 'Join')
        self.end.setEnabled(False)
        self.status.setText('Choose your LAN or VPN address.' if host else 'Ask the host for an invitation.')

    def message(self, text, badge):
        self.status.setText(text)
        self.badge.setText(badge)
        self.badge.setToolTip(text)

    def connect_peer(self):
        host = not self.mode.currentIndex()
        try:
            if self.review is None:
                self.cv = self.main.cv
                self.review = Review(self.cv.doc, host)
            if host:
                address, port, self.secret = self.address.currentText(), 0, new_secret()
            else:
                try:
                    address, port, self.secret = self.invite.text().strip().split(':')
                    address, port = str(ipaddress.IPv4Address(address)), int(port)
                except ValueError:
                    raise ValueError('Paste the full invitation from the host.') from None
            self.peer = Peer(host, address, port, self.secret, max_clients=MAX_GUESTS if host else 1)
            self.room = ReviewHost(self.review, self.peer) if host else None
            self.member_count = 1
            self.peer.start()
        except (ValueError, RuntimeError, OSError) as e:
            return self.stop(str(e))
        self.mode.setEnabled(False)
        self.address.setEnabled(False)
        self.invite.setReadOnly(True)
        self.start.setEnabled(False)
        self.end.setEnabled(True)
        self.badge.show()
        self.message('Connecting…', 'Pairing…')
        self.timer.start()

    def stop(self, reason):
        self.timer.stop()
        if self.peer:
            self.peer.stop()
        self.peer = self.review = self.cv = self.secret = self.room = None
        self.member_count = 0
        self.mode.setEnabled(True)
        self.address.setEnabled(True)
        self.start.setEnabled(True)
        self.badge.hide()
        self.configure()
        self.status.setText(reason)
        self.main.statusBar().showMessage(reason, 10000)

    def tick(self):
        if self.main.cv is not self.cv:
            return self.message('Return to the review tab to sync.', 'Review paused')
        if W.QApplication.activeModalWidget() or self.cv._mode or self.cv._start or self.cv._pts:
            return
        self.timer.stop()
        try:
            self._poll()
        except ConnectionError:
            self._offline('Connection unavailable')
        except Exception as exc:
            self.stop(f'Review stopped: {exc or "Invalid review message"}')
            self.main.cv.select(None)
            self.main.cv.reload()
            self.main._after_change()
        if self.peer:
            self.timer.start()

    def send(self, data):
        if not self.peer.send(data):
            raise ConnectionError

    def _offline(self, reason):
        self.review.ready = False
        self.peer.stop()
        self.peer = None
        self.member_count = 1
        self.start.setText('Reconnect')
        self.start.setEnabled(True)
        self.message(f'{reason}. Reconnect to merge offline edits.', 'Review offline')

    def _poll(self):
        r = self.review
        changed = r.capture()
        if changed and r.ready and not r.host:
            self.send(r.state())
        applied = False
        # Bound work even if a guest is continuously sending messages.
        for _ in range(12):
            try:
                kind, value = self.peer.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'listening':
                self.invite.setText(f'{self.address.currentText()}:{value}:{self.secret}')
                self.invite.show()
                self.copy.show()
            elif r.host:
                if kind == 'error' and not isinstance(value, tuple):
                    return self.stop(value)
                applied |= self.room.handle(kind, *value)
            elif kind == 'connected':
                self.send(r.hello())
            elif kind == 'message':
                initial = not r.ready
                if not initial and value.get('type') == 'members':
                    count = value.get('count')
                    if value.keys() != {'type', 'count'} or type(count) is not int or not 2 <= count <= MAX_GUESTS + 1:
                        raise ValueError('Invalid review member count')
                    self.member_count = count
                else:
                    applied |= r.receive(value)
                    if initial:
                        self.send(r.state())
            elif kind in ('disconnected', 'error'):
                self._offline(value)
                break
        if applied:
            self.cv.select(None)
            self.cv.invalidate()
            self.main._after_change()
        warning = ''
        if r.host:
            self.room.flush(changed or applied)
            self.member_count = len(self.room.members) + 1
            warning = self.room.warning
            if not r.ready and self.invite.text():
                return self.message(f'Hosting · 1 member (you). Waiting for guests… {warning}', 'Hosting · 1')
        if r.ready and self.member_count > 1:
            if r.conflicts:
                warning += f' {r.conflicts} conflicting edits resolved by version; Undo restores the previous copy.'
            role = 'Hosting' if r.host else 'Joined'
            badge = 'Review · conflict' if r.conflicts else 'Review live'
            self.message(f'{role} · Encrypted · {self.member_count} members including you · '
                         f'{len(r.local)} shared markups. {warning}', f'{badge} · {self.member_count}')
