"""Local PDF catalog. Revisions reference distinct saved files, not snapshots."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .core import Document


@dataclass(frozen=True)
class Hit:
    id: int
    name: str
    revision: str
    path: str
    modified: int
    page: int | None
    sheet: str
    title: str

    @property
    def state(self):
        try:
            return 'Changed' if Path(self.path).stat().st_mtime_ns != self.modified else ''
        except OSError:
            return 'Missing'


_SCHEMA = '''
CREATE TABLE files (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    revision TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE,
    modified INTEGER NOT NULL,
    UNIQUE(name, revision)
);
CREATE TABLE pages (
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    page INTEGER NOT NULL,
    sheet TEXT NOT NULL,
    title TEXT NOT NULL,
    searchable TEXT NOT NULL,
    PRIMARY KEY(file_id, page)
);
PRAGMA application_id = 0x4F525631;
'''


class Project:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        try:
            self.db.execute('PRAGMA foreign_keys=ON')
            self.db.execute('PRAGMA trusted_schema=OFF')
            if not self.db.execute('SELECT 1 FROM sqlite_master').fetchone():
                self.db.executescript(_SCHEMA)
            if self.db.execute('PRAGMA application_id').fetchone()[0] != 0x4F525631:
                raise ValueError('Not an OpenRevu project')
        except Exception:
            self.close()
            raise

    def close(self):
        self.db.close()

    def add(self, path, revision='Original', previous=None, progress=None):
        """Append a revision to previous's history, or create a new file history."""
        name = self._file(previous)[0] if previous is not None else None
        return self._add(path, revision, name, progress)

    def _add(self, path, revision, name, progress):
        """An explicit set name preserves history even when restored PDFs are renamed."""
        path = Path(path).resolve(strict=True)
        revision = revision.strip()
        if not revision:
            raise ValueError('Supply a revision label')
        with self.db:
            if name is None:
                name = path.name
                # Different folders can contain different sets with the same file name.
                n = 1
                while self.db.execute('SELECT 1 FROM files WHERE name=?', (name,)).fetchone():
                    n += 1
                    name = f'{path.name} ({n})'
            cur = self.db.execute('INSERT INTO files(name,revision,path,modified) VALUES(?,?,?,0)',
                                  (name, revision, str(path)))
            self._index(cur.lastrowid, path, progress)
            return cur.lastrowid

    def _file(self, file_id):
        row = self.db.execute('SELECT name,path FROM files WHERE id=?', (file_id,)).fetchone()
        if not row:
            raise ValueError('File is no longer in the project')
        return row

    def reindex(self, file_id, progress=None):
        with self.db:
            self._index(file_id, Path(self._file(file_id)[1]), progress)

    def _index(self, file_id, path, progress):
        modified = path.stat().st_mtime_ns
        doc = Document(str(path))  # never cache decrypted text from password-protected PDFs
        with doc.doc:
            self.db.execute('DELETE FROM pages WHERE file_id=?', (file_id,))
            for i, page in enumerate(doc.doc):
                if progress:
                    progress(i, doc.page_count)
                info = doc.sheet_info(i)
                content = ' '.join((info['number'], info['title'], info['discipline'],
                                    doc.current_revision(i), page.get_text()))
                self.db.execute('INSERT INTO pages VALUES(?,?,?,?,?)',
                                (file_id, i, info['number'], info['title'], ' '.join(content.casefold().split())))
        self.db.execute('UPDATE files SET modified=? WHERE id=?', (modified, file_id))

    def previous(self, file_id):
        row = self.db.execute('SELECT path FROM files WHERE name=? AND id<? ORDER BY id DESC LIMIT 1',
                              (self._file(file_id)[0], file_id)).fetchone()
        return row[0] if row else None

    def remove(self, file_id):
        with self.db:
            self.db.execute('DELETE FROM files WHERE id=?', (file_id,))

    def search(self, query='', *, latest=False):
        """Return one hit per file, or one per matching page for a text search."""
        term = ' '.join(query.casefold().split())
        sql = 'SELECT id,name,revision,path,modified FROM files'
        if latest:
            sql += ' WHERE id IN (SELECT max(id) FROM files GROUP BY name)'
        hits = []
        for row in self.db.execute(sql + ' ORDER BY name COLLATE NOCASE,id DESC'):
            if term:
                pages = self.db.execute('SELECT page,sheet,title FROM pages WHERE file_id=? AND instr(searchable,?) ORDER BY page',
                                        (row[0], term)).fetchall()
                if pages:
                    hits.extend(Hit(*row, *page) for page in pages)
                    continue
                if term not in ' '.join((row[1], row[2], Path(row[3]).name)).casefold():
                    continue
            hits.append(Hit(*row, None, '', ''))
        return hits
