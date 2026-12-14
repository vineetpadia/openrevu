"""Edit PDF annotation appearance in place, and place resolved image stamps.

GUI hooks: add_context_actions(window, menu, markup, pno, pt) before either
context-menu return; add_stamp_action(window, menu) in a menu or toolbar.
"""
from datetime import date
from html import escape
import re

import pymupdf as fitz
from PyQt5 import QtCore, QtWidgets as W

from ._util import undo_step


PATTERNS = {"Solid": (), "Dashed": (6, 3), "Dotted": (1, 3),
            "Dash-dot": (8, 3, 1, 3), "Long dash": (12, 4)}
ENDPOINTS = {"None": fitz.PDF_ANNOT_LE_NONE, "Open arrow": fitz.PDF_ANNOT_LE_OPEN_ARROW,
             "Closed arrow": fitz.PDF_ANNOT_LE_CLOSED_ARROW, "Circle": fitz.PDF_ANNOT_LE_CIRCLE,
             "Square": fitz.PDF_ANNOT_LE_SQUARE, "Diamond": fitz.PDF_ANNOT_LE_DIAMOND,
             "Bar": fitz.PDF_ANNOT_LE_BUTT, "Slash": fitz.PDF_ANNOT_LE_SLASH,
             "Reverse open arrow": fitz.PDF_ANNOT_LE_R_OPEN_ARROW,
             "Reverse closed arrow": fitz.PDF_ANNOT_LE_R_CLOSED_ARROW}
LINES = {"Line", "PolyLine"}
STROKES = LINES | {"Square", "Circle", "Polygon", "Ink"}


def _plain_text(m):
    return m.kind == "FreeText" and m.d.doc.xref_get_key(m.xref, "RC")[0] == "null"


def font_size(m):
    da = m.d.doc.xref_get_key(m.xref, "DA")[1]
    sizes = re.findall(r"([0-9]*\.?[0-9]+)\s+Tf\b", da)
    return float(sizes[-1]) if sizes else 12.0


def apply_style(m, *, pattern=None, start=None, end=None, fontsize=None):
    """Apply named PATTERNS/ENDPOINTS or a point size. None leaves a field unchanged."""
    a = m.annot
    if fontsize is not None and (not _plain_text(m) or not 1 <= fontsize <= 288):
        raise ValueError("Choose 1–288 pt for plain FreeText.")
    if pattern is not None and (m.kind not in STROKES or pattern not in PATTERNS):
        raise ValueError("Unsupported line pattern or markup.")
    ends = None
    if start is not None or end is not None:
        if m.kind not in LINES or any(e not in ENDPOINTS for e in (start, end) if e is not None):
            raise ValueError("Unsupported endpoint or markup.")
        ends = tuple(ENDPOINTS.get(name, old) for name, old in zip((start, end), a.line_ends))
        if ends == tuple(a.line_ends):
            ends = None
    if pattern is not None and PATTERNS[pattern] == tuple(a.border['dashes'] or ()):
        pattern = None
    if fontsize is not None and fontsize == font_size(m):
        fontsize = None
    if pattern is None and ends is None and fontsize is None:
        return False
    with undo_step(m.d):
        if pattern is not None:
            dashes = PATTERNS[pattern]
            a.set_border(style="D" if dashes else "S", dashes=list(dashes))
        if ends is not None:
            a.set_line_ends(*ends)
        if m.kind == "PolyLine" and any(a.line_ends):
            # PyMuPDF 1.26.5 Annot.update draws a second pair of polyline
            # endpoints over MuPDF's own. Use its native appearance pass only.
            a._update_appearance(opacity=a.opacity, blend_mode=a.blendmode, fill_color=a.colors['fill'])
            if a.border['dashes']:
                a._setAP(a._getAP().replace(b"\nS\n", b"\nS\n[] 0 d\n", 1))
        else:
            a.update(fontsize=fontsize or 0)
    return True


def _buttons(dialog, form):
    buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    return buttons.button(W.QDialogButtonBox.Ok)


class StyleDialog(W.QDialog):
    def __init__(self, parent, m):
        super().__init__(parent)
        self.setWindowTitle("Text size" if m.kind == "FreeText" else "Line style")
        form = W.QFormLayout(self)
        self.fields = {}

        def choice(key, label, choices, value):
            box = W.QComboBox()
            for name in choices:
                box.addItem(name, name)
            current = next((k for k, v in choices.items() if v == value), None)
            if current is None:
                box.insertItem(0, "Keep existing")
            box.setCurrentIndex(box.findText(current) if current else 0)
            form.addRow(label, box)
            self.fields[key] = box

        if _plain_text(m):
            size = W.QDoubleSpinBox()
            size.setRange(1, 288)
            size.setSuffix(" pt")
            size.setValue(font_size(m))
            form.addRow("Font size", size)
            form.addRow(W.QLabel("Larger text may need a larger box."))
            self.fields['fontsize'] = size
        elif m.kind in STROKES:
            choice('pattern', 'Pattern', PATTERNS, tuple(m.annot.border['dashes'] or ()))
            if m.kind in LINES:
                start, end = m.annot.line_ends
                choice('start', 'Start', ENDPOINTS, start)
                choice('end', 'End', ENDPOINTS, end)
        _buttons(self, form)

    def values(self):
        return {key: widget.value() if key == 'fontsize' else widget.currentData()
                for key, widget in self.fields.items()}


