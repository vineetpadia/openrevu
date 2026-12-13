"""Shared calibration decision for drag, ratio and viewport tools."""
from PyQt5 import QtWidgets as W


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
