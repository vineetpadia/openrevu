"""Shared calibration decision for drag, ratio and viewport tools."""
from PyQt5 import QtWidgets as W

from .core import Scale
from .scale_setup import PRESETS, default_calibrated, describe, is_calibrated


def scale_targets(parent, doc, page):
    """Return (pages for recalculation prompt, setter kwargs, description) or cancel."""
    from .gui_ops import parse_pages
    scope, ok = W.QInputDialog.getItem(parent, 'Scale',
        f'Apply to (current page: {page + 1})?\nAll pages replaces page overrides. Viewports keep their scales.',
        ['This page', 'All pages', 'Page range…'], 0, False)
    if not ok:
        return None
    if scope == 'All pages':
        return None, {'reset_pages': True}, scope
    if scope == 'This page':
        return [page], {'page': page}, scope
    text, ok = W.QInputDialog.getText(parent, 'Scale', f'Pages of {doc.page_count} (e.g. 1-3,5):', text=str(page + 1))
    if not ok:
        return None
    try:
        pages = parse_pages(text, doc.page_count)
    except ValueError as e:
        W.QMessageBox.warning(parent, 'Invalid page range', str(e))
        return None
    return pages, {'pages': pages}, f'Pages {text}'


def choose_preset(parent, current=None):
    names = list(PRESETS)
    label = describe(current) if current else 'Architectural · 1/4″ = 1′'
    name, ok = W.QInputDialog.getItem(parent, 'Drawing scale', 'Choose a scale:', names,
                                     names.index(label) if label in names else 0, False)
    return PRESETS[name] if ok else None


def viewport_scale(parent, current=None):
    initial = f'1:{current.unit_per_pt * 72:.15g}:{current.unit}' if current else '0.25:1:ft'
    text, ok = W.QInputDialog.getText(parent, 'Viewport scale',
        'Paper inches : real length : unit (e.g. 0.5:1:ft)\nClear the field to choose a preset.', text=initial)
    if not ok:
        return None
    if not text.strip():
        return choose_preset(parent, current)
    if current and text == initial:
        return current
    inches, length, unit = text.split(':')
    return Scale.from_ratio(float(inches), float(length), unit.strip())


def scale_manager(parent, doc, page):
    dlg = W.QDialog(parent)
    dlg.setWindowTitle('Drawing scales')
    layout = W.QVBoxLayout(dlg)
    state = describe(doc.scale_for(page)) if is_calibrated(doc, page) else '⚠ UNCALIBRATED — set a scale before measuring'
    layout.addWidget(W.QLabel(f'<b>Page {page + 1} · {state}</b>'))
    layout.addWidget(W.QLabel('Default: ' + (describe(doc.default_scale) if default_calibrated(doc) else 'Uncalibrated')))
    tree = W.QTreeWidget()
    tree.setRootIsDecorated(False)
    tree.setHeaderLabels(['Page', 'Scope', 'Scale', 'Bounds (pt)'])
    layout.addWidget(tree)
    indices = {}
    for p, scale in sorted(doc.page_scales.items()):
        W.QTreeWidgetItem(tree, [str(p + 1), 'Page override', describe(scale)])
    for i, (p, rect, scale) in enumerate(doc.viewports):
        bounds = f'({rect.x0:.1f}, {rect.y0:.1f}) – ({rect.x1:.1f}, {rect.y1:.1f})'
        indices[tree.topLevelItemCount()] = i
        item = W.QTreeWidgetItem(tree, [str(p + 1), f'Viewport {i + 1}', describe(scale), bounds])
        if p == page:
            tree.setCurrentItem(item)
    for column in range(4):
        tree.resizeColumnToContents(column)
    layout.addWidget(W.QLabel('Select a viewport to edit it. Where viewports overlap, the last one wins.'))
    row = W.QHBoxLayout()
    layout.addLayout(row)
    actions = {'page': 'Page presets…', 'preset': 'Viewport presets…',
               'ratio': 'Edit viewport ratio…', 'remove': 'Remove viewport…'}
    buttons = {}
    action = None

    def choose(key):
        nonlocal action
        action = key
        dlg.accept()

    for key, name in actions.items():
        button = W.QPushButton(name)
        button.clicked.connect(lambda checked, k=key: choose(k))
        buttons[key] = button
        row.addWidget(button)
    close = W.QPushButton('Close')
    close.clicked.connect(dlg.reject)
    close.setDefault(True)
    row.addWidget(close)

    def selected():
        return indices.get(tree.indexOfTopLevelItem(tree.currentItem()))

    def update_actions():
        for key in ('preset', 'ratio', 'remove'):
            buttons[key].setEnabled(selected() is not None)
    tree.currentItemChanged.connect(update_actions)
    update_actions()
    dlg.resize(760, 380)
    dlg.exec_()
    return action, selected()


def confirm_boundary(parent, doc, page, points):
    """Conservative bounds check, including segments with both ends outside a viewport."""
    if not doc.viewports:
        return True
    xs, ys = zip(*points)
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    scale = doc.scale_at(page, points)
    for pno, r, other in reversed(doc.viewports):
        if pno != page or x1 < r.x0 or x0 >= r.x1 or y1 < r.y0 or y0 >= r.y1:
            continue
        if r.x0 <= x0 and x1 < r.x1 and r.y0 <= y0 and y1 < r.y1:
            break
        if other != scale or scale != doc.scale_for(page):
            return W.QMessageBox.question(parent, 'Check measurement scale',
                f'This measurement may cross a viewport boundary. Use the center scale '
                f'(1 inch = {72 * scale.unit_per_pt:g} {scale.unit}) for the entire measurement?',
                W.QMessageBox.Yes | W.QMessageBox.Cancel, W.QMessageBox.Cancel) == W.QMessageBox.Yes
    return True


def scale_choice(parent, doc, pages):
    count = 0
    for markup in doc.markups():
        if pages is not None and markup.page_no not in pages:
            continue
        measurement = markup.measurement()
        if measurement and measurement[0] not in ('angle', 'count'):
            count += 1
    if not count:
        return False
    box = W.QMessageBox(W.QMessageBox.Question, 'Change drawing scale',
                         f'{count} existing measurement(s) on the selected pages may be affected.', parent=parent)
    box.setInformativeText('Recalculate using the new scale, or keep the original values? Keeping values may mix scales in your totals.')
    recalc = box.addButton('Recalculate', W.QMessageBox.AcceptRole)
    keep = box.addButton('Keep values', W.QMessageBox.ActionRole)
    box.addButton(W.QMessageBox.Cancel)
    box.setDefaultButton(recalc)
    box.exec_()
    if box.clickedButton() is recalc:
        return True
    if box.clickedButton() is keep:
        return False
    return None
