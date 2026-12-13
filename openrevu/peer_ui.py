"""Opt-in one-to-one review. Network work is isolated from the Qt/PDF thread."""
import ipaddress
import queue
from PyQt5 import QtCore, QtNetwork, QtWidgets as W
from .peer_transport import Peer, new_secret
from .review import Review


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
        self.cv = self.peer = self.review = None
        self.timer = QtCore.QTimer(self, interval=200)
        self.timer.timeout.connect(self.tick)
        self.badge = W.QPushButton('Peer review', window)
        self.badge.clicked.connect(lambda: open_review(window))
        window.statusBar().addPermanentWidget(self.badge)
        self.badge.hide()
        self.setFixedWidth(465)
        layout = W.QVBoxLayout(self)
        layout.addWidget(W.QLabel('Open identical saved copies on two computers. Share new shapes, notes, '
                                  'text, ink, replies and statuses on those markups — not the PDF or measurements.', wordWrap=True))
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
        layout.addWidget(self.invite)
        self.copy = W.QPushButton('Copy invitation')
        self.copy.clicked.connect(lambda: W.QApplication.clipboard().setText(self.invite.text()))
        layout.addWidget(self.copy)
        layout.addWidget(W.QLabel('Use a trusted LAN or VPN. Share the invitation privately: anyone with it can '
                                  'edit this session. Disconnect to revoke it. Each person saves their own PDF.', wordWrap=True))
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
            self.peer = Peer(host, address, port, self.secret)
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
        self.peer = self.review = self.cv = self.secret = None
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
        except Exception as exc:
            self.stop(f'Review stopped: {exc or "Invalid review message"}')
            self.main.cv.select(None)
            self.main.cv.reload()
            self.main._after_change()
        if self.peer:
            self.timer.start()

    def send(self, data):
        if not self.peer.send(data):
            raise RuntimeError('Connection unavailable. Check your copies before restarting.')

    def _poll(self):
        r = self.review
        changed = r.capture()
        if changed and r.ready:
            self.send(r.state())
        while True:
            try:
                kind, value = self.peer.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'listening':
                self.invite.setText(f'{self.address.currentText()}:{value}:{self.secret}')
                self.invite.show()
                self.copy.show()
                self.message('Waiting for your peer…', 'Hosting review')
            elif kind == 'connected':
                self.send(r.hello())
            elif kind == 'message':
                initial = not r.ready
                if r.receive(value):
                    self.cv.select(None)
                    self.cv.invalidate()
                    self.main._after_change()
                if initial:
                    self.send(r.state())
            elif kind in ('disconnected', 'error'):
                r.ready = False
                if not r.host:
                    self.peer.stop()
                    self.peer = None
                    self.start.setText('Reconnect')
                    self.start.setEnabled(True)
                    return self.message(f'{value}. Reconnect to merge offline edits.', 'Review offline')
                if not self.invite.text():
                    return self.stop(value)
                self.message(f'{value}. Waiting for reconnection…', 'Review offline')
        if r.ready:
            n = len(r.local)
            warning = f' · {r.conflicts} conflicting edits resolved by version; Undo restores the previous copy.' if r.conflicts else ''
            self.message(f'Encrypted direct connection · {n} shared markups{warning}',
                         'Review live' if not r.conflicts else 'Review · conflict')
