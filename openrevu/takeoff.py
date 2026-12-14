"""Modeless takeoff workspace. Call refresh(window) on edits and render_legends(doc) before save."""
from PyQt5 import QtCore, QtWidgets as W
import pymupdf as fitz

from .takeoff_model import (HEADERS, SUMMARY_HEADERS, Assembly, add_legend, add_space, assemblies,
                            cost_summary, export_csv, export_xlsx,
                            is_space, render_legends, rows, set_assembly, set_formula, space_for,
                            spaces, unit_text, values)

__all__ = ['open_workspace', 'refresh', 'render_legends', 'add_space', 'add_legend', 'spaces',
           'space_for', 'is_space', 'values', 'set_formula', 'Assembly', 'set_assembly', 'export_csv',
           'export_xlsx', 'cost_summary']


def open_workspace(window):
    if not window._need_doc():
        return
    dialog = getattr(window, '_takeoff', None)
    if dialog is None:
        dialog = window._takeoff = Workspace(window)
    dialog.showNormal()
    refresh(window)
    dialog.raise_()
    dialog.activateWindow()
    return dialog


def refresh(window):
    """Call from Main._after_change, before populating the Markups List."""
    if window.doc:
        dirty = render_legends(window.doc)
        if dirty:
            window.cv.invalidate(dirty)
    dialog = getattr(window, '_takeoff', None)
    if dialog and dialog.isVisible():
        dialog.reload()


def _button(title, action):
    button = W.QPushButton(title, autoDefault=False)
    button.clicked.connect(action)
    return button


def _combo(placeholder):
    combo = W.QComboBox(editable=True, insertPolicy=W.QComboBox.NoInsert)
    combo.lineEdit().setPlaceholderText(placeholder)
    return combo


def _rate(label):
    spin = W.QDoubleSpinBox(maximum=1e9, decimals=4, prefix='$ ')
    spin.setToolTip(label + ' cost per measured unit')
    return spin


