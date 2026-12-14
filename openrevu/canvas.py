"""Continuous-scroll PDF canvas with markup tools, selection, move and resize."""
from __future__ import annotations

from math import dist, sqrt

import pymupdf as fitz  # PyMuPDF
from PyQt5 import QtCore, QtGui, QtWidgets as W

from .core import UNITS, Document, Markup, Scale
from .geometry import SnapIndex, constrain, vertex_action, vertices
from .selection import SelectionOps
from .scale_prompt import confirm_boundary

GAP = 14
# Backdrop/detail rendering and anchored wheel previews adapted from mdouglass95's OpenRevu fork.
FULL_PAGE_PX = 8_000_000
BACKDROP_PX = 2_000_000
DETAIL_MARGIN = 0.25
ZOOM_SETTLE_MS = 150
ZOOM_MIN, ZOOM_MAX = 0.10 * 96 / 72, 8 * 96 / 72  # toolbar's 10–800% in pixels per point
DRAG_TOOLS = {"Rectangle", "Ellipse", "Line", "Arrow", "Cloud", "Highlight", "Underline", "Strikeout",
              "Squiggly", "Calibrate", "Text", "Callout", "Redact", "RectArea", "EllipseArea", "Diameter",
              "Stamp", "Signature", "Viewport", "Snapshot", "Image", "Link", "CopyText"}
POLY_TOOLS = {"Length", "Area", "Perimeter", "Volume", "Polyline"}
ANGLE_TOOLS = {"Angle"}
ALL_TOOLS = ["Select", "Rectangle", "Ellipse", "Line", "Arrow", "Polyline", "Cloud", "Pen", "Highlight",
             "Underline", "Strikeout", "Squiggly", "Text", "Callout", "Note", "Stamp", "Signature", "Redact",
             "Calibrate", "Length", "Polyline", "Perimeter", "Area", "RectArea", "EllipseArea", "Volume",
             "Diameter", "Angle", "Count"]
HANDLE = 8
# tools that need a region with both a width and a height (a straight horizontal or vertical drag has no area)
AREA_TOOLS = {"Rectangle", "Ellipse", "Cloud", "Highlight", "Underline", "Strikeout", "Squiggly", "Text", "Callout",
              "Redact", "RectArea", "EllipseArea", "Viewport", "Snapshot", "CopyText", "Link", "Image", "Stamp", "Signature"}


SNAP_TOOLS = POLY_TOOLS | ANGLE_TOOLS | {'Rectangle', 'Ellipse', 'Cloud', 'Line', 'Arrow', 'Diameter',
                                         'RectArea', 'EllipseArea', 'Viewport', 'Calibrate', 'Count'}