def style_dialog(window, markup):
    dialog = StyleDialog(window, markup)
    before = dialog.values()
    try:
        if dialog.exec_() and window.doc is markup.d:
            changed = {k: v for k, v in dialog.values().items() if v != before[k]}
            if changed:
                return window._run(apply_style, markup, **changed)
    finally:
        dialog.deleteLater()


def stamp_text(doc, pno, text, *, author=True, dated=True, page=True):
    """Freeze checked fields at placement; use physical 1-based PDF page numbers."""
    caption = ' '.join(text.split())
    fields = []
    if author:
        fields.append(' '.join(doc.author.split()))
    if dated:
        fields.append(date.today().isoformat())
    if page:
        fields.append(f"Page {pno + 1} of {doc.page_count}")
    return '\n'.join(filter(None, (caption, '  ·  '.join(filter(None, fields)))))


def add_dynamic_stamp(doc, pno, pt, text, **options):
    """Place a movable stamp centered on a visual page point, clamped onto the page."""
    content = stamp_text(doc, pno, text, **options)
    if not content:
        raise ValueError('Choose stamp text or at least one field.')
    target = doc._page(pno)
    bounds = target.rect
    width = min(216, bounds.width, bounds.height * 4)
    height = width / 4
    x = max(0, min(pt[0] - width / 2, bounds.width - width))
    y = max(0, min(pt[1] - height / 2, bounds.height - height))
    rect = doc._ru(pno, fitz.Rect(x, y, x + width, y + height))
    with fitz.open() as src:
        sheet = src.new_page(width=480, height=120)
        sheet.draw_rect((3, 3, 477, 117), width=4, color=(0, .4, .25))
        lines = content.split('\n')
        for i, line in enumerate(lines):
            top = 32 if len(lines) == 1 else (12 if i == 0 else 76)
            size = 21 if i else 42
            css = ("* {margin:0; font-family:sans-serif; color:#006640; white-space:nowrap;"
                   f" text-align:center; font-size:{size}pt}}")
            sheet.insert_htmlbox((12, top, 468, 112 if i else top + 60),
                                 '<b>' + escape(line) + '</b>', css=css)
        sheet.set_rotation(-target.rotation % 360)
        image = sheet.get_pixmap(dpi=144)
    with undo_step(doc):
        a = target.add_stamp_annot(rect, stamp=image)
        a.set_info(title=doc.author, subject='Stamp', content=content)
        a.update()
    return a


class StampDialog(W.QDialog):
    def __init__(self, parent, doc, pno, initial):
        super().__init__(parent)
        self.setWindowTitle('Dynamic stamp')
        form = W.QFormLayout(self)
        self.text = W.QLineEdit(initial)
        self.text.setMaxLength(100)
        self.text.selectAll()
        form.addRow('Text', self.text)
        fields = W.QHBoxLayout()
        self.checks = {}
        for name, label in [('author', 'Author'), ('dated', 'Date'), ('page', 'Page')]:
            box = W.QCheckBox(label)
            box.setChecked(True)
            fields.addWidget(box)
            self.checks[name] = box
        form.addRow('Include', fields)
        preview = W.QLabel(wordWrap=True, textFormat=QtCore.Qt.PlainText)
        preview.setMaximumWidth(380)
        form.addRow(preview)
        ok = _buttons(self, form)
        ok.setText('Place stamp')

        def refresh():
            content = stamp_text(doc, pno, self.text.text(), **self.options())
            preview.setText(content)
            ok.setEnabled(bool(content))

        self.text.textChanged.connect(refresh)
        for box in self.checks.values():
            box.toggled.connect(refresh)
        refresh()

    def options(self):
        return {key: box.isChecked() for key, box in self.checks.items()}


def stamp_dialog(window, pno=None, pt=None):
    if not window._need_doc():
        return
    cv = window.cv
    if pno is None:
        pno = cv.current_page()
    if pt is None:
        pt = cv._to_pdf(pno, cv.mapToScene(cv.viewport().rect().center()))
    doc = window.doc
    dialog = StampDialog(window, doc, pno, window.w_stamp.currentText())
    try:
        if dialog.exec_() and window.doc is doc:
            return window._run(add_dynamic_stamp, doc, pno, pt, dialog.text.text(), **dialog.options())
    finally:
        dialog.deleteLater()


def add_stamp_action(window, menu):
    return menu.addAction('Dynamic stamp…', lambda: stamp_dialog(window))


def add_context_actions(window, menu, markup, pno=None, pt=None):
    if markup is None:
        if pno is not None and pt is not None:
            return menu.addAction('Dynamic stamp here…', lambda: stamp_dialog(window, pno, pt))
    elif markup.kind in STROKES or _plain_text(markup):
        label = 'Text size…' if markup.kind == 'FreeText' else 'Line style…'
        return menu.addAction(label, lambda: style_dialog(window, markup))
