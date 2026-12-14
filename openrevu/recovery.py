"""Autosave and crash recovery.

While a document has unsaved changes, OpenRevu keeps a snapshot of it in the recovery folder.
A snapshot is removed when the document is saved or closed. After a crash the snapshots stay,
and the next start offers to restore them. A snapshot of a password-protected document is encrypted."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import uuid


def recovery_dir() -> str:
    """The folder for snapshots. OPENREVU_RECOVERY_DIR overrides it (used by the tests)."""
    d = os.environ.get("OPENREVU_RECOVERY_DIR")
    if not d:
        if sys.platform.startswith("win"):
            base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
            d = os.path.join(base, "OpenRevu", "recovery")
        elif sys.platform == "darwin":
            d = os.path.expanduser("~/Library/Application Support/OpenRevu/recovery")
        else:
            d = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "openrevu", "recovery")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def new_id() -> str:
    return uuid.uuid4().hex


def _paths(doc_id: str):
    d = recovery_dir()
    return os.path.join(d, doc_id + ".pdf"), os.path.join(d, doc_id + ".json")


def pid_alive(pid: int) -> bool:
    """True if a process with this id is running."""
    if pid <= 0:
        return False
    if sys.platform.startswith("win"):
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if h:
            ctypes.windll.kernel32.CloseHandle(h)
            return True
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True   # the process exists but belongs to someone else
    return True


def write(doc_id: str, data: bytes, original_path: str | None, title: str, encrypted: bool) -> None:
    """Write a snapshot. The files are replaced in one step, so a crash while writing never leaves half a file."""
    pdf, meta = _paths(doc_id)
    for path, payload, mode in ((pdf, data, "wb"), (meta, json.dumps({
            "id": doc_id, "pid": os.getpid(), "path": original_path, "title": title,
            "time": time.time(), "encrypted": encrypted}), "w")):
        with tempfile.NamedTemporaryFile(dir=os.path.dirname(path), suffix='.tmp', delete=False,
                                         mode=mode, encoding='utf-8' if mode == 'w' else None) as f:
            tmp = f.name
            try:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
                f.close()
                os.replace(tmp, path)
            finally:
                if not f.closed:
                    f.close()
                try:
                    os.unlink(tmp)
                except FileNotFoundError:
                    pass


def remove(doc_id: str) -> None:
    for p in _paths(doc_id):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass


def _valid(m) -> bool:
    return (isinstance(m, dict) and isinstance(m.get("id"), str) and m["id"].isalnum()
            and isinstance(m.get("pid"), int) and not isinstance(m["pid"], bool)
            and 0 < m['pid'] <= 2147483647
            and isinstance(m.get('time'), (int, float)) and 0 <= m['time'] <= 32503680000
            and isinstance(m.get('title'), str) and isinstance(m.get('path'), (str, type(None))))


def entries(own_ids=()) -> list[dict]:
    """Snapshots that this session may offer, newest first. Each has the keys of the metadata file plus "file"
    (the snapshot PDF). Not offered: snapshots of documents that are open in this session (own_ids), and snapshots
    of another OpenRevu that is still running. Damaged entries and old leftovers are removed."""
    out = []
    d = recovery_dir()
    names = os.listdir(d)
    for name in names:
        if not name.endswith(".json"):
            continue
        meta_path = os.path.join(d, name)
        try:
            with open(meta_path, encoding="utf-8") as f:
                m = json.load(f)
            if not _valid(m) or m['id'] != name[:-5]:
                raise ValueError("not a snapshot description")
            pdf = os.path.join(d, m["id"] + ".pdf")
            if not os.path.exists(pdf):
                raise ValueError("missing snapshot")
        except OSError:
            continue  # A transient read error is not evidence the snapshot is corrupt.
        except (ValueError, RecursionError):
            for p in (meta_path, os.path.join(d, name[:-5] + ".pdf")):
                try:
                    os.remove(p)
                except OSError:
                    pass
            continue
        if m["id"] in own_ids:
            continue                         # a document that is open in this session
        if m["pid"] != os.getpid() and pid_alive(m["pid"]):
            continue                         # another running OpenRevu owns this one
        m["file"] = pdf
        out.append(m)
    now = time.time()
    for name in names:                       # leftovers: an interrupted write, or a snapshot without its description
        path = os.path.join(d, name)
        try:
            stale = now - os.path.getmtime(path) > 600       # a live session may be writing right now: wait ten minutes
            if name.endswith(".tmp") and stale:
                os.remove(path)
            elif name.endswith(".pdf") and not os.path.exists(os.path.join(d, name[:-4] + ".json")) and stale:
                os.remove(path)
        except OSError:
            pass
    return sorted(out, key=lambda m: -m.get("time", 0))
