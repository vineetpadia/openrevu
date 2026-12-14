"""Compact local project browser for the main window."""
from pathlib import Path
import sqlite3

from PyQt5 import QtCore, QtWidgets as W

from .project_archive import preflight_archive, preflight_restore
from .project_batch import preflight_batch
from .project_db import Project

_ERRORS = (OSError, RuntimeError, ValueError, sqlite3.Error)


def open_project(window):
    """Menu entry point: open an existing catalog or create one at a new path."""
    path, _ = W.QFileDialog.getSaveFileName(window, 'Open or create project', '',
                                            'OpenRevu project (*.orproj)',
                                            options=W.QFileDialog.DontConfirmOverwrite)
    if not path:
        return
    if not path.lower().endswith('.orproj'):
        path += '.orproj'
    project = None
    try:
        project = Project(path)
        dialog = ProjectDialog(window, project, Path(path).name)
        dialog.exec_()
        dialog.timer.stop()
        dialog.deleteLater()
    except _ERRORS as e:
        W.QMessageBox.warning(window, 'Project', str(e))
    finally:
        if project:
            project.close()


class ProjectDialog(W.QDialog):
    def __init__(self, window, project, title):
        super().__init__(window)
        self.main, self.project = window, project
        self.resize(820, 420)
        self.setWindowTitle(f'Project · {title}')
        layout = W.QVBoxLayout(self)
        top = W.QHBoxLayout()
        self.query = W.QLineEdit(placeholderText='Search files, revisions, sheets and page text…')
        self.latest = W.QCheckBox('Latest only')
        top.addWidget(self.query)
        top.addWidget(self.latest)
        tools = W.QPushButton('Project tools', autoDefault=False)
        menu = W.QMenu(tools)
        for action, label in [('archive', 'Archive all revisions…'), ('restore', 'Restore snapshot…'),
                              ('slip', 'Batch slip sheets…'), ('links', 'Batch internal hyperlinks…')]:
            if action == 'slip':
                menu.addSeparator()
            menu.addAction(label, lambda checked=False, key=action: self.run_tool(key))
        tools.setMenu(menu)
        top.addWidget(tools)
        layout.addLayout(top)
        self.table = t = W.QTableWidget(0, 7, editTriggers=W.QAbstractItemView.NoEditTriggers)
        t.setHorizontalHeaderLabels(['Set', 'Revision', 'Page', 'Sheet', 'Title', 'State', 'PDF'])
        t.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        t.setSelectionMode(W.QAbstractItemView.SingleSelection)
        t.verticalHeader().hide()
        t.horizontalHeader().setStretchLastSection(True)
        for i, width in enumerate((145, 85, 50, 80, 145, 75)):
            t.setColumnWidth(i, width)
        layout.addWidget(t)
        layout.addWidget(W.QLabel('Links to saved PDFs; stores searchable text locally. Keep each revision in a separate file.'))
        buttons = W.QHBoxLayout()
        layout.addLayout(buttons)
        for label, slot in [('Add PDFs…', self.add), ('New revision…', self.revise), ('Compare previous', self.compare),
                            ('Reindex', self.reindex), ('Remove', self.remove), ('Open', self.open_hit), ('Close', self.reject)]:
            button = W.QPushButton(label, autoDefault=False)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        self.timer = QtCore.QTimer(self, singleShot=True, interval=200)
        self.timer.timeout.connect(self.refresh)
        self.query.textChanged.connect(lambda: self.timer.start())
        self.query.returnPressed.connect(self.refresh)
        self.latest.toggled.connect(self.refresh)
        t.cellDoubleClicked.connect(self.open_hit)
        self.refresh()

    def _with_progress(self, title, work):
        dialog = W.QProgressDialog(title, 'Cancel', 0, 0, self)
        dialog.setWindowTitle(title)
        dialog.setWindowModality(QtCore.Qt.WindowModal)
        dialog.setMinimumWidth(390)
        dialog.findChild(W.QLabel).setTextFormat(QtCore.Qt.PlainText)
        dialog.show()

        def update(message):
            dialog.setLabelText(message)
            W.QApplication.processEvents()
            if dialog.wasCanceled():
                raise InterruptedError('Cancelled')

        try:
            update(title)
            return work(update)
        finally:
            dialog.close()
            dialog.deleteLater()

    def _confirm(self, plan):
        dialog = W.QDialog(self, windowTitle='Project preflight · dry run')
        layout = W.QVBoxLayout(dialog)
        layout.addWidget(W.QLabel('Project-wide, regardless of search or selection. No files written yet.'))
        details = W.QPlainTextEdit(readOnly=True)
        details.setPlainText(plan.preview)
        layout.addWidget(details)
        layout.addWidget(W.QLabel('Continue to write into a new folder only. The current project is not updated.'))
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Cancel)
        buttons.addButton('Continue…', W.QDialogButtonBox.AcceptRole)
        buttons.button(W.QDialogButtonBox.Cancel).setDefault(True)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(640, 380)
        return dialog.exec_() == W.QDialog.Accepted

    def run_tool(self, action):
        if action == 'restore':
            path, _ = W.QFileDialog.getOpenFileName(self, 'Restore trusted snapshot', '', 'Project snapshot (*.zip)')
            if not path:
                return

        def prepare(progress):
            if action == 'restore':
                return preflight_restore(path, progress)
            if action == 'archive':
                return preflight_archive(self.project, progress)
            return preflight_batch(self.project, action, progress)

        try:
            plan = self._with_progress('Project preflight', prepare)
            if not self._confirm(plan):
                return
            folder, _ = W.QFileDialog.getSaveFileName(
                self, 'Name a NEW output folder', f'Project-{action}',
                options=W.QFileDialog.DontConfirmOverwrite)
            if not folder:
                return
            result = self._with_progress('Writing project output', lambda cb: plan.run(folder, cb))
        except InterruptedError:
            return
        except FileExistsError:
            return W.QMessageBox.warning(self, 'Project', 'Choose a new folder name that does not already exist.')
        except Exception as exc:  # PDF and ZIP readers can raise format-specific errors
            return W.QMessageBox.warning(self, 'Project', str(exc))
        message = f'Created: {result}'
        if action == 'restore':
            message += '\nUse Open or create project to open the restored catalog.'
        W.QMessageBox.information(self, 'Project', message)

    def refresh(self):
        self.timer.stop()
        try:
            self.hits = self.project.search(self.query.text(), latest=self.latest.isChecked())
        except sqlite3.Error as e:
            self.hits = []
            W.QMessageBox.warning(self, 'Project', str(e))
        self.table.setRowCount(len(self.hits))
        for row, h in enumerate(self.hits):
            values = (h.name, h.revision, '' if h.page is None else str(h.page + 1), h.sheet, h.title, h.state, Path(h.path).name)
            for col, value in enumerate(values):
                item = W.QTableWidgetItem(value)
                item.setToolTip(h.path)
                self.table.setItem(row, col, item)
        if self.hits:
            self.table.selectRow(0)

    def selected(self):
        row = self.table.currentRow()
        return self.hits[row] if row >= 0 else None

    def index(self, paths, **options):
        progress = W.QProgressDialog('Indexing…', 'Cancel', 0, 0, self)
        progress.setWindowModality(QtCore.Qt.WindowModal)
        progress.setAutoReset(False)
        progress.show()
        self.timer.stop()
        errors = []

        def report(page, total):
            progress.setMaximum(total)
            progress.setValue(page)
            if progress.wasCanceled():
                raise InterruptedError()

        try:
            for path in paths:
                progress.setLabelText(f'Indexing {Path(path).name}…')
                try:
                    if 'file_id' in options:
                        self.project.reindex(progress=report, **options)
                    else:
                        self.project.add(path, progress=report, **options)
                except InterruptedError:
                    break
                except sqlite3.IntegrityError:
                    errors.append(f'{path}: duplicate file or revision label')
                except _ERRORS as e:
                    errors.append(f'{path}: {e}')
        finally:
            progress.close()
            progress.deleteLater()
            self.refresh()
        if errors:
            W.QMessageBox.warning(self, 'Project', '\n'.join(errors))

    def add(self):
        paths, _ = W.QFileDialog.getOpenFileNames(self, 'Add PDFs', '', 'PDF (*.pdf)')
        if paths:
            self.index(paths)

    def revise(self):
        h = self.selected()
        if h:
            path, _ = W.QFileDialog.getOpenFileName(self, f'New revision of {h.name}', '', 'PDF (*.pdf)')
            if path:
                label, ok = W.QInputDialog.getText(self, 'Revision', 'Revision label:')
                if ok:
                    self.index([path], previous=h.id, revision=label)

    def compare(self):
        h = self.selected()
        if h:
            try:
                old = self.project.previous(h.id)
            except _ERRORS as e:
                return W.QMessageBox.warning(self, 'Project', str(e))
            if not old:
                return W.QMessageBox.information(self, 'Project', 'Select a revision with a predecessor.')
            self.accept()
            self.main.compare_saved(old, h.path)

    def reindex(self):
        h = self.selected()
        if h:
            self.index([h.path], file_id=h.id)

    def remove(self):
        h = self.selected()
        if h and W.QMessageBox.question(self, 'Remove link', f'Remove {h.name} · {h.revision} from this project only?') == W.QMessageBox.Yes:
            try:
                self.project.remove(h.id)
            except _ERRORS as e:
                W.QMessageBox.warning(self, 'Project', str(e))
            self.refresh()

    def open_hit(self):
        h = self.selected()
        if h:
            self.main.open(h.path)
            if self.main.doc and self.main.doc.path == h.path:
                if h.page is not None and h.page < self.main.doc.page_count:
                    cv = self.main.cv
                    QtCore.QTimer.singleShot(0, lambda: cv.goto_page(h.page))
                self.accept()
