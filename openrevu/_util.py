import functools
from contextlib import contextmanager


@contextmanager
def undo_step(doc, *, merge=False):
    """Commit history only on success. Nested edits share the outer rollback point."""
    if doc._depth:
        yield
        return
    snapshot = doc._history_snapshot()
    doc._prior_scales = None
    doc._depth += 1
    try:
        yield
    except Exception:
        # No eviction or redo disposal until commit: even a failed operation
        # at the cap must leave the old history (including spill files) intact.
        try:
            doc._reopen(snapshot)
        finally:
            doc._discard(snapshot)
        raise
    else:
        if merge:
            # The preceding scale change already owns the undo checkpoint.
            doc._discard(snapshot)
            doc.revision += 1
        else:
            doc._record(snapshot)
    finally:
        doc._depth -= 1


def mutates(fn):
    """Checkpoint for undo before a top-level mutating Document method."""
    @functools.wraps(fn)
    def wrapper(self, *a, **kw):
        with undo_step(self):
            return fn(self, *a, **kw)
    return wrapper
