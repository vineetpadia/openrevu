"""Host-mediated review. Only exchange new review markups, never PDFs or raw PDF objects."""
from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import uuid

from ._util import undo_step
from .core import Markup, STATUSES, _xget

_KEY = 'OR_ReviewID'
_LIMIT = 800_000
_HOST = 2**53 - 1
_FIELDS = frozenset('kind subject comment stroke fill width opacity rect vertices arrow page author status replies'.split())


def _check(ok):
    if not ok:
        raise ValueError('Invalid review data')


def _check_shape(doc, d):
    _check(type(d) is dict and d.keys() == _FIELDS)
    _check(type(d['page']) is int and 0 <= d['page'] < doc.page_count)
    kind = d['kind']
    _check(kind in ('Square', 'Circle', 'Line', 'PolyLine', 'Polygon', 'Text', 'FreeText', 'Ink'))
    _check(d['status'] in STATUSES and type(d['arrow']) is bool)
    _check(type(d['replies']) is list and len(d['replies']) <= 100)
    for reply in d['replies']:
        _check(type(reply) is list and len(reply) == 2)
    for s in [d['author'], d['comment'], d['subject'], *(s for pair in d['replies'] for s in pair)]:
        _check(isinstance(s, str) and len(s) <= 16384 and '\0' not in s)
        s.encode('utf8')

    def number(v, low, high):
        _check(type(v) in (float, int) and low <= v <= high and math.isfinite(v))

    number(d['width'], -1, 100)
    number(d['opacity'], -1, 1)
    for col in (d['stroke'], d['fill']):
        _check(col is None or (type(col) is list and len(col) in (0, 1, 3, 4)))
        for v in col or []:
            number(v, 0, 1)
    rect = d['rect']
    _check(type(rect) is list and len(rect) == 4)
    for x in rect:
        number(x, -100000, 100000)
    _check(rect[0] < rect[2] and rect[1] < rect[3])
    vertices = d['vertices']
    if kind not in ('Ink', 'Line', 'PolyLine', 'Polygon'):
        _check(vertices is None)
    else:
        strokes = vertices if kind == 'Ink' else [vertices]
        _check(type(strokes) is list and 0 < len(strokes) <= 128)
        for pts in strokes:
            _check(type(pts) is list and (3 if kind == 'Polygon' else 2) <= len(pts) <= 16000)
            _check(kind != 'Line' or len(pts) == 2)
            for p in pts:
                _check(type(p) is list and len(p) == 2)
                for x in p:
                    number(x, -100000, 100000)


def _describe(m):
    d = m.to_dict()
    if m.kind not in ('Ink', 'Line', 'PolyLine', 'Polygon'):
        d['vertices'] = None  # e.g. MuPDF can return unused FreeText callout points
    d.update(page=m.page_no, author=m.author, status=m.status, replies=[list(pair) for pair in m.replies()])
    if m.kind in ('Square', 'Circle'):
        l, b, r, t = m._rd()
        d['rect'] = list(m.d._rv(m.page_no, m.annot.rect + (l, t, -r, -b)))
    if m.kind == 'Text':
        d['rect'] = list(m.d._rv(m.page_no, m.annot.rect + (-1, -1, -1, -1)))
    return d


def _insert(doc, key, data):
    p = data['page']
    a = doc.add_from_dict(p, data)
    a.set_info(title=data['author'])
    doc.doc.xref_set_key(a.xref, _KEY, f'({key})')
    m = Markup(a, p, doc._page(p), doc)
    m.set_status(data['status'])
    for author, comment in data['replies']:
        doc.add_reply(m, comment).set_info(title=author)
    return _describe(m)


def _size(data):
    try:
        return len(json.dumps(data, ensure_ascii=False, allow_nan=False).encode('utf8'))
    except (TypeError, RecursionError, OverflowError) as exc:
        raise ValueError('Invalid review data') from exc


def _snapshot(records):
    data = {'type': 'state', 'records': records}
    # Replies also create individual PDF annotations, even with empty text.
    replies = sum(len(v[2]['replies']) for v in records.values() if v[2] is not None)
    if len(records) + replies > 2000 or _size(data) > _LIMIT:
        raise ValueError('Review is full. Save a common copy and start another review.')
    return data


