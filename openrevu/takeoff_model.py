"""PDF-backed takeoff definitions and live projections. No Qt or stored calculated values."""
from __future__ import annotations

import ast
import base64
import csv
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
import json
import math
import operator
import re

import pymupdf as fitz

from ._util import mutates
from .core import BASE_COLUMNS, _xget


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.USub: operator.neg, ast.UAdd: operator.pos}


def _number(value):
    x = float(value)
    if not math.isfinite(x):
        raise ValueError('Expected a finite number')
    return x


@lru_cache(maxsize=256)
def _parse(expr):
    """Return a small arithmetic tree and its column references; never eval PDF data."""
    if not isinstance(expr, str) or not 0 < len(expr) <= 256 or '#' in expr:
        raise ValueError('Enter a formula of 1–256 characters')
    # Bracketed column names may include spaces. Resolve them before parsing.
    refs = {}

    def reference(m):
        name = f'__ref{len(refs)}'
        refs[name] = m[1]
        return name

    try:
        tree = ast.parse(re.sub(r'\[([^\[\]]+)\]', reference, expr), mode='eval').body
    except (SyntaxError, ValueError):
        raise ValueError('Invalid formula syntax') from None
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            node.id = refs.get(node.id, node.id)
            names.add(node.id)
        elif isinstance(node, ast.Constant) and type(node.value) in (float, int):
            _number(node.value)
        elif type(node) not in (*_OPS, ast.Load, ast.BinOp, ast.UnaryOp):
            raise ValueError('Use numbers, column names, parentheses and + − * / only')
    return tree, names


def _calculate(node, lookup):
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        return lookup(node.id)
    fn = _OPS[type(node.op)]
    if isinstance(node, ast.UnaryOp):
        return fn(_calculate(node.operand, lookup))
    return _number(fn(_calculate(node.left, lookup), _calculate(node.right, lookup)))


def set_formula(doc, name, expr):
    name, expr = name.strip(), expr.strip()
    if not name or name in BASE_COLUMNS or any(c in name for c in '[];#') or ';' in expr:
        raise ValueError('Choose a unique column name. Avoid [ ] # and semicolons in names.')
    columns = {c['name']: c for c in doc.columns}
    if name in columns and columns[name]['type'] != 'formula':
        raise ValueError('That column already exists')
    columns[name] = dict(name=name, type='formula', formula=expr, choices=[])
    done = {'Value'}

    def check(key, stack):
        if key in done:
            return
        if key in stack or len(stack) >= 32:
            raise ValueError('Circular or excessively deep formula')
        col = columns.get(key)
        if not col or col['type'] not in ('formula', 'number'):
            raise ValueError(f'{key}: use Value or a numeric column')
        if col['type'] == 'formula':
            for ref in _parse(col['formula'])[1]:
                check(ref, stack | {key})
        done.add(key)

    check(name, set())
    doc.checkpoint()
    doc.columns = list(columns.values())


def values(markup, custom=None):
    """Markups List hook. Pass raw custom values if calling inside Markup.custom()."""
    data = dict(markup.custom() if custom is None else custom)
    formulas = {c['name']: c.get('formula', '') for c in markup.d.columns if c['type'] == 'formula'}
    if not formulas:
        return data
    measurement = markup.measurement()
    pending = set()
    cache = {}

    def lookup(key):
        if key == 'Value':
            return _number(measurement[1] if measurement else None)
        if key not in formulas:
            return _number(data[key])
        if key in pending or len(pending) >= 32:
            raise ValueError('Circular formula')
        if key not in cache:
            pending.add(key)
            try:
                cache[key] = _calculate(_parse(formulas[key])[0], lookup)
            except (ArithmeticError, ValueError, KeyError, TypeError, RecursionError):
                cache[key] = '#ERR'
            finally:
                pending.remove(key)
        return _number(cache[key])

    for key in formulas:
        try:
            lookup(key)
        except ValueError:
            pass
    return {**data, **cache}


@mutates
def add_space(doc, page, rect, name):
    name = name.strip()
    r = fitz.Rect(rect).normalize()
    if not name or min(r.width, r.height) < 3:
        raise ValueError('Draw a rectangle and enter a space name')
    a = doc.add_rect(page, r, (0, .52, .52), 1)
    a.set_info(subject='Space', content=name)
    a.set_border(width=1, dashes=[5, 3])
    a.update()
    doc.doc.xref_set_key(a.xref, 'OR_Space', 'true')
    return a


