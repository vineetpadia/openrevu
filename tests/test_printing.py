import pymupdf as fitz
import pytest
from PyQt5 import QtPrintSupport as P, QtWidgets as W
from openrevu import printing
from .test_gui import win, app


@pytest.mark.parametrize('mode, expected', [(P.QPrinter.AllPages, [0, 1, 2]),
                                          (P.QPrinter.CurrentPage, [1]), (P.QPrinter.PageRange, [1, 2])])
def test_print_dialog_pages_and_bands(win, tmp_path, monkeypatch, mode, expected):
    output = str(tmp_path / 'print.pdf')
    win.cv.goto_page(1)
    calls = []
    render = win.doc.render

    def record(i, scale, clip=None):
        calls.append((i, clip))
        return render(i, scale, clip)

    def accept(dialog):
        printer = dialog.printer()
        printer.setOutputFormat(P.QPrinter.PdfFormat)
        printer.setOutputFileName(output)
        printer.setResolution(100)
        printer.setFromTo(2, 3)
        printer.setPrintRange(mode)
        return W.QDialog.Accepted

    monkeypatch.setattr(win.doc, 'render', record)
    monkeypatch.setattr(P.QPrintDialog, 'exec_', accept)
    monkeypatch.setattr(printing, 'BAND_BYTES', 512 * 1024)
    win.print_doc()
    assert sorted({i for i, _ in calls}) == expected
    assert len(calls) > len(expected) and all(clip for _, clip in calls)
    with fitz.open(output) as printed:
        assert len(printed) == len(expected)
        for page in printed:
            assert min(page.get_pixmap().samples) < 180


def test_print_cancel_after_first_band(win, tmp_path):
    printer = P.QPrinter()
    printer.setOutputFileName(str(tmp_path / 'cancel.pdf'))
    seen = []
    assert not printing.print_document(printer, win.doc, lambda n, total: seen.append(n) or n == 0)
    assert seen == [0, 1]
