"""Same-size, same-orientation symbol matching on rendered PDF content (no annotations)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pymupdf as fitz

from ._util import undo_step
from .core import Markup

_TILE = 1024
_LIMIT = 3000


@dataclass(frozen=True)
class Match:
    page: int
    x: float
    y: float
    score: float


def _gray(display, scale, clip):
    pix = display.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip, colorspace=fitz.csGRAY)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).astype(float)


def _sums(image, h, w):
    integral = np.pad(image, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    return (integral[h:, w:] - integral[:-h, w:] - integral[h:, :-w] + integral[:-h, :-w])


def _peaks(image, template, threshold):
    """Zero-mean normalized cross-correlation. Only valid offsets, so no FFT padding needed."""
    h, w = template.shape
    rows, cols = image.shape[0] - h + 1, image.shape[1] - w + 1
    if min(rows, cols) <= 0 or image.max() == image.min():
        return
    spectrum = np.fft.rfft2(image)
    spectrum *= np.fft.rfft2(template, s=image.shape, axes=(0, 1)).conj()
    scores = np.fft.irfft2(spectrum, s=image.shape, axes=(0, 1))[:rows, :cols]
    variance = _sums(image ** 2, h, w) - _sums(image, h, w) ** 2 / template.size
    scores /= np.sqrt(np.maximum(variance, 1))
    mask = scores >= threshold
    for axis in (0, 1):
        a, b = scores.swapaxes(0, axis), mask.swapaxes(0, axis)
        b[1:] &= a[1:] > a[:-1]
        b[:-1] &= a[:-1] >= a[1:]
    for y, x in zip(*mask.nonzero()):
        yield int(x), int(y), min(1., float(scores[y, x]))


def _distinct(matches, dx, dy, existing=()):
    """Suppress nearby weaker peaks and already counted centers via a spatial grid."""
    grid = {}
    for m in existing:
        key = m.page, int(m.x // dx), int(m.y // dy)
        grid.setdefault(key, []).append(m)
    for m in sorted(matches, key=lambda m: -m.score):
        i, j = int(m.x // dx), int(m.y // dy)
        if any(abs(m.x - other.x) < dx and abs(m.y - other.y) < dy
               for x in range(i - 1, i + 2) for y in range(j - 1, j + 2)
               for other in grid.get((m.page, x, y), ())):
            continue
        grid.setdefault((m.page, i, j), []).append(m)
        yield m


def _check_size(n, limit=_LIMIT):
    if n > limit:
        raise ValueError('Too many candidates. Try fewer pages, lower sensitivity or a more distinctive symbol.')


def find_matches(pdf, source, rect, pages, sensitivity=50, progress=None):
    """Return candidate centers in rotated page points, including the exemplar if in scope."""
    rect = fitz.Rect(rect).normalize() & pdf[source].rect
    if min(rect.width, rect.height) < 4:
        raise ValueError('Draw a larger box around the symbol.')
    scale = min(2., 320 / max(rect.width, rect.height))
    template = _gray(pdf[source].get_displaylist(annots=False), scale, rect)
    if min(template.shape) < 6 or template.std() < 3:
        raise ValueError('Select a distinct symbol with some surrounding background.')
    template -= template.mean()
    template /= np.linalg.norm(template)
    h, w = template.shape
    threshold = .98 - .004 * sensitivity
    found = []
    pages = list(dict.fromkeys(pages))
    for index, page_no in enumerate(pages):
        if progress:
            progress(index, len(pages))
        display = pdf[page_no].get_displaylist(annots=False)
        bounds = (display.rect * fitz.Matrix(scale, scale)).irect
        peaks = []
        # Overlap by one template so symbols straddling tile edges are fully visible.
        for top in range(0, bounds.height - h + 1, _TILE - h):
            for left in range(0, bounds.width - w + 1, _TILE - w):
                clip = fitz.Rect(left, top, left + _TILE, top + _TILE) / fitz.Matrix(scale, scale)
                image = _gray(display, scale, clip)
                for x, y, score in _peaks(image, template, threshold):
                    peaks.append(Match(page_no, (left + x + w / 2) / scale, (top + y + h / 2) / scale, score))
                    _check_size(len(peaks), 8 * _LIMIT)
        found.extend(_distinct(peaks, rect.width / 2, rect.height / 2))
        _check_size(len(found))
    return found


def uncounted(doc, matches, rect):
    existing = []
    # Avoid scanning an entire plan set on the GUI thread for a single-sheet search.
    for page_no in {m.page for m in matches}:
        page = doc.doc[page_no]
        for annot in page.annots(types=[fitz.PDF_ANNOT_CIRCLE]):
            markup = Markup(annot, page_no, page, doc)
            measurement = markup.measurement()
            if measurement and measurement[0] == 'count':
                r = markup.rect
                existing.append(Match(page_no, (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2, 1))
    return list(_distinct(matches, rect.width / 2, rect.height / 2, existing))


def add_counts(doc, matches, rect, group):
    pending = uncounted(doc, matches, rect)
    if pending:
        with undo_step(doc):
            for m in pending:
                doc.add_count(m.page, (m.x, m.y), group=group.strip() or 'Count')
    return len(pending)


def worker(sender, snapshot, password, options):
    with sender:
        def report(index, total):
            sender.send(('progress', (index, total)))

        try:
            with fitz.open('pdf', snapshot) as pdf:
                if pdf.needs_pass and not pdf.authenticate(password or ''):
                    raise PermissionError('Cannot unlock search snapshot.')
                sender.send(('result', find_matches(pdf, **options, progress=report)))
        except Exception as exc:
            sender.send(('error', str(exc)))
