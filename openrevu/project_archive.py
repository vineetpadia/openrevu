"""Portable, versioned project snapshots. No SQL, original paths or extraction of ZIP names."""
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re
import shutil
from zipfile import ZIP_STORED, ZipFile

from .project_db import Project

_FORMAT = 'OpenRevu snapshot/1'
_MANIFEST = 'manifest.json'
_MAX_MANIFEST = 8 << 20
_MAX_FILES = 10000
_MAX_PDF = 1 << 30
_MAX_TOTAL = 16 << 30


@contextmanager
def new_folder(path):
    """Reserve a fresh destination exclusively; roll back incomplete jobs."""
    folder = Path(path).absolute()
    folder.mkdir(mode=0o700)
    try:
        yield folder
    except BaseException:
        shutil.rmtree(folder)
        raise


def report(progress, message):
    if progress:
        progress(message)  # raise InterruptedError to cancel


def _filename(index):
    return f'drawing-{index:05}.pdf'


@dataclass(frozen=True)
class Entry:
    name: str
    revision: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Snapshot:
    entries: tuple[Entry, ...]
    sources: tuple[str, ...] = ()
    archive: Path | None = None

    @property
    def preview(self):
        if self.archive:
            action = 'Restore and reindex into project.orproj. Only restore trusted PDFs; checksums do not verify authorship.'
        else:
            action = 'Create project.zip (all revisions, saved files only). Includes entire PDFs, not just visible pages.'
        lines = [action, f'{len(self.entries)} PDF(s), {sum(e.size for e in self.entries):,} bytes']
        for i, e in enumerate(self.entries, 1):
            lines.append(f'{_filename(i)}: {e.name} · {e.revision}')
            if self.sources:
                lines.append(f'  {self.sources[i - 1]}')
        return '\n'.join(lines)

    def run(self, destination, progress=None):
        with new_folder(destination) as folder:
            if self.archive:
                return self._restore(folder, progress)
            path = folder / 'project.zip'
            with ZipFile(path, 'x') as z:
                for i, (source, entry) in enumerate(zip(self.sources, self.entries), 1):
                    with open(source, 'rb') as src, z.open(_filename(i), 'w') as out:
                        _transfer(src, entry.size, progress, _filename(i), out, entry.sha256)
                z.writestr(_MANIFEST, _manifest(self.entries))
            report(progress, 'Archive complete')
            return path

    def _restore(self, folder, progress):
        path = folder / 'project.orproj'
        with ZipFile(self.archive) as z, closing(Project(path)) as project:
            if _read_manifest(z) != self.entries:
                raise ValueError('Archive changed since preview')
            for i, entry in enumerate(self.entries, 1):
                name = _filename(i)
                pdf = folder / name
                with z.open(name) as src, pdf.open('xb') as out:
                    _transfer(src, entry.size, progress, name, out, entry.sha256)
                project._add(pdf, entry.revision, entry.name,
                             lambda p, n: report(progress, f'Indexing {name}: page {p + 1}/{n}'))
        report(progress, 'Restore complete')
        return path


def _transfer(src, size, progress, label, out=None, expected=None):
    digest = hashlib.sha256()
    done = 0
    while True:
        report(progress, f'{label}: {done:,} / {size:,} bytes')
        block = src.read(1 << 20)
        if not block:
            break
        if not done and b'%PDF-' not in block[:1024]:
            raise ValueError(f'{label}: expected PDF content')
        done += len(block)
        if done > size:
            raise ValueError(f'{label}: size changed')
        digest.update(block)
        if out:
            out.write(block)
    if done != size or (expected and expected != digest.hexdigest()):
        raise ValueError(f'{label}: size or checksum mismatch')
    return digest.hexdigest()


def _validate(entries):
    if not 1 <= len(entries) <= _MAX_FILES:
        raise ValueError(f'Expected 1–{_MAX_FILES} PDFs')
    seen = set()
    for e in entries:
        if (not all(isinstance(s, str) and s.strip() and s.isprintable() for s in (e.name, e.revision))
                or e.revision != e.revision.strip() or (e.name, e.revision) in seen
                or type(e.size) is not int or not 0 < e.size <= _MAX_PDF
                or not isinstance(e.sha256, str) or not re.fullmatch('[0-9a-f]{64}', e.sha256)):
            raise ValueError('Invalid or duplicate project revision (maximum 1 GiB per PDF)')
        seen.add((e.name, e.revision))
    if sum(e.size for e in entries) > _MAX_TOTAL:
        raise ValueError('Snapshot exceeds 16 GiB')


def _manifest(entries):
    _validate(entries)
    data = json.dumps({'format': _FORMAT, 'files': [asdict(e) for e in entries]}).encode()
    if len(data) > _MAX_MANIFEST:
        raise ValueError('Snapshot manifest too large')
    return data


def _read_manifest(z):
    infos = z.infolist()
    if not 2 <= len(infos) <= _MAX_FILES + 1:
        raise ValueError('Invalid snapshot member count')
    expected = {_MANIFEST, *(_filename(i) for i in range(1, len(infos)))}
    if ({i.orig_filename for i in infos} != expected
            or any(i.compress_type != ZIP_STORED or i.compress_size != i.file_size or i.flag_bits & 1
                   or ((i.external_attr >> 16) & 0o170000) not in (0, 0o100000) for i in infos)
            or z.getinfo(_MANIFEST).file_size > _MAX_MANIFEST):
        raise ValueError('Unexpected or unsafe snapshot members')
    data = json.loads(z.read(_MANIFEST))
    if (not isinstance(data, dict) or data.get('format') != _FORMAT or not isinstance(data.get('files'), list)
            or len(data['files']) != len(infos) - 1):
        raise ValueError('Unsupported or incomplete snapshot')
    try:
        entries = tuple(Entry(**item) for item in data['files'])
    except TypeError as exc:
        raise ValueError('Invalid snapshot manifest') from exc
    _validate(entries)
    for i, e in enumerate(entries, 1):
        if z.getinfo(_filename(i)).file_size != e.size:
            raise ValueError('Incorrect snapshot member size')
    return entries


def preflight_restore(archive, progress=None):
    archive = Path(archive).resolve(strict=True)
    with ZipFile(archive) as z:
        entries = _read_manifest(z)
        for i, e in enumerate(entries, 1):
            with z.open(_filename(i)) as src:
                _transfer(src, e.size, progress, _filename(i), expected=e.sha256)
    return Snapshot(entries, archive=archive)


def preflight_archive(project, progress=None):
    hits = sorted(project.search(), key=lambda h: h.id)
    if len(hits) > _MAX_FILES:
        raise ValueError(f'Expected at most {_MAX_FILES} PDFs')
    total = 0
    entries = []
    for hit in hits:
        if hit.state:
            raise ValueError(f'{hit.name} · {hit.revision}: {hit.state}. Check and reindex before sharing.')
        path = Path(hit.path)
        size = path.stat().st_size
        if not path.is_file() or not 0 < size <= _MAX_PDF:
            raise ValueError(f'{path}: expected a PDF of at most 1 GiB')
        total += size
        if total > _MAX_TOTAL:
            raise ValueError('Snapshot exceeds 16 GiB')
        with path.open('rb') as src:
            digest = _transfer(src, size, progress, path.name)
        entries.append(Entry(hit.name, hit.revision, size, digest))
    _manifest(entries)
    return Snapshot(tuple(entries), tuple(h.path for h in hits))
