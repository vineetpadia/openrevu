"""Page-local markup selection and undoable canvas operations."""
from collections import defaultdict
from uuid import uuid4

import pymupdf as fitz

from ._util import undo_step
from .geometry import vertex_action, write_vertices

GROUP_KEY = 'OpenRevuGroup'


def group_id(m):
    kind, value = m.d.doc.xref_get_key(m.xref, GROUP_KEY)
    return value if kind == 'string' else None


class SelectionOps:
    @property
    def selected(self):
        """Primary markup used by the existing properties and review panels."""
        return self.selection[-1] if self.selection else None

    def _set_selection(self, items):
        self.selection = tuple(items)
        self._draw_selection()
        self.selection_changed.emit()

    def _page_markups(self, pno):
        return self.doc.markups(page_no=pno)

    def select(self, m, *, toggle=False, preserve=False):
        if m is None:
            return self._set_selection([])
        previous = self.selection if self.selected and self.selected.page_no == m.page_no else ()
        held = {x.xref for x in previous}
        if preserve and m.xref in held:
            return self._set_selection([x for x in previous if x.xref != m.xref] + [m])
        group = group_id(m)
        members = [x for x in self._page_markups(m.page_no) if x.xref != m.xref and group_id(x) == group] if group else []
        members.append(m)
        if toggle:
            if m.xref in held:
                removed = {x.xref for x in members}
                members = [x for x in previous if x.xref not in removed]
            else:
                members = list(previous) + members
        self._set_selection(members)

    def select_all(self):
        self._set_selection(self._page_markups(self.current_page()))

    def _marquee(self, pno, rect):
        items = self._page_markups(pno)
        chosen = {m.xref for m in items if rect.intersects(m.rect)}
        chosen.update(m.xref for m in self.selection if m.page_no == pno)
        groups = {group_id(m) for m in items if m.xref in chosen} - {None}
        self._set_selection([m for m in items if m.xref in chosen or group_id(m) in groups])

    def _edit_selection(self, operation, *, deleting=False):
        if not self.selection:
            return False
        items = self.selection
        pno = items[0].page_no
        if deleting:
            self._set_selection([])
        try:
            with undo_step(self.doc):
                for m in items:
                    operation(m)
        except Exception as exc:  # rollback reopens the PDF; discard all old handles
            self._set_selection([])
            self.invalidate([pno])
            self.changed.emit()
            self.status.emit(f'Cannot edit selection: {exc}')
            return False
        self._done([pno])
        self.selection_changed.emit()
        return True

    def delete_selection(self):
        return self._edit_selection(self.doc.delete, deleting=True)

    def group_selection(self):
        if len(self.selection) < 2:
            return self.status.emit('Select at least two markups on the same page.')
        group = f'({uuid4().hex})'
        self._edit_selection(lambda m: self.doc.doc.xref_set_key(m.xref, GROUP_KEY, group))

    def ungroup_selection(self):
        if any(map(group_id, self.selection)):
            self._edit_selection(lambda m: self.doc.doc.xref_set_key(m.xref, GROUP_KEY, 'null'))

    def move_selection(self, dx, dy):
        return self._edit_selection(lambda m: m.move(dx, dy))

    def align_selection(self, direction):
        """Align to the selection envelope; groups maintain their internal offsets."""
        units = defaultdict(list)
        for m in self.selection:
            units[group_id(m) or m.xref].append(m)
        if len(units) < 2:
            return self.status.emit('Select at least two separate markups or groups.')
        bounds = []
        for members in units.values():
            box = fitz.Rect()
            for m in members:
                box |= m.rect
            bounds.append((box, members))
        horizontal = direction in ('left', 'right', 'horizontal')
        axis = 0 if horizontal else 1
        offsets = {}
        if direction in ('horizontal', 'vertical'):
            if len(bounds) < 3:
                return self.status.emit('Select at least three items to distribute.')
            def center(item):
                return (item[0][axis] + item[0][axis + 2]) / 2
            bounds.sort(key=center)
            first = center(bounds[0])
            step = (center(bounds[-1]) - first) / (len(bounds) - 1)
            for i, item in enumerate(bounds):
                offsets.update({m.xref: first + i * step - center(item) for m in item[1]})
        else:
            edge = ('left', 'top', 'right', 'bottom').index(direction)
            target = (min if edge < 2 else max)(box[edge] for box, _ in bounds)
            for box, members in bounds:
                offsets.update({m.xref: target - box[edge] for m in members})

        def move(m):
            delta = offsets[m.xref]
            if abs(delta) > 1e-6:
                m.move(delta if horizontal else 0, 0 if horizontal else delta)
        self._edit_selection(move)

    def set_vertices(self, points):
        if len(self.selection) == 1:
            return self._edit_selection(lambda m: write_vertices(m, list(points)))

    def _apply_vertex_action(self, action):
        _, i, point = action
        points = self.selected.points()
        if point is None:
            points.pop(i)
        else:
            points.insert(i, point)
        self.set_vertices(points)

    def add_selection_actions(self, menu, pt=None):
        """Append canvas actions to the host's markup context menu."""
        if not self.selection:
            return
        if len(self.selection) == 1 and pt is not None:
            action = vertex_action(self.selected, pt, 8 / self.zoom)
            if action:
                menu.addAction(action[0], lambda: self._apply_vertex_action(action))
        if len(self.selection) > 1:
            menu.addAction('Group\tCtrl+G', self.group_selection)
            sub = menu.addMenu('Align / distribute')
            for direction in ('left', 'right', 'top', 'bottom', 'horizontal', 'vertical'):
                label = ('Distribute ' if direction in ('horizontal', 'vertical') else 'Align ') + direction
                sub.addAction(label, lambda checked=False, d=direction: self.align_selection(d))
        if any(map(group_id, self.selection)):
            menu.addAction('Ungroup\tCtrl+Shift+G', self.ungroup_selection)
