"""Portable measurement tools: save visual geometry, never PDF links or quantities."""
from __future__ import annotations

import math

import pymupdf as fitz

from ._util import undo_step
from .core import Markup, PARENT_KEY, DEPTH_KEY, UNITS, _xget


_GEOMETRY = {
    'count': ('Circle',),
    'length': ('Line', 'PolyLine'),
    'perimeter': ('Polygon',),
    'area': ('Polygon', 'Circle'),
    'diameter': ('Circle',),
    'angle': ('PolyLine',),
    'volume': ('Polygon',),
}


def _numbers(values, size):
    return (isinstance(values, (tuple, list)) and len(values) == size
            and all(type(x) in (int, float) and math.isfinite(x) for x in values))


def _validate(d):
    kind, shape = d['measurement'], d['kind']
    if not isinstance(kind, str) or shape not in _GEOMETRY.get(kind, ()) or not _numbers(d['rect'], 4):
        raise ValueError('Unsupported measurement tool')
    if (not isinstance(d['label'], bool) or not isinstance(d['subject'], str)
            or not isinstance(d['comment'], str) or not isinstance(d['custom'], dict)
            or not isinstance(d['column_types'], dict)):
        raise ValueError('Invalid measurement metadata')
    for name, column_type in d['column_types'].items():
        value = d['custom'].get(name)
        if not (_numbers([value], 1) if column_type == 'number' else isinstance(value, str)):
            raise ValueError(f'Invalid preset value for {name}')
    pts = d['vertices']
    if shape == 'Circle':
        if not _numbers(d['inset'], 4) or _inner_rect(d).is_empty:
            raise ValueError('Invalid circle bounds')
    elif (not isinstance(pts, list) or not all(_numbers(p, 2) for p in pts)
          or (len(pts) != 2 if shape == 'Line' else len(pts) < 3)):
        raise ValueError('Invalid measurement geometry')
    if kind == 'angle' and len(pts) != 3:
        raise ValueError('An angle needs three vertices')
    if kind == 'volume' and (not _numbers([d.get('depth')], 1) or d['depth'] <= 0 or d.get('unit') not in UNITS):
        raise ValueError('Invalid volume depth or unit')
    holes = d['cutouts']
    if (not isinstance(holes, list) or (holes and (shape != 'Polygon' or kind not in ('area', 'volume')))
            or any(not isinstance(h, list) or len(h) < 3 or not all(_numbers(p, 2) for p in h) for h in holes)):
        raise ValueError('Invalid measurement cutouts')
    for color in (d['stroke'], d['fill'] or [0]):
        if not any(_numbers(color, n) for n in (1, 3, 4)) or not all(0 <= c <= 1 for c in color):
            raise ValueError('Invalid measurement color')
    if (not _numbers([d['width'], d['opacity']], 2) or d['width'] < 0
            or not (d['opacity'] == -1 or 0 <= d['opacity'] <= 1)):
        raise ValueError('Invalid measurement style')


def _inner_rect(d):
    # Circle bounds include the PDF rectangle differences (border padding).
    l, t, r, b = d['inset']
    return fitz.Rect(d['rect']) + (l, t, -r, -b)


def describe(markup):
    if any(_xget(markup.d.doc, markup.xref, key) for key in (PARENT_KEY, 'IRT')):
        raise ValueError('Cannot save a child annotation as a tool')
    if markup.can_copy:
        return markup.to_dict()
    measure = markup.measurement()
    if not measure or measure[0] not in _GEOMETRY:
        raise ValueError('Unsupported Tool Chest markup')
    d = markup.to_dict()
    custom = markup.custom()
    if not isinstance(custom, dict):
        raise ValueError('Invalid custom fields')
    d.update(measurement=measure[0], label=False, cutouts=[], custom=custom)
    d['column_types'] = {c['name']: c['type'] for c in markup.d.columns if c['name'] in custom}
    if measure[0] == 'volume':
        d.update(depth=float(_xget(markup.d.doc, markup.xref, DEPTH_KEY) or 0), unit=measure[2])
    if markup.kind == 'Circle':
        d['inset'] = markup._rd()
    for child in markup._children_markups():
        if child.subject == 'Label' and child.kind == 'FreeText':
            d['label'] = True
        elif child.subject == 'Cutout' and child.kind == 'Polygon':
            d['cutouts'].append(child.points())
        else:
            raise ValueError('Unsupported measurement child')
    _validate(d)
    return d


def place_measurement(doc, pno, at, d):
    """Use normal takeoff constructors to resolve target viewports, units and labels."""
    _validate(d)
    dx, dy = at[0] - d['rect'][0], at[1] - d['rect'][1]

    def shift(points):
        return [(x + dx, y + dy) for x, y in points]

    kind = d['measurement']
    kw = dict(color=tuple(d['stroke']), label=d['label'], subject=d['subject'])
    with undo_step(doc):
        if d['kind'] == 'Circle':
            r = _inner_rect(d) + (dx, dy, dx, dy)
        if kind == 'count':
            a = doc.add_count(pno, (r.tl + r.br) / 2, color=kw['color'], group=d['subject'])
        elif kind == 'diameter':
            y = (r.y0 + r.y1) / 2
            a, _ = doc.add_diameter(pno, (r.x0, y), (r.x1, y), **kw)
        elif kind == 'angle':
            a, _ = doc.add_angle(pno, *shift(d['vertices']), **kw)
        elif kind == 'length':
            a, _ = doc.add_length(pno, shift(d['vertices']), **kw)
        elif kind == 'perimeter':
            a, _ = doc.add_perimeter(pno, shift(d['vertices']), **kw)
        elif d['kind'] == 'Circle':
            a, _ = doc.add_ellipse_area(pno, r, **kw)
        else:
            holes = [shift(h) for h in d['cutouts']]
            points = shift(d['vertices'])
            if kind == 'volume':
                unit = doc.scale_at(pno, points).unit
                kw['depth'] = d['depth'] * UNITS[unit] / UNITS[d['unit']]
            a, _ = doc.add_area(pno, points, cutouts=holes, **kw)

        a.set_border(width=d['width'])
        a.set_opacity(d['opacity'])
        if d['fill']:
            a.set_colors(fill=d['fill'])
        a.set_info(content=d['comment'])
        a.update()
        if d['kind'] == 'Circle':
            # Changing the width changes /RD. Restore the measured inner bounds.
            a.set_rect(doc._ru(pno, r))
            a.update()
        m = Markup(a, pno, doc._page(pno), doc)
        # Don't create columns, coerce between schemas or inject obsolete choices.
        for col in doc.columns:
            name = col['name']
            if d['column_types'].get(name) != col['type']:
                continue
            value = d['custom'][name]
            if col['type'] != 'choice' or value in col['choices']:
                m.set_custom(name, value)
        return a