class Canvas(SelectionOps, W.QGraphicsView):
    snap_changed = QtCore.pyqtSignal(bool)
    status = QtCore.pyqtSignal(str)
    changed = QtCore.pyqtSignal()          # document content changed
    selection_changed = QtCore.pyqtSignal()
    page_changed = QtCore.pyqtSignal(int)
    zoom_changed = QtCore.pyqtSignal(float)
    tool_done = QtCore.pyqtSignal()  # a markup was placed with the current tool
    context_requested = QtCore.pyqtSignal(object, QtCore.QPoint, int, tuple)  # markup|None, global pos, page, pdf point

    def __init__(self, doc: Document):
        super().__init__()
        self.setScene(W.QGraphicsScene(self))
        self.setBackgroundBrush(QtGui.QColor("#595959"))
        self.setAlignment(QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop)
        self.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
        self.doc = doc
        self.zoom, self.tool = 1.25, "Select"
        self.color = (1.0, 0.0, 0.0)
        self.width, self.opacity = 1.5, 1.0
        self.fill = None  # fill colour for new rectangles/ellipses; None = no fill
        self.stamp_text, self.count_group, self.depth = "APPROVED", "Count", 1.0
        self.selection: tuple[Markup, ...] = ()
        self.snap_enabled = False
        self._snap_page = self._snap_index = self._cue = None
        self.setMouseTracking(True)
        self.tool_chest_item = None  # callable(pno, pt) when placing a tool chest item
        self._rects: list[QtCore.QRectF] = []
        self._pix: dict[int, W.QGraphicsPixmapItem] = {}
        self._detail: dict[int, W.QGraphicsPixmapItem] = {}
        self._overlay: list = []
        self._hits: list = []
        self._hit_items: list = []
        self._pg = None
        self._start = None
        self._pts: list = []
        self._mode = None   # move, resize, vertex, marquee, or pan
        self._last = None
        self._cur_page = 0
        self._zooming = False  # scrollbar values are transient during preview and layout
        self._wheel_zoom = None
        self._settle_timer = QtCore.QTimer(self, singleShot=True, interval=ZOOM_SETTLE_MS)
        self._settle_timer.timeout.connect(self._settle_wheel_zoom)
        self.horizontalScrollBar().valueChanged.connect(self.render_visible)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.relayout()
        self.set_tool("Select")

    def set_tool(self, name: str):
        self.tool = name
        self._reset()
        if name == 'Select':
            self._draw_selection()
        self.tool_chest_item = None
        shapes = {"Select": QtCore.Qt.ArrowCursor, "Pan": QtCore.Qt.OpenHandCursor, "Note": QtCore.Qt.PointingHandCursor}
        self.viewport().setCursor(shapes.get(name, QtCore.Qt.CrossCursor))

    # ---------- layout & rendering ----------
    def relayout(self):
        if self._wheel_zoom:
            return self._settle_wheel_zoom()
        self._cue = None
        self.scene().clear()
        self._pix.clear()
        self._detail.clear()
        self._overlay.clear()
        self._hit_items.clear()
        self._rects = []
        y, maxw = GAP, 0
        for p in self.doc.doc:
            w, h = p.rect.width * self.zoom, p.rect.height * self.zoom
            self._rects.append(QtCore.QRectF(0, y, w, h))
            y += h + GAP
            maxw = max(maxw, w)
        self._cur_page = max(0, min(self._cur_page, len(self._rects) - 1))
        for i, r in enumerate(self._rects):
            r.moveLeft((maxw - r.width()) / 2)
            self.scene().addRect(r, QtGui.QPen(QtCore.Qt.NoPen), QtGui.QBrush(QtCore.Qt.white)).setZValue(0)
        self.scene().setSceneRect(-GAP, 0, maxw + 2 * GAP, y)
        self.render_visible()
        self._draw_selection()
        self._draw_hits()

    def _visible_pages(self, vr, margin=1.0):
        pad = vr.height() * margin
        top, bot = vr.top() - pad, vr.bottom() + pad
        return [i for i, r in enumerate(self._rects) if r.bottom() >= top and r.top() <= bot]

    def render_visible(self):
        if self._zooming:
            return
        view = self.mapToScene(self.viewport().rect()).boundingRect()
        want = set(self._visible_pages(view))
        for i in self._pix.keys() - want:
            self._drop_page(i)
        dpr = max(1.0, self.devicePixelRatioF())
        for i in want:
            page = self._rects[i]
            pixels = page.width() * page.height() * dpr ** 2
            large = pixels > FULL_PAGE_PX
            if i not in self._pix:
                scale = self.zoom * dpr
                if large:
                    scale *= sqrt(BACKDROP_PX / pixels)
                self._pix[i] = self._add_pixmap(i, scale, 1)
            if large:
                self._render_detail(i, view, dpr)

    def _render_detail(self, i, view, dpr):
        page = self._rects[i]
        seen = view.intersected(page)
        old = self._detail.get(i)
        if seen.isEmpty() or (old and old.sceneBoundingRect().contains(seen)):
            return
        dx, dy = view.width() * DETAIL_MARGIN, view.height() * DETAIL_MARGIN
        area = view.adjusted(-dx, -dy, dx, dy).intersected(page)
        clip = fitz.Rect(*self._to_pdf(i, area.topLeft()), *self._to_pdf(i, area.bottomRight()))
        if old:
            self.scene().removeItem(old)
        self._detail[i] = self._add_pixmap(i, self.zoom * dpr, 2, clip)

    def _add_pixmap(self, i, scale, layer, clip=None):
        pix = self.doc.render(i, scale, clip)
        img = QtGui.QImage(pix.samples_mv, pix.width, pix.height, pix.stride, QtGui.QImage.Format_RGB888)
        qpix = QtGui.QPixmap.fromImage(img.copy())
        ratio = scale / self.zoom
        qpix.setDevicePixelRatio(ratio)
        item = self.scene().addPixmap(qpix)
        # MuPDF rounds the clip out to integer device pixels. Use its actual origin.
        item.setPos(self._rects[i].topLeft() + QtCore.QPointF(pix.x, pix.y) / ratio)
        item.setZValue(layer)
        return item

    def _drop_page(self, i):
        for cache in (self._pix, self._detail):
            if i in cache:
                self.scene().removeItem(cache.pop(i))

    def invalidate(self, pages=None):
        """Re-render pages (all if None) after an edit."""
        self._snap_index = self._snap_page = None
        self._clear_cue()
        if self._wheel_zoom:
            return self._settle_wheel_zoom()
        for i in list(self._pix) if pages is None else pages:
            self._drop_page(i)
        self.render_visible()
        self._draw_selection()

    def reload(self):
        """Layout changed (pages added/removed/rotated/zoomed)."""
        self._reset()
        self._snap_index = self._snap_page = None
        if self.selection:
            wanted = {(m.page_no, m._xref) for m in self.selection}
            self.selection = tuple(m for m in self.doc.markups() if (m.page_no, m.xref) in wanted)
            self.selection_changed.emit()
        self.relayout()

    def _on_scroll(self):
        if self._zooming:
            return
        self.render_visible()
        c = self.mapToScene(self.viewport().rect().center())
        for i, r in enumerate(self._rects):
            if r.top() - GAP / 2 <= c.y() <= r.bottom() + GAP / 2:
                if i != self._cur_page:
                    self._cur_page = i
                    self.page_changed.emit(i)
                break

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.render_visible()

    def goto_page(self, i, y_offset=0.0):
        self._settle_wheel_zoom()
        i = max(0, min(len(self._rects) - 1, i))
        self.verticalScrollBar().setValue(int(self._rects[i].top() - GAP + y_offset * self.zoom))
        self._cur_page = i
        self.render_visible()
        self.page_changed.emit(i)

    def current_page(self) -> int:
        return self._cur_page

    def set_zoom(self, z, anchor=None):
        pos = self.viewport().rect().center() if anchor is None else anchor
        self._zoom_to(z, pos, self._doc_point(pos))

    def _doc_point(self, pos):
        if not self._rects:
            return None
        sp = self.mapToScene(pos)
        # In a side margin, still anchor to the page at this height.
        i = min(range(len(self._rects)), key=lambda n: max(self._rects[n].top() - sp.y(),
                                                          sp.y() - self._rects[n].bottom()))
        return i, self._to_pdf(i, sp)

    def _put_under(self, pos, keep):
        if keep is None or keep[0] >= len(self._rects):
            return
        at = self.viewportTransform().map(self._to_scene(*keep))
        for bar, delta in ((self.horizontalScrollBar(), at.x() - pos.x()),
                           (self.verticalScrollBar(), at.y() - pos.y())):
            bar.setValue(bar.value() + round(delta))

    def _zoom_to(self, z, pos, keep):
        self._settle_timer.stop()
        self._wheel_zoom = None
        self._zooming = True
        try:
            self.resetTransform()
            self.zoom = max(ZOOM_MIN, min(ZOOM_MAX, z))
            self.relayout()
            self._put_under(pos, keep)
        finally:
            self._zooming = False
        self._on_scroll()
        self.zoom_changed.emit(self.zoom)

    def fit_page(self):
        if self.doc.page_count:
            pg = self.doc.doc[self._cur_page].rect
            vp = self.viewport()
            z = min((vp.width() - 2 * GAP) / pg.width, (vp.height() - 2 * GAP) / pg.height)
            self._zoom_to(z, QtCore.QPoint(vp.width() // 2, GAP), (self._cur_page, (pg.width / 2, 0)))

    def fit_width(self):
        if self.doc.page_count:
            w = max(p.rect.width for p in self.doc.doc)
            self.set_zoom((self.viewport().width() - 2 * GAP) / w)

    # ---------- coordinates ----------
    def page_at(self, scene_pt):
        for i, r in enumerate(self._rects):
            if r.adjusted(0, -GAP / 2, 0, GAP / 2).contains(scene_pt):
                return i
        return None

    def _to_pdf(self, pno, scene_pt):
        r = self._rects[pno]
        return ((scene_pt.x() - r.left()) / self.zoom, (scene_pt.y() - r.top()) / self.zoom)

    def _to_scene(self, pno, pt):
        r = self._rects[pno]
        return QtCore.QPointF(r.left() + pt[0] * self.zoom, r.top() + pt[1] * self.zoom)

    def _srect(self, pno, rect):
        return QtCore.QRectF(self._to_scene(pno, (rect[0], rect[1])), self._to_scene(pno, (rect[2], rect[3]))).normalized()

    # ---------- overlays ----------
    def _clear_overlay(self):
        for it in self._overlay:
            if it.scene():
                self.scene().removeItem(it)
        self._overlay.clear()

    def _draw_selection(self):
        self._clear_overlay()
        pen = QtGui.QPen(QtGui.QColor(0, 120, 255), 1, QtCore.Qt.DashLine)
        try:
            for m in self.selection:
                r = self._srect(m.page_no, m.rect).adjusted(-3, -3, 3, 3)
                self._overlay.append(self.scene().addRect(r, pen))
                if len(self.selection) == 1:
                    handles = [self._to_scene(m.page_no, p) for p in vertices(m)]
                    for pt in [r.bottomRight(), *handles]:
                        box = QtCore.QRectF(pt.x() - HANDLE / 2, pt.y() - HANDLE / 2, HANDLE, HANDLE)
                        self._overlay.append(self.scene().addRect(box, QtGui.QPen(pen.color()), QtGui.QBrush(QtCore.Qt.white)))
        except (RuntimeError, ValueError, IndexError):
            self.selection = ()
            return self._clear_overlay()
        for it in self._overlay:
            it.setZValue(10)

    def set_hits(self, hits):
        self._hits = hits
        self._draw_hits()

    def _draw_hits(self):
        for it in self._hit_items:
            if it.scene():
                self.scene().removeItem(it)
        self._hit_items = []
        for pno, rect in self._hits:
            if pno < len(self._rects):
                it = self.scene().addRect(self._srect(pno, rect), QtGui.QPen(QtCore.Qt.NoPen),
                                          QtGui.QBrush(QtGui.QColor(255, 200, 0, 110)))
                it.setZValue(5)
                self._hit_items.append(it)

    def set_snap_enabled(self, enabled):
        self.snap_enabled = bool(enabled)
        self._clear_cue()
        self.snap_changed.emit(self.snap_enabled)
        self.status.emit('Vector snapping on (Alt to bypass)' if enabled else 'Vector snapping off')

    def _clear_cue(self):
        if self._cue is not None:
            self.scene().removeItem(self._cue)
            self._cue = None

    def leaveEvent(self, ev):
        self._clear_cue()
        super().leaveEvent(ev)

    def _precision(self, pno, pt, modifiers, anchor=None, show=False):
        self._clear_cue()
        if self.tool not in SNAP_TOOLS and self._mode != 'vertex':
            return pt
        kind = None
        if self.snap_enabled and not modifiers & QtCore.Qt.AltModifier:
            if self._snap_page != pno:
                try:
                    self._snap_index = SnapIndex(self.doc._page(pno))
                except Exception as exc:
                    self._snap_index = None
                    self.status.emit(f'Cannot extract vectors: {exc}')
                self._snap_page = pno
            if self._snap_index is not None:
                pt, kind = self._snap_index.nearest(pt, 8 / self.zoom)
        if anchor and modifiers & QtCore.Qt.ShiftModifier:
            constrained = constrain(anchor, pt)
            if not kind or dist(pt, constrained) > 1e-6:
                kind = '45° lock'
            pt = constrained
        if show and kind:
            color = QtGui.QColor('#087e45' if kind == 'Endpoint' else '#bd3600')
            self._cue = self.scene().addRect(-5, -5, 10, 10, QtGui.QPen(color, 2))
            self._cue.setPos(self._to_scene(pno, pt))
            self._cue.setZValue(20)
            label = W.QGraphicsSimpleTextItem(kind, self._cue)
            label.setBrush(color)
            label.setPos(9, -22)
        return pt

    # ---------- mouse ----------
    def mousePressEvent(self, ev):
        self._settle_wheel_zoom()
        sp = self.mapToScene(ev.pos())
        if ev.button() == QtCore.Qt.MiddleButton:
            self._mode, self._last = "pan", ev.pos()
            return
        if ev.button() != QtCore.Qt.LeftButton:
            return super().mousePressEvent(ev)
        pno = self.page_at(sp)
        if self.tool == "Pan":
            self._mode, self._last = "pan", ev.pos()
            self._click = (ev.pos(), pno, self._to_pdf(pno, sp) if pno is not None else None)
            self.viewport().setCursor(QtCore.Qt.ClosedHandCursor)
            return
        if pno is None:
            return
        pt = self._to_pdf(pno, sp)
        if self.tool_chest_item:
            self.tool_chest_item(pno, pt)
            return
        t = self.tool
        if t == "Select":
            return self._press_select(ev, pno, pt, sp)
        if self._pg is not None and self._pg != pno and (self._pts or self._start):
            return  # multi-click tools stay on one page
        self._pg = pno
        pt = self._precision(pno, pt, ev.modifiers(), self._pts[-1] if self._pts else None, True)
        if t in DRAG_TOOLS or t == "Pen":
            self._start, self._pts = pt, [pt]
        elif t in POLY_TOOLS or t in ANGLE_TOOLS:
            if self._pts and dist(self._pts[-1], pt) < 1e-5:
                return
            self._pts.append(pt)
            if t in ANGLE_TOOLS and len(self._pts) == 3:
                self._finish_angle()
            else:
                self._preview()
        elif t == "Count":
            self.doc.add_count(pno, pt, group=self.count_group or "Count")
            self._done([pno])
        elif t == "Fill":
            try:
                _, v = self.doc.add_fill_area(pno, pt)
                self.status.emit(f"Fill area: {v:.3f} {self.doc.scale_at(pno, [pt]).unit}²")
            except (ValueError, RuntimeError) as e:
                self.status.emit(str(e))
                return  # a missed click does not end the tool
            self._done([pno])
        elif t == "Note":
            text, ok = W.QInputDialog.getText(self, "Note", "Text:")
            if ok:
                self.doc.add_note(pno, pt, text)
                self._done([pno])

    def _press_select(self, ev, pno, pt, sp):
        toggle = bool(ev.modifiers() & (QtCore.Qt.ControlModifier | QtCore.Qt.ShiftModifier))
        if not toggle and len(self.selection) == 1 and self.selected.page_no == pno:
            if ev.modifiers() & QtCore.Qt.AltModifier:
                action = vertex_action(self.selected, pt, HANDLE / self.zoom)
                if action:
                    return self._apply_vertex_action(action)
            for i, vertex in enumerate(vertices(self.selected)):
                if dist(vertex, pt) * self.zoom <= HANDLE / 2 + 1:
                    self._mode, self._start, self._pg, self._vertex = 'vertex', pt, pno, i
                    return
            hr = self._srect(pno, self.selected.rect).adjusted(-3, -3, 3, 3)
            if QtCore.QRectF(hr.right() - HANDLE, hr.bottom() - HANDLE, 2 * HANDLE, 2 * HANDLE).contains(sp):
                self._mode, self._start, self._pg = "resize", pt, pno
                return
        hit = self.doc.markup_at(pno, pt, tol=4 / self.zoom)
        if toggle:
            if hit:
                self.select(hit, toggle=True)
            else:
                self._mode, self._start, self._pg = 'marquee', pt, pno
            return
        self.select(hit, preserve=True)
        if hit:
            self._mode, self._start, self._pg = "move", pt, pno
        else:
            self._mode, self._last = "pan", ev.pos()
            self._click = (ev.pos(), pno, pt)

    def _vertex_points(self, sp, ev):
        pts = vertices(self.selected)
        i = self._vertex
        anchor = pts[i - 1 if i else 1]
        pts[i] = self._precision(self._pg, self._to_pdf(self._pg, sp), ev.modifiers(), anchor, True)
        return pts

    def mouseMoveEvent(self, ev):
        if self._mode == "pan":
            d = ev.pos() - self._last
            self._last = ev.pos()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())
            return
        sp = self.mapToScene(ev.pos())
        if self._mode == 'vertex' and self.selected:
            pts = self._vertex_points(sp, ev)
            self._pts = pts + (pts[:1] if self.selected.kind == 'Polygon' else [])
            return self._preview()
        if self._mode in ('marquee', 'move', 'resize'):
            cur = self._to_pdf(self._pg, sp)
            dx, dy = cur[0] - self._start[0], cur[1] - self._start[1]
            if self._mode == 'marquee':
                rects = [fitz.Rect(self._start, cur).normalize()]
            elif self._mode == 'move':
                rects = [m.rect + (dx, dy) * 2 for m in self.selection]
            elif self.selected:
                r = self.selected.rect
                rects = [fitz.Rect(r.x0, r.y0, max(r.x1 + dx, r.x0 + 2), max(r.y1 + dy, r.y0 + 2))]
            else:
                return
            self._clear_overlay()
            for r in rects:
                it = self.scene().addRect(self._srect(self._pg, r), QtGui.QPen(QtGui.QColor(0, 120, 255), 1.5))
                it.setZValue(10)
                self._overlay.append(it)
            return
        if not (self._start or self._pts):
            pno = self.page_at(sp)
            if pno is not None and self.tool in SNAP_TOOLS:
                self._precision(pno, self._to_pdf(pno, sp), ev.modifiers(), show=True)
            else:
                self._clear_cue()
            return super().mouseMoveEvent(ev)
        anchor = self._start or self._pts[-1]
        cur = self._precision(self._pg, self._to_pdf(self._pg, sp), ev.modifiers(), anchor, True)
        if self._start:
            self._pts = self._pts + [cur] if self.tool == "Pen" else [self._start, cur]
            self._preview()
        elif self._pts:
            self._preview(cur)

    def mouseDoubleClickEvent(self, ev):
        if self.tool == "Select":
            if self.selected and (self.selected.kind == "FreeText" or self.selected.kind == "Text"):
                text, ok = W.QInputDialog.getMultiLineText(self, "Edit text", "Text:", self.selected.comment)
                if ok:
                    self.selected.set_comment(text)
                    self._done([self.selected.page_no])
            return
        if self.tool in POLY_TOOLS and self._pts and self._pg is not None:
            pts, pno, t, d = list(self._pts), self._pg, self.tool, self.doc
            self._reset()
            need = 3 if t in ("Area", "Perimeter", "Volume") else 2
            if need == 3 and pts[0] == pts[-1]:
                pts.pop()  # clicking the first snapped vertex explicitly closes the outline
            if len(pts) < need or (t != 'Polyline' and not confirm_boundary(self, d, pno, pts)):
                return self.invalidate([pno])
            c = self.color
            if t == "Length":
                _, v = d.add_length(pno, pts); msg = f"Length: {v:.3f} {d.scale_at(pno, pts).unit}"
            elif t == "Polyline":
                d.add_polyline(pno, pts, c, self.width); msg = "Polyline added"
            elif t == "Perimeter":
                _, v = d.add_perimeter(pno, pts); msg = f"Perimeter: {v:.3f} {d.scale_at(pno, pts).unit}"
            elif t == "Area":
                _, v = d.add_area(pno, pts); msg = f"Area: {v:.3f} {d.scale_at(pno, pts).unit}²"
            else:
                _, v = d.add_area(pno, pts, depth=self.depth); msg = f"Volume: {v:.3f} {d.scale_at(pno, pts).unit}³"
            self.status.emit(msg)
            self._done([pno])

    def mouseReleaseEvent(self, ev):
        if self._mode == 'vertex':
            sp = self.mapToScene(ev.pos())
            moved = dist(self._start, self._to_pdf(self._pg, sp)) * self.zoom > 1
            pts = self._vertex_points(sp, ev) if moved and self.selected else None
            self._reset()
            if pts:
                self.set_vertices(pts)
            else:
                self._draw_selection()
            return
        mode, self._mode = self._mode, None
        if mode == "pan":
            if self.tool == "Pan":
                self.viewport().setCursor(QtCore.Qt.OpenHandCursor)
            click, self._click = getattr(self, "_click", None), None
            if click and click[1] is not None and (ev.pos() - click[0]).manhattanLength() <= 4 and self.tool in ("Select", "Pan"):
                self._follow_link(click[1], click[2])     # a click that did not drag
            return
        sp = self.mapToScene(ev.pos())
        if mode in ('marquee', 'move', 'resize'):
            pno, start = self._pg, self._start
            cur = self._to_pdf(pno, sp)
            self._reset()
            if mode == 'marquee':
                return self._marquee(pno, fitz.Rect(start, cur).normalize())
            dx, dy = cur[0] - start[0], cur[1] - start[1]
            if abs(dx) + abs(dy) <= 0.5 or not self.selected:
                return self._draw_selection()
            if mode == 'move':
                self.move_selection(dx, dy)
            else:
                r = self.selected.rect
                self._edit_selection(lambda m: m.resize(fitz.Rect(r.x0, r.y0, max(r.x1 + dx, r.x0 + 2),
                                                                  max(r.y1 + dy, r.y0 + 2))))
            return
        if not (self._start and self._pg is not None):
            return
        a = self._start
        b = self._precision(self._pg, self._to_pdf(self._pg, sp), ev.modifiers(), a)
        pts, pno, self._start, self._pts = self._pts, self._pg, None, []
        self._clear_overlay()
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) < 3 and self.tool not in ("Stamp", "Signature", "Image"):
            return self.invalidate([pno])
        self._commit_drag(pno, a, b, pts)
        self._pg = None

    def _commit_drag(self, pno, a, b, pts):
        r, t = fitz.Rect(a, b).normalize(), self.tool
        if t in AREA_TOOLS and (r.width < 1 or r.height < 1) and not (t in ("Stamp", "Signature", "Image") and r.width < 20):
            self.status.emit("Drag a region with some width and some height. A straight horizontal or vertical drag has no area.")
            return self.invalidate([pno])
        if t in ('RectArea', 'EllipseArea', 'Diameter') and not confirm_boundary(self, self.doc, pno, [a, b]):
            return self.invalidate([pno])
        try:
            self._create_markup(pno, a, b, pts)
        except (ValueError, RuntimeError) as e:     # a failure here must not end the program
            self.status.emit(f"Cannot place that markup: {e}")
            self.invalidate([pno])

    def _create_markup(self, pno, a, b, pts):
        r, t, d, c = fitz.Rect(a, b).normalize(), self.tool, self.doc, self.color
        w, op = self.width, self.opacity
        if t == "Rectangle": d.add_rect(pno, r, c, w, fill=self.fill, opacity=op)
        elif t == "Ellipse": d.add_ellipse(pno, r, c, w, fill=self.fill, opacity=op)
        elif t == "Line": d.add_line(pno, a, b, c, w)
        elif t == "Arrow": d.add_line(pno, a, b, c, w, arrow=True)
        elif t == "Cloud": d.add_cloud(pno, r, c, w)
        elif t == "Highlight": d.add_highlight(pno, r, c if c != (1.0, 0.0, 0.0) else (1, 1, 0))
        elif t == "Underline": d.add_underline(pno, r)
        elif t == "Strikeout": d.add_strikeout(pno, r)
        elif t == "Squiggly": d.add_squiggly(pno, r)
        elif t == "Pen": d.add_freehand(pno, pts, c, w)
        elif t == "Redact":
            d.mark_redaction(pno, r)
            self.status.emit("Redaction marked — use Document ▸ Apply redactions to remove content permanently")
        elif t in ("Text", "Callout"):
            text, ok = W.QInputDialog.getMultiLineText(self, t, "Text:")
            if not (ok and text):
                return self.invalidate([pno])
            if t == "Text":
                d.add_text(pno, r, text, c)
            else:
                d.add_callout(pno, r, text, (r.x0 - 30, r.y1 + 40), c)
        elif t == "Stamp":
            if r.width < 20:
                r = fitz.Rect(a[0], a[1], a[0] + 160, a[1] + 48)
            d.add_stamp(pno, r, self.stamp_text, c if c != (1.0, 0.0, 0.0) else (0, 0.5, 0))
        elif t == "Signature":
            if r.width < 20:
                r = fitz.Rect(a[0], a[1], a[0] + 180, a[1] + 54)
            d.add_signature_text(pno, r)
        elif t == "RectArea": _, v = d.add_rect_area(pno, r); self.status.emit(f"Area: {v:.3f}")
        elif t == "EllipseArea": _, v = d.add_ellipse_area(pno, r); self.status.emit(f"Area: {v:.3f}")
        elif t == "Diameter": _, v = d.add_diameter(pno, a, b); self.status.emit(f"Diameter: {v:.3f}")
        elif t == "Snapshot":
            pix = d.render(pno, 2.0, clip=r)
            img = QtGui.QImage(pix.samples, pix.width, pix.height, pix.stride, QtGui.QImage.Format_RGB888).copy()
            W.QApplication.clipboard().setImage(img)
            self.status.emit(f"Snapshot copied to the clipboard ({img.width()} x {img.height()} px). Paste it into another program.")
            return self.invalidate([pno])
        elif t == "CopyText":
            text = d._page(pno).get_text("text", clip=d._ru(pno, r), sort=True).strip()
            if not text:
                self.status.emit("There is no text in that region. A scanned page needs OCR first (Document > OCR).")
            else:
                W.QApplication.clipboard().setText(text)
                self.status.emit(f"Copied {len(text)} characters to the clipboard.")
            return self.invalidate([pno])
        elif t == "Image":
            path, _ = W.QFileDialog.getOpenFileName(self, "Choose an image", "", "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff)")
            if not path:
                return self.invalidate([pno])
            try:
                if r.width < 20:   # a click: keep the picture's own proportions
                    pm = fitz.Pixmap(path)
                    w0 = min(200.0, pm.width)
                    r = fitz.Rect(a[0], a[1], a[0] + w0, a[1] + w0 * pm.height / pm.width)
                d.add_image_stamp(pno, r, path)
            except Exception as e:  # the image libraries raise many different types for a bad file
                self.status.emit(f"Cannot use that image: {e}")
                return self.invalidate([pno])
        elif t == "Link":
            self._add_link(pno, r)
            return self._done([pno])
        elif t == "Calibrate":
            if self._calibrate(pno, a, b):
                self._done(None)
            return
        elif t == "Viewport":
            txt, ok = W.QInputDialog.getText(self, "Viewport scale", "paper inches : real length : unit  (e.g. 0.5:1:ft)", text="0.25:1:ft")
            if ok:
                try:
                    pi, rl, un = txt.split(":")
                    from .scale_prompt import scale_choice
                    sc = Scale.from_ratio(float(pi), float(rl), un.strip())
                    choice = scale_choice(self, self.doc, [pno])
                    if choice is None:
                        return
                    d.add_viewport(pno, r, sc, recalculate=choice)
                    self.status.emit("Viewport added: measurements inside it use its own scale")
                    self._done(None)
                except ValueError as e:
                    self.status.emit(f"Invalid viewport: {e}")
            return
        self._done([pno])

    def _finish_angle(self):
        pts, pno = list(self._pts), self._pg
        self._reset()
        try:
            _, deg = self.doc.add_angle(pno, *pts)
            self.status.emit(f"Angle: {deg:.2f}°")
        except ValueError as e:
            self.status.emit(str(e))
        self._done([pno])

    def _follow_link(self, pno, pt):
        """Follow the link under the point: a page link goes to the page, a web link opens in the browser."""
        try:
            links = self.doc.links(pno)
        except Exception:
            return
        p = self.doc._tu(pno, pt)
        for l in links:
            if not fitz.Rect(l["from"]).contains(p):
                continue
            if l["kind"] == fitz.LINK_GOTO and 0 <= l.get("page", -1) < self.doc.page_count:
                self.goto_page(l["page"])
                self.status.emit(f"Went to page {l['page'] + 1}.")
            elif l["kind"] == fitz.LINK_URI:
                uri = l.get("uri", "")
                if uri.lower().startswith(("http://", "https://", "mailto:")):
                    QtGui.QDesktopServices.openUrl(QtCore.QUrl(uri))
                    self.status.emit(f"Opened {uri}")
                else:   # a PDF can hold file: or javascript: links; they are never opened from here
                    self.status.emit(f"Did not open the link {uri!r}: only page, web, and e-mail links are followed.")
            else:       # launch links (a file or a program), named destinations, and anything else
                target = l.get("file") or l.get("name") or "this target"
                self.status.emit(f"Did not open the link ({target}): only page, web, and e-mail links are followed.")
            return

    def _add_link(self, pno, r):
        """Ask for a web address or a page number, and make the dragged region a link."""
        text, ok = W.QInputDialog.getText(self, "Link", "Web address (https://…) or page number:")
        text = text.strip()
        if not ok or not text:
            return
        if text.isdigit():
            n = int(text)
            if not 1 <= n <= self.doc.page_count:
                return self.status.emit(f"There is no page {n}. The document has {self.doc.page_count} page(s).")
            self.doc.add_link_goto(pno, r, n - 1)
            return self.status.emit(f"Link to page {n} added. Click it in a PDF viewer to follow it.")
        if text.lower().startswith("www."):
            text = "https://" + text
        if not text.lower().startswith(("http://", "https://", "mailto:")):
            return self.status.emit("A link needs a page number or an address that starts with http://, https://, or mailto:")
        self.doc.add_link_uri(pno, r, text)
        self.status.emit(f"Link to {text} added.")

    def _calibrate(self, pno, a, b):
        ln, ok = W.QInputDialog.getDouble(self, "Calibrate", "Real length of the dragged segment:", 10, 1e-6, 1e9, 3)
        if not ok:
            return
        unit, ok = W.QInputDialog.getItem(self, "Calibrate", "Unit:", list(UNITS), 4, False)
        if not ok:
            return
        scope, ok = W.QInputDialog.getItem(self, "Calibrate", "Apply to:", ["This page", "All pages"], 0, False)
        if not ok:
            return
        try:
            sc = Scale.from_calibration(a, b, ln, unit)
        except ValueError as e:
            return self.status.emit(str(e))
        from .scale_prompt import scale_choice
        choice = scale_choice(self, self.doc, None if scope == 'All pages' else [pno])
        if choice is None:
            return
        if scope == "All pages":
            self.doc.set_scale(sc, reset_pages=True, recalculate=choice)
        else:
            self.doc.set_scale(sc, page=pno, recalculate=choice)
        self.status.emit(f"Scale set: {ln} {unit} = {fitz.Point(a).distance_to(b):.1f} pt ({scope.lower()})")
        return True

    def _reset(self):
        self._mode = None
        self._clear_cue()
        self._pts, self._start, self._pg = [], None, None
        self._clear_overlay()

    def cancel(self):
        self._reset()
        self.tool_chest_item = None

    def _preview(self, extra=None):
        self._clear_overlay()
        if self._pg is None:
            return
        pts = self._pts + ([extra] if extra else [])
        if not pts:
            return
        sp = [self._to_scene(self._pg, p) for p in pts]
        path = QtGui.QPainterPath()
        if self.tool in ("Rectangle", "Cloud", "Highlight", "Underline", "Strikeout", "Squiggly", "Text", "Callout",
                         "Redact", "RectArea", "Stamp", "Signature") and len(sp) == 2:
            path.addRect(QtCore.QRectF(sp[0], sp[1]).normalized())
        elif self.tool in ("Ellipse", "EllipseArea") and len(sp) == 2:
            path.addEllipse(QtCore.QRectF(sp[0], sp[1]).normalized())
        else:
            path.moveTo(sp[0])
            for p in sp[1:]:
                path.lineTo(p)
        it = self.scene().addPath(path, QtGui.QPen(QtGui.QColor(0, 120, 255), 1.5, QtCore.Qt.DashLine))
        it.setZValue(10)
        self._overlay.append(it)

    def _done(self, pages):
        self.invalidate(pages)
        self.changed.emit()
        if self.tool not in ("Select", "Pan"):
            self.tool_done.emit()

    def contextMenuEvent(self, ev):
        sp = self.mapToScene(ev.pos())
        pno = self.page_at(sp)
        if pno is None:
            return
        pt = self._to_pdf(pno, sp)
        hit = self.doc.markup_at(pno, pt, tol=4 / self.zoom)
        if hit is not None:
            self.select(hit, preserve=True)
        self.context_requested.emit(hit, ev.globalPos(), pno, pt)

    def wheelEvent(self, ev):
        if not ev.modifiers() & QtCore.Qt.ControlModifier:
            self._settle_wheel_zoom()
            return super().wheelEvent(ev)
        ev.accept()
        delta = ev.angleDelta().y()
        now = self._wheel_zoom[0] if self._wheel_zoom else self.zoom
        z = max(ZOOM_MIN, min(ZOOM_MAX, now * (1.15 if delta > 0 else 1 / 1.15)))
        if not delta or z == now:
            return
        # Reuse the original anchor to avoid accumulating scrollbar rounding errors.
        pos = ev.pos()
        keep = self._wheel_zoom[2] if self._wheel_zoom and pos == self._wheel_zoom[1] else self._doc_point(pos)
        self._wheel_zoom = z, pos, keep
        self._zooming = True
        self.setTransform(QtGui.QTransform.fromScale(z / self.zoom, z / self.zoom))
        self._put_under(pos, keep)
        self._settle_timer.start()

    def _settle_wheel_zoom(self):
        if self._wheel_zoom:
            self._zoom_to(*self._wheel_zoom)

    def keyPressEvent(self, ev):
        qt, key, mods = QtCore.Qt, ev.key(), ev.modifiers()
        arrows = {qt.Key_Left: (-1, 0), qt.Key_Right: (1, 0), qt.Key_Up: (0, -1), qt.Key_Down: (0, 1)}
        if key == qt.Key_Escape:
            self.cancel()
            self.select(None)
        elif key == qt.Key_F8:
            self.set_snap_enabled(not self.snap_enabled)
        elif key == qt.Key_G and mods & qt.ControlModifier:
            self.ungroup_selection() if mods & qt.ShiftModifier else self.group_selection()
        elif ev.matches(QtGui.QKeySequence.SelectAll):
            self.select_all()
        elif key in arrows and self.selected and self.tool == 'Select':
            step = 10 if mods & qt.ShiftModifier else 1
            dx, dy = arrows[key]
            self.move_selection(dx * step, dy * step)
        elif key in (qt.Key_Delete, qt.Key_Backspace) and self.selected is not None:
            self.delete_selection()
        else:
            super().keyPressEvent(ev)
