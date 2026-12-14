"""Rectilinear PDF measurements, adapted from mdouglass95/openrevu (7fe0e47).

OpenRevu settings remain authoritative. Publish a standard representation only
where safe: never replace an existing foreign (possibly mixed or geospatial)
/VP array or a modified /Measure dictionary with a simplified reconstruction.
"""
from __future__ import annotations

import hashlib
from decimal import Decimal

import pymupdf as fitz

from .pdfobject import Reader, Ref

INTENTS = {('Line', 'LineDimension'): 'length', ('PolyLine', 'PolyLineDimension'): 'length',
           ('Polygon', 'PolygonDimension'): 'area'}
_UNITS = {"'": 'ft', '"': 'in'}
_PDF_UNITS = {v: k for k, v in _UNITS.items()}


def parse(text):
    return Reader(text.encode('latin-1', 'replace'), refs=True).parse()


def resolve(doc, val):
    for _ in range(32):
        if not isinstance(val, Ref):
            return val
        if not 0 < val.num < doc.xref_length():
            return None
        try:
            val = parse(doc.xref_object(val.num, compressed=True))
        except (ValueError, IndexError, RuntimeError):
            return None
    return None


def key(doc, xref, name):
    t, v = doc.xref_get_key(xref, name)
    if t not in ('dict', 'array', 'xref', 'name'):
        return None
    try:
        return resolve(doc, parse(v))
    except (ValueError, IndexError):
        return None


def intent(doc, xref, annot_type):
    if annot_type not in ('Line', 'PolyLine', 'Polygon'):
        return None
    kind = INTENTS.get((annot_type, str(key(doc, xref, 'IT'))))
    if kind:
        # Revu uses additional flags for more complex measurements.
        t, v = doc.xref_get_key(xref, 'MeasurementTypes')
        if t != 'null' and v != ('130' if kind == 'length' else '129'):
            return None
        if doc.xref_get_key(xref, 'SlopeType')[1] not in ('null', '0'):
            return None
    return kind


def _axis(doc, axis):
    x = resolve(doc, axis)
    fmt = resolve(doc, x[0]) if isinstance(x, list) and x else None
    if not isinstance(fmt, dict):
        return None
    c = resolve(doc, fmt.get('C'))
    if type(c) not in (int, float) or not 0 < c <= 1e38:
        return None
    u = str(resolve(doc, fmt.get('U'))).strip()
    return _UNITS.get(u, u), float(c)


def measure(doc, m):
    m = resolve(doc, m)
    if not isinstance(m, dict) or resolve(doc, m.get('Subtype', 'RL')) != 'RL':
        return None
    x = _axis(doc, m.get('X'))
    if 'Y' in m and _axis(doc, m['Y']) != x:
        return None  # OpenRevu has a single isotropic scale
    return x


def page_viewports(doc, pno):
    vp = key(doc, doc.page_xref(pno), 'VP')
    result = []
    for item in vp if isinstance(vp, list) else []:
        v = resolve(doc, item)
        if not isinstance(v, dict):
            continue
        bbox, m = resolve(doc, v.get('BBox')), measure(doc, v.get('Measure'))
        if (m and isinstance(bbox, list) and len(bbox) == 4 and
                all(type(n) in (int, float) and abs(n) < 2**31 for n in bbox)):
            r = fitz.Rect(bbox).normalize()
            if not r.is_empty:
                result.append((r, m, v.get('OR_Default') is True, 'Name' in v))
    return result


def pdf_to_visual(page):
    # PyMuPDF's transformation_matrix can omit crop offsets on rotated pages.
    cb = page.cropbox
    return fitz.Matrix(1, 0, 0, -1, -cb.x0, page.mediabox.y1 - cb.y0) * page.rotation_matrix


def copy_viewports(src, pages, dst, first):
    """insert_pdf omits /VP. Graft the original graph, including unknown entries and indirect refs."""
    m = fitz.mupdf
    for i, p in enumerate(pages, first):
        if src.xref_get_key(src.page_xref(p), 'VP')[0] == 'null':
            continue
        a, b = fitz._as_pdf_document(src), fitz._as_pdf_document(dst)
        source, dest = m.pdf_lookup_page_obj(a, p), m.pdf_lookup_page_obj(b, i)
        for name in ('VP', 'OR_VPHash'):
            if src.xref_get_key(src.page_xref(p), name)[0] != 'null':
                m.pdf_dict_puts(dest, name, m.pdf_graft_object(b, m.pdf_dict_gets(source, name)))


def _num(v):
    # PDF numbers cannot use exponent notation.
    return format(Decimal(f'{v:.10g}'), 'f')


def measure_source(unit, factor):
    u = _PDF_UNITS.get(unit, unit)
    au = 'sf' if unit == 'ft' else 'sq ' + unit
    return (f'<</Type/Measure/Subtype/RL/R({_num(1 / (factor * 72))} in = 1 {unit})'
            f'/X[<</Type/NumberFormat/U({u})/C {_num(factor)}/D 100>>]'
            f'/D[<</Type/NumberFormat/U({u})/C 1/D 100>>]'
            f'/A[<</Type/NumberFormat/U({au})/C 1/D 100>>]>>')


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _publish(doc, xref, name, value):
    """Update only untouched, direct objects emitted by this writer."""
    marker = f'OR_{name}Hash'
    t, current = doc.xref_get_key(xref, name)
    if t != 'null' and doc.xref_get_key(xref, marker) != ('string', _hash(current)):
        return False
    if t == 'null' and not value:
        return False
    doc.xref_set_key(xref, name, value or 'null')
    digest = _hash(doc.xref_get_key(xref, name)[1])
    doc.xref_set_key(xref, marker, f'({digest})' if value else 'null')
    return True


def set_page_viewports(doc, pno, page, details):
    xref = doc.page_xref(pno)
    new = []
    for i, (bbox, m, default, named) in enumerate(([page] if page else []) + details):
        if not 1e-30 <= m[1] <= 1e30:
            return
        box = ' '.join(_num(c) for c in bbox)
        nm = _hash(f'{xref} {i} {box} {m}')[:16].upper()
        new.append(f'<</Type/Viewport/BBox[{box}]' + ('/Name(Viewport)' if named else '')
                   + f'/Measure {measure_source(*m)}/NM({nm})' + ('/OR_Default true' if default else '') + '>>')
    _publish(doc, xref, 'VP', '[' + ' '.join(new) + ']' if new else None)


def mark_measurement(doc, xref, annot_type, kind, unit, factor):
    it = next(i for (t, i), k in INTENTS.items() if t == annot_type and k == kind)
    if 1e-30 <= factor <= 1e30 and _publish(doc, xref, 'Measure', measure_source(unit, factor)):
        doc.xref_set_key(xref, 'IT', '/' + it)
        doc.xref_set_key(xref, 'MeasurementTypes', '130' if kind == 'length' else '129')