def is_space(m):
    return m.kind == 'Square' and _xget(m.d.doc, m.xref, 'OR_Space') == 'true'


def spaces(doc, markups=None):
    """Page index for a single refresh; smaller nested spaces take precedence."""
    index = {}
    for m in doc.markups() if markups is None else markups:
        if is_space(m):
            # A Square annotation's bounds include the stroke outside the drawn box.
            left, bottom, right, top = m._rd()
            box = m.d._rv(m.page_no, m.annot.rect + (left, top, -right, -bottom))
            index.setdefault(m.page_no, []).append((box, m.comment))
    for entries in index.values():
        entries.sort(key=lambda item: item[0].width * item[0].height)
    return index


def space_for(m, index=None):
    if index is None:
        index = spaces(m.d)
    r = m.rect
    center = (r.tl + r.br) / 2
    return next((name for box, name in index.get(m.page_no, ()) if box.contains(center)), '')


@dataclass(frozen=True)
class Assembly:
    name: str
    subject: str
    kind: str
    unit: str
    material: float
    labor: float
    waste_pct: float = 0

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError('Enter an assembly name')
        if not all(isinstance(s, str) for s in (self.subject, self.kind, self.unit)):
            raise ValueError('Invalid assembly target')
        for rate in (self.material, self.labor):
            if type(rate) not in (int, float) or _number(rate) < 0:
                raise ValueError('Use nonnegative rates')
        if type(self.waste_pct) not in (float, int) or _number(self.waste_pct) < 0:
            raise ValueError('Use a nonnegative waste percentage')

    @property
    def adjusted_material(self):
        """Material rate including waste. Labor always uses measured quantity."""
        return Decimal(str(self.material)) * (1 + Decimal(str(self.waste_pct)) / 100)

    @property
    def target(self):
        return self.subject, self.kind, self.unit


def assemblies(doc):
    value = _xget(doc.doc, doc.doc.pdf_catalog(), 'OR_Assemblies')
    if not value:
        return []
    try:
        return [Assembly(**item) for item in json.loads(base64.b64decode(value))]
    except (ValueError, TypeError, OverflowError, RecursionError):
        return []


def set_assembly(doc, assembly=None, *, remove=None):
    """Upsert by name. Multiple matching assemblies stack, never across units."""
    name = remove if assembly is None else assembly.name
    items = [a for a in assemblies(doc) if a.name != name]
    if assembly is not None:
        items.append(assembly)
    encoded = base64.b64encode(json.dumps([vars(a) for a in items]).encode()).decode()
    doc.checkpoint()
    doc.doc.xref_set_key(doc.doc.pdf_catalog(), 'OR_Assemblies', f'({encoded})')


HEADERS = ['Page', 'Space', 'Subject', 'Kind', 'Unit', 'Value', 'Assembly', 'Material', 'Labor', 'Total']


def unit_text(kind, unit):
    return {'angle': '°', 'area': unit + '²', 'volume': unit + '³'}.get(kind, unit)


def _priced_rows(doc, markups=None):
    """Keep the raw matching key alongside each CSV-compatible detail row."""
    items = doc.markups() if markups is None else list(markups)
    index = spaces(doc, items)
    rates = {}
    for a in assemblies(doc):
        rates.setdefault(a.target, []).append(a)
    prices = {key: (' + '.join(a.name for a in group),
                    sum(a.adjusted_material for a in group),
                    sum(Decimal(str(a.labor)) for a in group))
              for key, group in rates.items()}
    for m in items:
        measurement = m.measurement()
        if not measurement:
            continue
        kind, qty, unit = measurement
        target = m.subject, kind, unit
        names, mat_rate, labor_rate = prices.get(target, ('', 0, 0))
        # Match Excel ROUND: round each extended component once, after stacking.
        quantity = Decimal(str(qty))
        material, labor = (int((quantity * rate * 100).to_integral_value(rounding=ROUND_HALF_UP))
                           for rate in (mat_rate, labor_rate))
        data = values(m)
        yield target, [m.page_no + 1, space_for(m, index), m.subject, kind, unit_text(kind, unit), qty,
                       names, material / 100, labor / 100, (material + labor) / 100,
                       *(data.get(c['name'], '') for c in doc.columns)]


