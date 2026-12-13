"""Cancellable, isolated PDF jobs. Never share live MuPDF or Qt objects across workers."""
import multiprocessing


def run_job(window, title, worker, *args):
    from PyQt5 import QtCore, QtWidgets as W
    ctx = multiprocessing.get_context('spawn')
    receiver, sender = ctx.Pipe(duplex=False)
    job = ctx.Process(target=worker, args=(sender, *args), daemon=True)
    dialog = W.QProgressDialog(f'{title}…', 'Cancel', 0, 0, window)
    dialog.setWindowTitle(title)
    dialog.setWindowModality(QtCore.Qt.WindowModal)
    dialog.setAutoClose(False)
    dialog.setAutoReset(False)
    loop = QtCore.QEventLoop()
    timer = QtCore.QTimer(singleShot=True)
    outcome = None

    def poll():
        nonlocal outcome
        try:
            while receiver.poll() and not dialog.wasCanceled():
                kind, data = receiver.recv()
                if kind != 'progress':
                    outcome = kind, data
                    loop.quit()
                    return
                index, total = data
                dialog.setMaximum(total + 1)
                dialog.setLabelText(f'{title} — {index + 1} of {total}' if index < total else 'Finishing…')
                dialog.setValue(index)
            if dialog.wasCanceled():
                loop.quit()
            else:
                timer.start(40)
        except (OSError, EOFError):
            outcome = 'error', f'{title} worker exited unexpectedly.'
            loop.quit()

    timer.timeout.connect(poll)
    dialog.canceled.connect(loop.quit)
    dialog.rejected.connect(loop.quit)
    try:
        job.start()
        sender.close()
        timer.start(40)
        dialog.show()
        loop.exec_()
    finally:
        timer.stop()
        dialog.hide()
        dialog.deleteLater()
        if job.pid is not None:
            if outcome is not None:
                job.join(timeout=0.05)
            if job.is_alive():
                job.terminate()
            job.join()
        job.close()
        sender.close()
        receiver.close()
    if outcome is None or dialog.wasCanceled():
        return None
    kind, data = outcome
    if kind == 'password':
        raise PermissionError(data)
    if kind == 'error':
        raise RuntimeError(data)
    return data


def recognize(sender, snapshot, password):
    import pymupdf as fitz
    with sender:
        try:
            result = {}
            with fitz.open('pdf', snapshot) as pdf:
                if pdf.needs_pass and not pdf.authenticate(password or ''):
                    raise PermissionError('Cannot unlock OCR snapshot.')
                for index, page in enumerate(pdf):
                    sender.send(('progress', (index, len(pdf))))
                    if not page.get_text().strip():
                        layer = page.get_textpage_ocr(language='eng', dpi=300, full=True)
                        words = page.get_text('words', textpage=layer)
                        if words:
                            result[index] = words
            sender.send(('result', result))
        except Exception as exc:
            sender.send(('error', str(exc)))


def apply_text(doc, layers):
    from ._util import undo_step
    if layers:
        with undo_step(doc):
            for index, words in layers.items():
                page = doc.doc[index]
                for x0, y0, _, y1, word, *_ in words:
                    page.insert_text((x0, y1), word, fontsize=max(1, y1 - y0), render_mode=3)
    return len(layers)
