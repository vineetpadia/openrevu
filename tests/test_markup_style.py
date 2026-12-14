from datetime import date

import pymupdf as fitz
import pytest
from PyQt5 import QtWidgets as W

from openrevu import markup_style as style
from openrevu.core import Document, Scale


@pytest.fixture
def doc():
    d = Document()
    d.doc.new_page()
    d.author = 'A. Reviewer'
    return d


@pytest.mark.parametrize('points', [[(60, 60), (240, 60)], [(60, 60), (240, 60), (240, 145)]])
def test_measurement_styles_survive_save_and_undo(doc, points, tmp_path):
    doc.set_scale(Scale.from_ratio(1, 12, 'ft'), page=0)
    doc.add_length(0, points)
    m = doc.markups()[0]
    m.set_status('Reviewed')
    doc.add_column('Trade')
    m.set_custom('Trade', 'Drywall')
    doc.add_reply(m, 'Check')
    measure = m.measurement()
    native = doc.doc.xref_get_key(m.xref, 'Measure')
    doc.clear_history()
    assert style.apply_style(m, pattern='Dash-dot', start='Circle', end='Closed arrow')
    assert not style.apply_style(m, **style.StyleDialog(None, m).values())
    assert doc.undo()
    original = doc.markups()[0]
    assert not original.annot.border['dashes'] and original.annot.line_ends == (0, 0)
    assert not doc.undo() and doc.redo()
    path = str(tmp_path / 'style.pdf')
    doc.save(path)
    reopened = Document(path)
    m = reopened.markups()[0]
    assert m.measurement() == measure and m.points() == points
    assert reopened.scale_for(0) == doc.scale_for(0)
    assert reopened.doc.xref_get_key(m.xref, 'Measure') == native
    assert m.status == 'Reviewed' and m.custom() == {'Trade': 'Drywall'}
    assert m.replies() == [('A. Reviewer', 'Check')]
    assert any(child.subject == 'Label' for child in m._children_markups())
    a = m.annot
    assert a.line_ends == (fitz.PDF_ANNOT_LE_CIRCLE, fitz.PDF_ANNOT_LE_CLOSED_ARROW)
    assert a.border['width'] == 1.5 and a.border['style'] == 'D'
    assert a.border['dashes'] == (8, 3, 1, 3)
    assert b'[8 3 1 3]' in a._getAP() and b'[] 0 d' in a._getAP()
    assert style.apply_style(m, pattern='Solid', end='None')
    assert not a.border['dashes'] and b'[8 3 1 3]' not in a._getAP()
    assert a.line_ends == (fitz.PDF_ANNOT_LE_CIRCLE, 0)


def test_rendered_dash_gaps_and_validation(doc):
    doc.add_rect(0, (40, 40, 210, 100), width=2, fill=(1, 1, 0))
    m = doc.markups()[0]
    doc.clear_history()
    with pytest.raises(ValueError):
        style.apply_style(m, pattern='Dashed', end='Square')
    assert not doc.undo()
    assert style.apply_style(m, pattern='Dashed')
    assert m.annot.colors['fill'] == [1, 1, 0]
    image = doc.render(0)
    assert image.pixel(42, 99) == (255, 0, 0)
    assert image.pixel(47, 99) == (255, 255, 0)
    assert list(style.StyleDialog(None, m).fields) == ['pattern']


def test_freetext_appearance_and_undo(doc, tmp_path):
    doc.add_text(0, (10, 30, 210, 110), 'Check dimensions', color=(0, 0, 1), fontsize=11)
    m = doc.markups()[0]
    m.set_status('Accepted')
    doc.clear_history()
    for invalid in (0, 400, float('nan')):
        with pytest.raises(ValueError):
            style.apply_style(m, fontsize=invalid)
    assert not doc.undo()
    dialog = style.StyleDialog(None, m)
    assert dialog.values() == {'fontsize': 11}
    dialog.fields['fontsize'].setValue(17.5)
    style.apply_style(m, **dialog.values())
    assert doc.undo() and style.font_size(doc.markups()[0]) == 11
    assert doc.redo()
    path = str(tmp_path / 'text.pdf')
    doc.save(path)
    reopened = Document(path)
    m = reopened.markups()[0]
    assert m.comment == 'Check dimensions' and m.status == 'Accepted'
    assert style.font_size(m) == 17.5
    assert b'17.5 Tf' in m.annot._getAP() and b'0 0 1 rg' in m.annot._getAP()


@pytest.mark.parametrize('rotation', [0, 90, 180, 270])
def test_stamp_fields_placement_and_undo(doc, rotation, tmp_path):
    pg = doc.doc.new_page()
    pg.set_rotation(rotation)
    doc.clear_history()
    with pytest.raises(ValueError):
        style.add_dynamic_stamp(doc, 1, (0, 0), ' ', author=False, page=False, dated=False)
    assert not doc.undo()
    style.add_dynamic_stamp(doc, 1, (0, 0), 'Approved <B>')
    m = doc.markups()[0]
    assert m.kind == 'Stamp' and m.author == doc.author
    expected = f'Approved <B>\nA. Reviewer  ·  {date.today().isoformat()}  ·  Page 2 of 2'
    assert m.comment == expected
    assert tuple(m.rect) == pytest.approx((0, 0, 216, 54))
    image = doc.render(1)
    for y0, y1 in [(6, 30), (34, 49)]:
        assert any(image.pixel(x, y)[0] < 100 for y in range(y0, y1) for x in range(10, 206))
    assert doc.undo() and not doc.markups() and doc.redo()
    path = str(tmp_path / 'stamp.pdf')
    doc.save(path)
    assert Document(path).markups()[0].comment == expected


def test_gui_hooks_cancel_and_accept(doc, tmp_path, monkeypatch):
    from openrevu.gui import Main
    doc.add_line(0, (10, 10), (200, 50))
    path = str(tmp_path / 'hooks.pdf')
    doc.save(path)
    win = Main(path)
    menu = W.QMenu(win)
    m = win.doc.markups()[0]
    action = style.add_context_actions(win, menu, m)
    monkeypatch.setattr(style.StyleDialog, 'exec_', lambda self: 0)
    action.trigger()
    assert not win.doc.undo()

    def choose(dialog):
        dialog.fields['end'].setCurrentText('Slash')
        return 1

    monkeypatch.setattr(style.StyleDialog, 'exec_', choose)
    action.trigger()
    assert m.annot.line_ends == (0, fitz.PDF_ANNOT_LE_SLASH)

    def customize(dialog):
        dialog.text.setText('Recheck')
        dialog.checks['author'].setChecked(False)
        dialog.checks['dated'].setChecked(False)
        return 1

    monkeypatch.setattr(style.StampDialog, 'exec_', customize)
    style.add_context_actions(win, menu, None, 0, (220, 180)).trigger()
    stamp = win.doc.markups()[-1]
    assert stamp.comment == 'Recheck\nPage 1 of 1'
    assert stamp.rect == fitz.Rect(112, 153, 328, 207)
    assert style.add_context_actions(win, menu, stamp) is None
    style.add_stamp_action(win, menu).trigger()
    assert win.mk_table.rowCount() == 3
    win.deleteLater()