def rows(doc, markups=None):
    for _, row in _priced_rows(doc, markups):
        yield row


SUMMARY_HEADERS = ['Items', 'Unpriced', 'Material', 'Labor', 'Total']


def cost_summary(data, by):
    """Roll up costs, not quantities: a space or subject can contain mixed units."""
    column = {'Space': 1, 'Subject': 2}[by]
    groups = {}
    for row in data:
        totals = groups.setdefault(row[column], [0, 0, 0, 0])
        totals[0] += 1
        totals[1] += not row[6]
        totals[2] += round(row[7] * 100)
        totals[3] += round(row[8] * 100)
    return [[key, n, unpriced, mat / 100, labor / 100, (mat + labor) / 100]
            for key, (n, unpriced, mat, labor) in sorted(groups.items())]


def export_xlsx(doc, path):
    from .estimate_xlsx import write_estimate
    write_estimate(path, assemblies(doc), doc.columns, list(_priced_rows(doc)))


def export_csv(doc, path):
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        for row in [HEADERS + [c['name'] for c in doc.columns], *rows(doc)]:
            writer.writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(('=', '+', '-', '@')) else v
                             for v in row])


def _legend_text(data, page):
    totals = {}
    for p, space, subject, kind, unit, qty, _, _, _, cost, *_ in data:
        if page is None or p == page + 1:
            key = space, subject, kind, unit
            q, c = totals.get(key, (0, 0))
            totals[key] = q + qty, c + cost
    lines = ['TAKEOFF  /  ' + ('Document' if page is None else f'Page {page + 1}')]
    for (space, subject, kind, unit), (qty, cost) in sorted(totals.items()):
        label = f'{space} / {subject}' if space else subject
        lines.append(f'{label} ({kind})   {qty:,.2f} {unit}   ${cost:,.2f}')
    lines.append(f'TOTAL   ${sum(c for q, c in totals.values()):,.2f}')
    return '\n'.join(lines)


def _font_size(rect, text):
    lines = text.splitlines()
    width = max(fitz.get_text_length(s, fontsize=1) for s in lines)
    return max(1, min(11, (rect.width - 6) / width, (rect.height - 6) / (1.5 * len(lines))))


@mutates
def add_legend(doc, page, rect, whole_document=False):
    r = fitz.Rect(rect).normalize()
    if r.width < 90 or r.height < 36:
        raise ValueError('Draw a larger legend box (at least 90 × 36 points)')
    text = _legend_text(rows(doc), None if whole_document else page)
    a = doc.add_text(page, r, text, (.04, .21, .29), _font_size(r, text), (.92, .98, .98))
    a.set_info(subject='Takeoff legend')
    rotation = doc._page(page).rotation
    a.update(rotate=rotation)
    doc.doc.xref_set_key(a.xref, 'OR_LegendBox', _box_signature(r, rotation))
    doc.doc.xref_set_key(a.xref, 'OR_Legend', '/Document' if whole_document else '/Page')
    return a


def _box_signature(r, rotation):
    return f'/{r.width:.1f}_{r.height:.1f}_{rotation}'


def render_legends(doc, markups=None):
    """Refresh derived PDF appearances in place, without a new undo step. Return dirty pages."""
    dirty = set()
    items = doc.markups() if markups is None else markups
    data = None
    for m in items:
        if m.kind != 'FreeText':
            continue
        scope = _xget(doc.doc, m.xref, 'OR_Legend')
        if scope not in ('/Page', '/Document'):
            continue
        if data is None:
            data = list(rows(doc, items))
        text = _legend_text(data, None if scope == '/Document' else m.page_no)
        box = _box_signature(m.rect, m._page.rotation)
        if m.comment != text or _xget(doc.doc, m.xref, 'OR_LegendBox') != box:
            m.annot.set_info(content=text)
            m.annot.update(fontsize=_font_size(m.rect, text), rotate=m._page.rotation)
            doc.doc.xref_set_key(m.xref, 'OR_LegendBox', box)
            dirty.add(m.page_no)
    return dirty