class Review:
    """IDs scoped to this pairing. Lamport versions totally order writes and tombstones.

    On reconnect each side sends all current records, including edits made offline.
    The local projection is kept separately because PDF rendering can round coordinates.
    """
    def __init__(self, doc, host):
        if not doc.path or doc.modified or not doc.doc.stream or doc._loaded_path != doc.path:
            raise ValueError('Save and reopen identical starting PDFs on all computers first.')
        self.doc = doc
        self.host = bool(host)
        # Stable across socket reconnects. Host sorts last to win clock ties.
        self.writer = _HOST if host else secrets.randbelow(_HOST)
        self.remote = None
        self.base = hashlib.sha256(doc.doc.stream).hexdigest()
        self.existing = {(m.page_no, m.annot.info['id']) for m in doc.markups()}
        self.initial_ids = {_xget(doc.doc, m.xref, _KEY) for m in doc.markups()} - {None}
        self.layout = self._layout()
        self.records = {}
        self.local = {}
        self.clock = 0
        self.revision = doc.revision
        self.conflicts = 0
        self.ready = False

    def _layout(self):
        return [(tuple(p.rect), p.rotation) for p in self.doc.doc]

    def hello(self, *, reset=True):
        if reset:
            self.ready = False
            self.remote = None
        return {'type': 'review-2', 'base': self.base, 'writer': self.writer}

    def identify(self, msg):
        if (type(msg) is not dict or msg.keys() != {'type', 'base', 'writer'}
                or msg['type'] != 'review-2' or msg['base'] != self.base):
            raise ValueError('Different starting PDFs or incompatible versions. Open identical saved copies.')
        writer = msg['writer']
        _check(type(writer) is int and (0 <= writer < _HOST if self.host else writer == _HOST))
        return writer

    def _scan(self):
        marks = {}
        for m in self.doc.markups():
            if not m.can_copy or _xget(self.doc.doc, m.xref, 'OR_Legend') or _xget(self.doc.doc, m.xref, 'OR_Space'):
                continue
            key = _xget(self.doc.doc, m.xref, _KEY)
            if key not in self.records:
                if key in self.initial_ids or (m.page_no, m.annot.info['id']) in self.existing:
                    continue
                key = uuid.uuid4().hex
                self.doc.doc.xref_set_key(m.xref, _KEY, f'({key})')
            marks[key] = m
        return marks

    def capture(self):
        if self.revision == self.doc.revision:
            return False
        if self.layout != self._layout():
            raise ValueError('Page layout changed. Start a new review with matching saved copies.')
        marks = self._scan()
        current = {k: _describe(m) for k, m in marks.items()}
        changed = False
        for key in current.keys() | self.local.keys():
            value = current.get(key)
            if value == self.local.get(key):
                continue
            if value is not None:
                _check_shape(self.doc, value)
            self.clock += 1
            old = self.records.get(key)
            self.records[key] = [[self.clock, self.writer], old[0] if old else None, value]
            changed = True
        if changed:
            _snapshot(self.records)
        self.local = current
        self.revision = self.doc.revision
        return changed

    def state(self):
        return _snapshot(self.records)

    def receive(self, msg):
        if not self.ready:
            self.remote = self.identify(msg)
            self.ready = True
            return False
        return self.merge(msg, self.remote)

    def merge(self, msg, writer):
        """Merge one authenticated member's snapshot, validating before any PDF edits."""
        _check(type(msg) is dict and msg.keys() == {'type', 'records'})
        _check(msg['type'] == 'state' and type(msg['records']) is dict)
        incoming = msg['records']
        _check(len(incoming.keys() | self.records.keys()) <= 2000 and _size(msg) <= _LIMIT)
        changes = {}
        conflicts = 0
        for key, entry in incoming.items():
            _check(type(key) is str and re.fullmatch('[0-9a-f]{32}', key) and key not in self.initial_ids)
            _check(type(entry) is list and len(entry) == 3)
            version, parent, data = entry
            for v in ([version] if parent is None else [version, parent]):
                _check(type(v) is list and len(v) == 2 and type(v[0]) is int and 0 < v[0] < 2**53
                       and type(v[1]) is int and 0 <= v[1] <= _HOST)
            _check(parent is None or parent[0] < version[0])
            _check(version[0] <= self.clock + 1_000_000)
            old = self.records.get(key)
            if data is not None:
                _check_shape(self.doc, data)
            if old and version <= old[0]:
                _check(version != old[0] or entry == old)
                continue
            # Only the host may relay a newer version written by another member.
            _check(version[1] != self.writer and (not self.host or version[1] == writer))
            if old and parent != old[0] and old[1] == parent and old[2] != data:
                conflicts += 1
            changes[key] = entry
        if not changes:
            return False
        merged = self.records | changes
        _snapshot(merged)  # Two individually valid snapshots may exceed the combined limit.
        marks = self._scan()
        local = self.local.copy()
        with undo_step(self.doc):
            for key, (_, _, data) in changes.items():
                if key in marks:
                    self.doc.delete(marks[key])
                    local.pop(key, None)
                if data is not None:
                    local[key] = _insert(self.doc, key, data)
        self.records = merged
        self.conflicts += conflicts
        self.clock = max(self.clock, *(entry[0][0] for entry in changes.values()))
        self.local = local
        self.revision = self.doc.revision
        return True
