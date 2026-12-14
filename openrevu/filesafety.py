"""Save safeguards inspired by mdouglass95's OpenRevu fork (core.py and gui/files.py)."""
import hashlib
import os
import re
from contextlib import contextmanager
from tempfile import mkstemp


class PasswordRequired(PermissionError):
    """A PDF password is needed, as distinct from OS access denied."""


class FileChangedError(OSError):
    """A destructive save needs confirmation for this specific version of the target."""

    def __init__(self, path, version, message, signed=False):
        self.target = (path, version)
        self.signed = signed
        if signed:
            message += " This PDF appears digitally signed. Replacing it will invalidate its signatures."
        super().__init__(f"{path}\n{message.strip()} Save As a new file to keep the original intact.")


def same_file(a, b):
    if not a or not b:
        return False
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def fingerprint(data):
    # Stat alone misses same-size rewrites on coarse timestamp filesystems. Check the
    # actual bytes, including for unrelated Save As destinations and encrypted files.
    # ByteRange is a warning heuristic, NOT cryptographic signature verification.
    # A full rewrite leaves stale ranges behind. Only flag ranges still enclosing
    # a signature string (including when later incremental edits follow it).
    ranges = re.finditer(rb'/ByteRange\s*\[\s*0\s+(\d{1,20})\s+(\d{1,20})\s+(\d{1,20})\s*\]', data)
    for match in ranges:
        start, end, size = map(int, match.groups())
        if 0 < start < end <= len(data) - size and data[start:start + 1] + data[end - 1:end] in (b'<>', b'()'):
            return hashlib.sha256(data).digest(), True
    return hashlib.sha256(data).digest(), False


def disk_version(path):
    try:
        with open(path, 'rb') as f:
            return fingerprint(f.read())
    except FileNotFoundError:
        return None, False


@contextmanager
def staged_save(path, origin, baseline, force, credential_notice=''):
    """Check before writing and again before committing. Never open the destination for writing."""
    target = os.path.realpath(path)
    version, signed = disk_version(target)
    approved = force is True or isinstance(force, FileChangedError) and force.target == (target, version)
    if not approved:
        message = ''
        if same_file(path, origin):
            if version is None:
                message = 'The file was deleted since opening.'
            elif baseline is None:
                message = 'The original may have changed since this recovered copy was made.'
            elif version != baseline:
                message = 'The file changed on disk. Replacing it will lose those changes.'
            if credential_notice:
                message += ' ' + credential_notice
        if message or signed:
            raise FileChangedError(target, version, message, signed)
    fd, tmp = mkstemp(dir=os.path.dirname(target), prefix='.openrevu-', suffix='.pdf')
    try:
        os.close(fd)
        yield tmp
        latest, signed = disk_version(target)
        if latest != version:
            raise FileChangedError(target, latest, 'The file changed during saving.', signed)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
