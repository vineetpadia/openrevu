"""Visual-page geometry for the canvas. Snap tolerance is supplied in page units."""
from collections import defaultdict
from itertools import combinations
from math import dist, floor, isfinite, sqrt


def project(pt, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / (dx * dx + dy * dy or 1)
    t = max(0, min(1, t))
    return a[0] + t * dx, a[1] + t * dy


def constrain(origin, pt):
    """Project onto the closest horizontal, vertical or diagonal axis."""
    x, y = pt[0] - origin[0], pt[1] - origin[1]
    if abs(y) <= abs(x) * (sqrt(2) - 1):
        return pt[0], origin[1]
    if abs(x) <= abs(y) * (sqrt(2) - 1):
        return origin[0], pt[1]
    s = 1 if x * y > 0 else -1
    d = (x + s * y) / 2
    return origin[0] + d, origin[1] + s * d


def intersection(ab, cd):
    (x, y), b = ab
    (u, v), d = cd
    dx, dy = b[0] - x, b[1] - y
    du, dv = d[0] - u, d[1] - v
    det = dx * dv - dy * du
    if not det:
        return None
    t = ((u - x) * dv - (v - y) * du) / det
    s = ((u - x) * dy - (v - y) * dx) / det
    if 0 <= t <= 1 and 0 <= s <= 1:
        return x + t * dx, y + t * dy


class SnapIndex:
    """Bucket page vectors once, intersect only segments near the cursor."""
    def __init__(self, page):
        self.cells = defaultdict(list)
        self.long = []
        matrix = page.rotation_matrix

        def add(a, b):
            a, b = tuple(a * matrix), tuple(b * matrix)
            if not all(map(isfinite, a + b)):
                return
            xs, ys = self._cells(a, b)
            if (xs.stop - xs.start) * (ys.stop - ys.start) > 128:
                self.long.append((a, b))
                return
            for x in xs:
                for y in ys:
                    self.cells[x, y].append((a, b))

        for path in page.get_drawings():
            first = last = None
            for op, *args in path['items']:
                if op in ('re', 'qu'):
                    r = args[0]
                    for a, b in zip((r.tl, r.tr, r.br, r.bl), (r.tr, r.br, r.bl, r.tl)):
                        add(a, b)
                    first = last = None
                elif op in ('l', 'c'):
                    if last != args[0]:
                        first = args[0]
                    last = args[-1]
                    if op == 'l':
                        add(args[0], last)
                    else:  # endpoints only, never snap to a Bezier's control polygon
                        add(args[0], args[0])
                        add(last, last)
            if first is not None and path.get('closePath'):
                add(first, last)

    @staticmethod
    def _cells(a, b):
        return tuple(range(floor(min(p, q) / 48), floor(max(p, q) / 48) + 1) for p, q in zip(a, b))

    def nearest(self, pt, radius):
        x, y = pt
        xs, ys = self._cells((x - radius, y - radius), (x + radius, y + radius))
        segments = set(self.long)
        for i in xs:
            for j in ys:
                segments.update(self.cells.get((i, j), ()))
        near = []
        best, kind = pt, None
        for a, b in segments:
            if dist(pt, project(pt, a, b)) > radius:
                continue
            near.append((a, b))
            for p in (a, b):
                if dist(pt, p) <= radius:
                    radius, best, kind = dist(pt, p), p, 'Endpoint'
        # Bound work for dense hatch patterns and scanned drawings traced as paths.
        if len(near) > 96:
            near = sorted(near, key=lambda s: dist(pt, project(pt, *s)))[:96]
        for a, b in combinations(near, 2):
            p = intersection(a, b)
            if p is not None and dist(pt, p) < radius:
                radius, best, kind = dist(pt, p), p, 'Intersection'
        return best, kind


def vertices(m):
    return m.points() if m.kind in ('Line', 'PolyLine', 'Polygon') else []


def vertex_action(m, pt, radius):
    """Return the local edit (remove handle or split edge), if allowed."""
    pts = vertices(m)
    measurement = m.measurement()
    if not pts or m.kind == 'Line' or (measurement and measurement[0] == 'angle'):
        return
    closed = m.kind == 'Polygon'
    i = min(range(len(pts)), key=lambda i: dist(pt, pts[i]))
    if dist(pt, pts[i]) <= radius:
        if len(pts) > (3 if closed else 2):
            return 'Remove vertex', i, None
        return
    edges = zip(pts, pts[1:] + (pts[:1] if closed else []))
    d, i, p = min((dist(pt, project(pt, a, b)), i, project(pt, a, b)) for i, (a, b) in enumerate(edges))
    if d <= radius:
        return 'Insert vertex', i + 1, p


def write_vertices(m, points):
    """Replace geometry in-place within an undo_step, preserving metadata and links."""
    measured = m.measurement()
    kind = measured[0] if measured else None
    closed = m.kind == 'Polygon'
    if not vertices(m) or len(points) < (3 if closed else 2) or (m.kind == 'Line' and len(points) != 2):
        raise ValueError('Invalid number of vertices')
    if not all(isfinite(v) for p in points for v in p):
        raise ValueError('Coordinates must be finite')
    if kind and kind not in ('angle', 'length', 'area', 'perimeter', 'volume'):
        raise ValueError('This measurement does not support vertex editing')
    if kind == 'angle' and len(points) != 3:
        raise ValueError('Angles require three points')
    if any(dist(a, b) < 1e-5 for a, b in zip(points, points[1:] + (points[:1] if closed else []))):
        raise ValueError('Adjacent vertices must be distinct')
    if closed and m.d.scale_at(m.page_no, points).area(points) <= 0:
        raise ValueError('Polygon has no area')
    page = m._page
    crop, height = page.cropbox, page.mediabox.height
    raw = ' '.join(f'{x + crop.x0:.8f} {height - y - crop.y0:.8f}' for x, y in m.d._tus(m.page_no, points))
    m.d.doc.xref_set_key(m.xref, 'L' if m.kind == 'Line' else 'Vertices', f'[{raw}]')
    m.annot.update()
    if kind:
        m._remeasure(kind)
        if kind in ('area', 'volume') and m.measurement()[1] <= 0:
            raise ValueError('Cutouts must be smaller than the area')
