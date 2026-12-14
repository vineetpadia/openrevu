"""Drawing scale presets, calibration state and viewport edits."""
from fractions import Fraction
from math import isclose

from ._util import undo_step
from .core import Scale


PRESETS = {
    **{f'Architectural · {inch}″ = 1′': Scale.from_ratio(float(Fraction(inch)), 1, 'ft')
       for inch in ('1/16', '3/32', '1/8', '3/16', '1/4', '3/8', '1/2', '3/4', '1', '1.5', '3')},
    **{f'Engineering · 1″ = {feet}′': Scale.from_ratio(1, feet, 'ft')
       for feet in (10, 20, 30, 40, 50, 60, 80, 100, 200, 500)},
    **{f'Metric · 1:{ratio} (m)': Scale.from_ratio(1, 0.0254 * ratio, 'm')
       for ratio in (1, 2, 5, 10, 20, 25, 50, 75, 100, 125, 200, 250, 500, 1000, 2000, 5000)},
}


def describe(scale):
    for label, preset in PRESETS.items():
        if scale.unit == preset.unit and isclose(scale.unit_per_pt, preset.unit_per_pt):
            return label
    return f'1 in = {72 * scale.unit_per_pt:.6g} {scale.unit}'


def default_calibrated(doc):
    return getattr(doc, 'default_scale_explicit', doc.default_scale != Scale())


def is_calibrated(doc, page):
    # A detail viewport does not calibrate the rest of the sheet.
    return page in doc.page_scales or default_calibrated(doc)


def update_scale_labels(window, doc, page):
    """Refresh both the permanent status indicator and the measurement panel."""
    calibrated = is_calibrated(doc, page)
    scale = doc.scale_for(page)
    count = sum(p == page for p, _, _ in doc.viewports)
    state = 'Calibrated' if calibrated else '⚠ UNCALIBRATED'
    status = f'Scale: 1 in = {scale.unit_per_pt * 72:.4g} {scale.unit} · {state}'
    window.lbl_scale.setText(status + (' (viewports on page)' if count else ''))
    style = ('padding: 0 10px;' if calibrated else
             'background: #ffda80; color: #462200; font-weight: bold; padding: 2px 5px;')
    if window.lbl_scale.styleSheet() != style:
        window.lbl_scale.setStyleSheet(style)
    tip = 'Page scale set.' if calibrated else 'Paper size only. Calibrate or choose a preset before measuring.'
    window.lbl_scale.setToolTip(tip)
    default = describe(doc.default_scale) if default_calibrated(doc) else 'Uncalibrated'
    note = describe(scale) if calibrated else tip
    window.scale_lbl.setText(f'<b>Page {page + 1} · {state}</b><br>{note}<br>'
                             f'Default: {default}<br>Viewports on this page: {count}')


def set_viewport_scale(doc, index, scale, *, recalculate=False):
    """Change in place: removing and re-adding would change overlap priority."""
    page, rect, _ = doc.viewports[index]
    with undo_step(doc):
        doc._remember_scales()
        doc.viewports[index] = page, rect, scale
        if recalculate:
            doc.recalculate_measurements([page])
