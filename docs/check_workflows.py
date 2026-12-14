"""Opt-in desktop soak test: run with PYTHONPATH=. python docs/check_workflows.py."""
import os
import tempfile
import time
from pathlib import Path

os.environ['OPENREVU_NO_SETTINGS'] = '1'
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt5.QtWidgets import QApplication
from openrevu.gui import Main
from openrevu.core import Document, Scale
from openrevu.canvas import ZOOM_MAX
from openrevu.peer_ui import open_review
from openrevu.takeoff_model import export_xlsx, rows


def large(folder):
    path = str(folder / 'sheets.pdf')
    doc = Document()
    for i in range(250):
        page = doc.doc.new_page(width=3456, height=2592)
        page.insert_text((30, 50), f'Sheet {i + 1}')
        shape = page.new_shape()
        for j in range(200):
            shape.draw_rect((30 + j, 60 + j, 3400 - j, 2500 - j))
        shape.finish(width=.1)
        shape.commit()
    doc.set_scale(Scale.from_ratio(.25, 1, 'ft'))
    doc.save(path)
    window = Main(path)
    window.show()
    try:
        window.cv.set_zoom(ZOOM_MAX)
        for n in range(0, 250, 7):
            window.cv.goto_page(n)
            window.cv.render_visible()
            app.processEvents()
            window.doc.add_length(n, [(50, 50), (338, 50)])
        assert window.doc.undo() and window.doc.redo()
        window.doc.save()
        check = Document(path)
        data = list(rows(check))
        assert len(data) == 36 and all(r[5] == 16 for r in data)
        export_xlsx(check, str(folder / 'estimate.xlsx'))
        print('250 synthetic 48 × 36 inch sheets, 800% zoom, 36 lengths, save/reopen and export passed')
    finally:
        window.doc.modified = False
        window.close()


def room(folder):
    sample = Path(__file__).with_name('riverbend.pdf').read_bytes()
    dialogs = []

    def wait(predicate):
        deadline = time.monotonic() + 20
        while not predicate():
            app.processEvents()
            time.sleep(.02)
            assert time.monotonic() < deadline, [d.status.text() for d in dialogs]

    try:
        for i in range(8):
            path = folder / f'{i}.pdf'
            path.write_bytes(sample)
            d = open_review(Main(str(path)))
            dialogs.append(d)
            if i:
                d.mode.setCurrentIndex(1)
                d.invite.setText(dialogs[0].invite.text())
            else:
                d.address.setCurrentText('127.0.0.1')
            d.start.click()
            wait(lambda: dialogs[0].invite.text())
        wait(lambda: all(d.member_count == 8 for d in dialogs))
        for i, d in enumerate(dialogs):
            d.cv.doc.add_note(0, (120, 120 + 20*i), str(i))
        wait(lambda: all(len(d.review.local) == 8 for d in dialogs))
        assert all(d.review.records == dialogs[0].review.records for d in dialogs)
        print('Eight participants converged over loopback')
    finally:
        for d in reversed(dialogs):
            d.stop('Finished')
            d.main.doc.modified = False
            d.main.close()


if __name__ == '__main__':
    app = QApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        os.environ['OPENREVU_RECOVERY_DIR'] = tmp
        large(Path(tmp))
        room(Path(tmp))
