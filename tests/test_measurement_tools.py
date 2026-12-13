import math

import pytest

from openrevu.core import Document, Markup, Scale
from openrevu.toolchest import ToolChest


def sheet(rotation=0):
    d = Document()
    d.doc.new_page().set_rotation(rotation)
    return d


@pytest.fixture
def chest(tmp_path):
    return ToolChest(str(tmp_path / 'tools.json'))


def test_count_style_custom_columns_and_undo(chest):
    src = sheet()
    src.add_column('Code')
    src.add_column('Price', 'number')
    src.add_column('Trade', 'choice', ['Electrical'])
    src.add_column('Missing')
    src.add_column('Other')
    src.add_count(0, (20, 20), group='Outlets')
    m = src.markups()[0]
    m.set_width(4)
    m.set_colors(stroke=(0, 0, 1), fill=(1, 0, 0))
    m.set_opacity(0.5)
    m.set_comment('Double')
    m.set_status('Completed')
    for name, value in [('Code', 'A'), ('Price', 9), ('Trade', 'Electrical'), ('Missing', 'x'), ('Other', 'y')]:
        m.set_custom(name, value)
    assert not m.can_copy and chest.can_add(m)
    chest.add('Fixture', m)
    dst = sheet(90)
    dst.add_column('Code')
    dst.add_column('Price', 'number')
    dst.add_column('Trade', 'choice', ['HVAC'])
    dst.add_column('Other', 'number')
    ToolChest(chest.path).place(dst, 'Fixture', 0, (200, 250))
    n, = dst.markups()
    assert n.measurement() == ('count', 1, 'ea')
    assert n.subject == 'Outlets' and n.comment == 'Double' and not n.status
    assert n.custom() == {'Code': 'A', 'Price': 9}
    assert tuple(n.rect.tl) == pytest.approx((200, 250))
    assert n.annot.colors == m.annot.colors and n.annot.opacity == 0.5 and n.annot.border['width'] == 4
    assert dst.undo() and not dst.markups()
    assert dst.redo() and dst.markups()[0].custom() == {'Code': 'A', 'Price': 9}


@pytest.mark.parametrize('multi', [True, False])
def test_length_target_viewport_and_label(chest, multi):
    src = sheet()
    src.add_length(0, [(10, 10), (30, 10)] + ([(30, 30)] if multi else []), label=multi, subject='Cable')
    chest.add('Cable', src.markups()[0])
    dst = sheet(270)
    dst.add_viewport(0, (100, 100, 200, 200), Scale('m', 0.5))
    ToolChest(chest.path).place(dst, 'Cable', 0, (110, 110))
    m, = dst.markups()
    assert m.measurement() == ('length', 20 if multi else 10, 'm')
    assert [c.comment for c in m._children_markups()] == ([dst.fmt('length', 20, 'm')] if multi else [])
    assert dst.undo() and not dst.markups(include_children=True)


@pytest.mark.parametrize('shape,expected', [('ellipse', math.pi * 10 * 5), ('area', 195), ('perimeter', 60)])
def test_target_area_cutout_and_perimeter(chest, shape, expected):
    src = sheet()
    rect = (10, 10, 50, 30)
    if shape == 'ellipse':
        src.add_ellipse_area(0, rect)
    elif shape == 'area':
        src.add_rect_area(0, rect, cutouts=[[(20, 15), (30, 15), (30, 19)]])
    else:
        src.add_perimeter(0, [(10, 10), (50, 10), (50, 30), (10, 30)])
    chest.add(shape, src.markups()[0])
    dst = sheet(90)
    dst.set_scale(Scale('cm', 0.5), page=0)
    ToolChest(chest.path).place(dst, shape, 0, (120, 120))
    m, = dst.markups()
    assert m.measurement() == ('perimeter' if shape == 'perimeter' else 'area', pytest.approx(expected), 'cm')
    assert tuple(m.rect.tl) == pytest.approx((120, 120))
    assert len(m._children_markups()) == (2 if shape == 'area' else 1)
    assert dst.undo() and not dst.markups(include_children=True)


def test_volume_depth_angle_and_diameter(chest):
    src, dst = sheet(), sheet()
    src.set_scale(Scale('ft', 1))
    dst.set_scale(Scale('in', 0.5))
    src.add_area(0, [(0, 0), (10, 0), (10, 10)], depth=2)
    src.add_angle(0, (0, 0), (10, 0), (10, 10))
    src.add_diameter(0, (20, 40), (40, 40))
    for i, m in enumerate(src.markups()):
        chest.add(m.subject, m)
        chest.place(dst, m.subject, 0, (100, 100 + 100 * i))
    assert dst.takeoff() == pytest.approx({('volume', 'in'): 300, ('angle', 'deg'): 90, ('diameter', 'in'): 10})


def test_placement_failure_rolls_back_parent_and_label(chest, monkeypatch):
    d = sheet()
    d.add_column('Code')
    d.add_length(0, [(10, 20), (30, 40)])
    m, = d.markups()
    m.set_custom('Code', 'A')
    chest.add('Cable', m)

    def fail(*args):
        raise ValueError('failed field write')

    monkeypatch.setattr(Markup, 'set_custom', fail)
    with pytest.raises(ValueError, match='failed field write'):
        chest.place(d, 'Cable', 0, (50, 60))
    assert len(d.markups(include_children=True)) == 2
    assert d.undo() and not d.markups()[0].custom()


def test_reject_non_tools_and_invalid_geometry(chest):
    src = sheet()
    src.add_stamp(0, (0, 0, 100, 50))
    src.add_length(0, [(0, 0), (50, 50)])
    stamp, length, label = src.markups(include_children=True)
    for unsupported in (stamp, label):
        assert not chest.can_add(unsupported)
        with pytest.raises(ValueError):
            chest.add('bad', unsupported)
    chest.add('valid', length)
    chest.items['valid']['vertices'] = [[0, 0]]
    with pytest.raises(ValueError):
        chest.place(src, 'valid', 0, (100, 100))
    assert len(src.markups()) == 2