class Workspace(W.QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.main = window
        self.pending = self.canvas = self.document = self.watched = None
        self.resize(950, 490)
        layout = W.QVBoxLayout(self)
        self.tabs = W.QTabWidget()
        layout.addWidget(self.tabs)
        self.formula = _combo('Column name')
        self.expression = W.QLineEdit(placeholderText='Value * [Unit price]')
        self.formula.activated.connect(self._load_formula)
        self._tab('Formula columns', 'Use Value (measurement), numeric columns, + − * / and parentheses. '
                  'Wrap names with spaces in [ ]. Missing inputs show #ERR.',
                  self.formula, self.expression, _button('Save formula', self._formula),
                  _button('Remove', self._remove_formula))
        self.assembly = _combo('Assembly name')
        self.assembly.activated.connect(self._load_assembly)
        self.target = W.QComboBox()
        self.material, self.labor = _rate('Material'), _rate('Labor')
        self.waste = W.QDoubleSpinBox(maximum=10000, decimals=2, suffix=' %')
        self.waste.setToolTip('Extra material only. Enter 10 for 10% waste.')
        self._tab('Assemblies', 'Name an assembly and set unit costs for the selected subject. '
                  'Waste increases material only. Matching assemblies add together.', self.assembly, self.target,
                  'Material', self.material, 'Waste', self.waste, 'Labor', self.labor,
                  _button('Save', self._assembly), _button('Remove', self._remove_assembly))
        self.tabs.setCurrentIndex(1)
        self.space = W.QLineEdit(placeholderText='Space name, e.g. Lobby')
        self.scope = W.QComboBox()
        self.scope.addItems(['Page only', 'Whole document'])
        self._tab('Spaces && legends', 'Drag a box on the drawing. The smallest space containing a measurement’s center wins. '
                  'Rename a space via Comment. Select a box to move or delete it.', self.space,
                  _button('Draw space', self._space), self.scope, _button('Draw legend', self._legend))
        views = W.QHBoxLayout()
        layout.addLayout(views)
        self.view = W.QComboBox()
        self.view.addItems(['Measurements', 'By space', 'By subject'])
        self.view.currentIndexChanged.connect(self._show_rows)
        views.addWidget(self.view)
        self.status = W.QLabel()
        views.addWidget(self.status, 1)
        views.addWidget(_button('Refresh', lambda: refresh(window)))
        self.table = W.QTableWidget(editTriggers=W.QAbstractItemView.NoEditTriggers,
                                    selectionBehavior=W.QAbstractItemView.SelectRows, alternatingRowColors=True)
        self.table.verticalHeader().hide()
        self.table.cellDoubleClicked.connect(self._jump)
        layout.addWidget(self.table)
        bar = W.QHBoxLayout()
        layout.addLayout(bar)
        self.summary = W.QLabel()
        bar.addWidget(self.summary, 1)
        bar.addWidget(_button('Excel…', self._excel))
        bar.addWidget(_button('Export CSV…', self._export))
        bar.addWidget(_button('Close', self.close))
        window.tabs.currentChanged.connect(self._tab_changed)

    def _tab(self, title, hint, *widgets):
        panel = W.QWidget()
        layout = W.QVBoxLayout(panel)
        line = W.QHBoxLayout()
        layout.addLayout(line)
        for widget in widgets:
            if widget == 'Material':
                line = W.QHBoxLayout()
                layout.addLayout(line)
            if isinstance(widget, str):
                widget = W.QLabel(widget)
            line.addWidget(widget, int(isinstance(widget, (W.QComboBox, W.QLineEdit))))
        layout.addWidget(W.QLabel(hint, wordWrap=True))
        self.tabs.addTab(panel, title)

    def _tab_changed(self):
        self._cancel()
        if self.isVisible():
            self.reload()

    def _watch(self, canvas):
        if canvas is self.watched:
            return
        if self.watched is not None:
            self.watched.changed.disconnect(self._canvas_changed)
        self.watched = canvas
        if canvas is not None:
            canvas.changed.connect(self._canvas_changed)

    def _canvas_changed(self):
        # Also work when embedded without a Main._after_change hook.
        if self.document and self.revision != self.document.revision:
            refresh(self.main)

    def reload(self):
        doc = self.main.doc
        if not doc:
            self.close()
            return
        self.revision = doc.revision
        self._watch(self.main.cv)
        changed = self.document is not doc
        if changed:
            self.document = doc
            self.expression.clear()
            self.space.clear()
            self.material.setValue(0)
            self.labor.setValue(0)
            self.waste.setValue(0)
        self.setWindowTitle('Takeoff — ' + self.main._title())
        items = doc.markups()
        self._xrefs = [m.xref for m in items if m.measurement()]
        self.data = data = list(rows(doc, items))
        self._show_rows()
        self.summary.setText(f'Material ${sum(r[7] for r in data):,.2f}  ·  '
                             f'Labor ${sum(r[8] for r in data):,.2f}  ·  Total ${sum(r[9] for r in data):,.2f}')
        self.formulas = {c['name']: c.get('formula', '') for c in doc.columns if c['type'] == 'formula'}
        self.rates = {a.name: a for a in assemblies(doc)}
        for combo, mapping in [(self.formula, self.formulas), (self.assembly, self.rates)]:
            name = '' if changed else combo.currentText()
            combo.clear()
            combo.addItems(list(mapping))
            combo.setCurrentText(name)
        prior = None if changed else self.target.currentData()
        targets = {a.target for a in self.rates.values()}
        for m in items:
            if m.measurement():
                kind, _, unit = m.measurement()
                targets.add((m.subject, kind, unit))
        self.target.clear()
        self.targets = sorted(targets)
        for subject, kind, unit in self.targets:
            self.target.addItem(f'{subject} · {kind} ({unit_text(kind, unit)})', (subject, kind, unit))
        if prior in targets:
            self.target.setCurrentIndex(self.targets.index(prior))

    def _show_rows(self):
        by = ('', 'Space', 'Subject')[self.view.currentIndex()]
        data = cost_summary(self.data, by) if by else self.data
        headers = [by] + SUMMARY_HEADERS if by else HEADERS + [c['name'] for c in self.document.columns]
        costs = range(3, 6) if by else range(7, 10)
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setRowCount(len(data))
        for i, row in enumerate(data):
            for j, value in enumerate(row):
                text = f'{value:,.2f}' if j in costs else str(value)
                if by and not j and not text:
                    text = '(Unassigned)'
                if not by and j == 6 and not text:
                    text = 'Unpriced'
                cell = W.QTableWidgetItem(text)
                cell.setToolTip(text if by else text + '\nDouble-click to locate')
                if isinstance(value, (float, int)):
                    cell.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                self.table.setItem(i, j, cell)
        self.table.resizeColumnsToContents()
        unpriced = sum(not row[6] for row in self.data)
        status = f'{len(self.data)} items  ·  {unpriced} unpriced'
        self.status.setText(status if by or not data else status + '  ·  Double-click to locate')

    def _jump(self, index, column):
        if self.view.currentIndex():
            return
        m = next((m for m in self.document.markups() if m.xref == self._xrefs[index]), None)
        if m:
            self.main.cv.select(m)
            self.main.cv.goto_page(m.page_no, max(0, m.rect.y0 - 80))

    def _apply(self, fn, *args, **kwargs):
        if self.main._run(fn, *args, **kwargs) is not None:
            self._canvas_changed()

    def _load_formula(self):
        if self.formula.currentText() in self.formulas:
            self.expression.setText(self.formulas[self.formula.currentText()])

    def _formula(self):
        self._apply(set_formula, self.document, self.formula.currentText(), self.expression.text())

    def _remove_formula(self):
        name = self.formula.currentText()
        if name in self.formulas:
            self.main.remove_column(name)
            self.reload()

    def _load_assembly(self):
        a = self.rates.get(self.assembly.currentText())
        if not a:
            return
        self.target.setCurrentIndex(self.targets.index(a.target))
        self.material.setValue(a.material)
        self.labor.setValue(a.labor)
        self.waste.setValue(a.waste_pct)

    def _assembly(self):
        target = self.target.currentData()
        if not target:
            return W.QMessageBox.information(self, 'Takeoff', 'Add a measurement first.')
        name = self.assembly.currentText().strip()
        if not name:
            return self.assembly.setFocus()
        self._apply(set_assembly, self.document, Assembly(name, *target, self.material.value(),
                                                        self.labor.value(), self.waste.value()))

    def _remove_assembly(self):
        name = self.assembly.currentText()
        if name in self.rates:
            self._apply(set_assembly, self.document, remove=name)
            self.assembly.clearEditText()

    def _space(self):
        name = self.space.text().strip()
        if not name:
            return self.space.setFocus()
        self._draw(add_space, name)

    def _legend(self):
        self._draw(add_legend, bool(self.scope.currentIndex()))

    def _draw(self, fn, arg):
        # Reuse Rectangle's normal drag preview, precision and coordinate transforms.
        picker = getattr(self.main, '_symbol_picker', None)
        if picker:
            picker.cancel()
        self.main.set_tool('Rectangle')
        self.canvas = self.main.cv
        self.pending = fn, arg
        self.canvas.viewport().installEventFilter(self)
        self.canvas.installEventFilter(self)
        self.main.statusBar().showMessage('Drag the takeoff box on the page · Esc to cancel')
        self.main.activateWindow()
        self.canvas.setFocus()

    def _cancel(self):
        if self.pending:
            self.pending = None
            self.canvas.viewport().removeEventFilter(self)
            self.canvas.removeEventFilter(self)
            if self.canvas.tool == 'Rectangle':
                self.main.set_tool('Select')
            self.canvas = None

    def done(self, result):
        self._cancel()
        self._watch(None)
        self.document = None
        super().done(result)

    def eventFilter(self, obj, event):
        cv = self.canvas
        if self.pending:
            if cv.tool != 'Rectangle' or (event.type() == QtCore.QEvent.KeyPress and event.key() == QtCore.Qt.Key_Escape):
                self._cancel()
            elif (event.type() == QtCore.QEvent.MouseButtonRelease and event.button() == QtCore.Qt.LeftButton
                  and cv._start is not None and cv._pg is not None):
                page, start = cv._pg, cv._start
                pt = cv._to_pdf(page, cv.mapToScene(event.pos()))
                end = cv._precision(page, pt, event.modifiers(), start)
                fn, arg = self.pending
                self._cancel()
                self._apply(fn, cv.doc, page, fitz.Rect(start, end).normalize(), arg)
                return True
        return super().eventFilter(obj, event)

    def _excel(self):
        self._save_export('xlsx', 'Excel workbook', export_xlsx)

    def _export(self):
        self._save_export('csv', 'CSV', export_csv)

    def _save_export(self, suffix, label, writer):
        path, _ = W.QFileDialog.getSaveFileName(self, 'Export takeoff', f'takeoff.{suffix}',
                                                f'{label} (*.{suffix})')
        if path:
            try:
                writer(self.document, path if path.lower().endswith('.' + suffix) else path + '.' + suffix)
            except (OSError, ValueError) as e:
                W.QMessageBox.warning(self, 'Export takeoff', str(e))
