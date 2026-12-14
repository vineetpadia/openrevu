"""Dry-run the same PDF transforms used for the confirmed project batch."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib

import pymupdf as fitz

from .core import Document
from .project_archive import new_folder, report
from .project_db import Hit


@dataclass(frozen=True)
class Job:
    latest: Hit
    previous: Hit | None
    checksums: tuple[str, ...]
    summary: str

    @property
    def output(self):
        return f'set-{self.latest.id:d}.pdf'


@dataclass(frozen=True)
class Batch:
    jobs: tuple[Job, ...]
    skipped: tuple[str, ...]

    @property
    def preview(self):
        if self.jobs[0].previous:
            title = 'Slip latest into previous by sheet number; retain previous markups and unmatched pages.'
        else:
            title = 'Link exact sheet references inside each latest PDF. Existing links are retained.'
        lines = [title, f'{len(self.jobs)} new PDFs; {len(self.skipped)} skipped. Saved revisions only.']
        for j in self.jobs:
            prefix = f'{j.previous.revision} → ' if j.previous else ''
            lines.append(f'{j.output}: {j.latest.name} · {prefix}{j.latest.revision}\n  {j.summary}')
        lines.extend(self.skipped)
        return '\n'.join(lines)

    def run(self, destination, progress=None):
        with new_folder(destination) as folder:
            for job in self.jobs:
                _transform(job.latest, job.previous, progress, job, folder)
            with (folder / 'batch.txt').open('x', encoding='utf-8') as out:
                out.write(self.preview + '\n')
            report(progress, 'Batch complete')
            return folder


@contextmanager
def _open(hit, progress):
    report(progress, f'Checking {hit.name} · {hit.revision}')
    if hit.state:
        raise ValueError(f'{hit.name} · {hit.revision}: {hit.state}. Check and reindex first.')
    doc = Document(hit.path)
    try:
        if doc.signed or doc.doc.xref_get_key(-1, 'Encrypt')[0] != 'null':
            raise ValueError(f'{hit.name}: signed or encrypted PDFs cannot be processed in batches')
        yield doc, hashlib.sha256(doc.doc.stream).hexdigest()
    finally:
        doc.doc.close()


def _numbers(doc, label, progress):
    sheets = {}
    for i in range(doc.page_count):
        report(progress, f'{label}: reading sheet {i + 1}/{doc.page_count}')
        number = doc.sheet_info(i)['number']
        if number:
            if number in sheets:
                raise ValueError(f'{label}: ambiguous sheet {number} on pages {sheets[number] + 1} and {i + 1}')
            sheets[number] = i
    return sheets


def _link(doc, sheets, label, progress):
    count = skipped = 0
    destinations = {}
    for i, page in enumerate(doc.doc):
        report(progress, f'{label}: linking page {i + 1}/{doc.page_count}')
        existing = [link['from'] * page.derotation_matrix for link in page.get_links()]
        for x0, y0, x1, y1, word, *_ in page.get_text('words'):
            target = sheets.get(word.strip('.,;:()[]'))
            if target is None or target == i:
                continue
            rect = fitz.Rect(x0, y0, x1, y1)
            if any(rect.intersects(other) for other in existing):
                skipped += 1
                continue
            page.insert_link({'kind': fitz.LINK_GOTO, 'from': rect, 'page': target})
            existing.append(rect)
            destinations[target] = destinations.get(target, 0) + 1
            count += 1
    lines = [f'{count} new internal links, {skipped} overlaps skipped; {len(sheets)} numbered sheets of {doc.page_count}']
    for number, page in sheets.items():
        if page in destinations:
            lines.append(f'{number} → page {page + 1}: {destinations[page]}')
    return '\n  '.join(lines)


def _slip(doc, sheets, latest, progress):
    with _open(latest, progress) as (incoming, digest):
        new = _numbers(incoming, latest.name, progress)
        if not sheets.keys() & new.keys():
            raise ValueError(f'{latest.name}: no matching sheet numbers between revisions')
    report(progress, f'{latest.name}: replacing sheets…')
    result = doc.slip_sheet(latest.path)
    # slip_sheet reopens its source by path. Reject changes during the operation too.
    with _open(latest, progress) as (_, after):
        if digest != after:
            raise ValueError(f'{latest.name}: changed during slip sheet')
    summary = [f'Replace: {", ".join(n for n, _ in result.replaced)}; {result.markups_moved} markups moved']
    for label, values in [('Append', result.added), ('Retain', result.not_in_new)]:
        if values:
            summary.append(f'{label}: {", ".join(values)}')
    for label, changes in [('size', result.size_changed), ('rotation', result.rotation_changed)]:
        if changes:
            summary.append(f'Warning: check markup placement ({label} changed): {", ".join(c[0] for c in changes)}')
    return digest, '\n  '.join(summary)


def _transform(latest, previous, progress, expected=None, folder=None):
    with _open(previous or latest, progress) as (doc, digest):
        numbers = _numbers(doc, latest.name, progress)
        checksums = (digest,)
        if previous:
            new_digest, summary = _slip(doc, numbers, latest, progress)
            checksums += (new_digest,)
        else:
            summary = _link(doc, numbers, latest.name, progress)
        job = Job(latest, previous, checksums, summary)
        if expected is not None:
            if job != expected:
                raise ValueError(f'{latest.name}: inputs changed after preview')
            report(progress, f'Writing {job.output}')
            doc.save(str(folder / job.output))
        return job


def preflight_batch(project, action, progress=None):
    if action not in ('slip', 'links'):
        raise ValueError('Expected slip or links')
    jobs, skipped, histories = [], [], {}
    for hit in sorted(project.search(), key=lambda h: h.id):
        histories.setdefault(hit.name, []).append(hit)
    for name, history in histories.items():
        if action == 'slip' and len(history) < 2:
            skipped.append(f'Skip {name}: no previous revision')
            continue
        previous = history[-2] if action == 'slip' else None
        jobs.append(_transform(history[-1], previous, progress))
    if not jobs:
        raise ValueError('No eligible sets. Slip sheets need two revisions.' if action == 'slip' else 'Empty project')
    return Batch(tuple(jobs), tuple(skipped))
