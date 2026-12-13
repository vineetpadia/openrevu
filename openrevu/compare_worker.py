"""Publish the overlay atomically only after successful comparison."""
import os
from tempfile import TemporaryDirectory
from .background import run_job


def _worker(sender, old, new, path, options):
    from .compare import compare_documents
    with sender:
        def report(done, total):
            sender.send(('progress', (done, total)))

        try:
            result = compare_documents(old, new, path, progress=report, **options)
        except PermissionError as e:
            sender.send(('password' if 'password' in str(e) else 'error', str(e)))
        except Exception as e:
            sender.send(('error', str(e)))
        else:
            sender.send(('result', result))


def run_compare(window, old, new, destination, **options):
    for source in (old, new):
        if os.path.exists(destination) and os.path.samefile(source, destination):
            raise ValueError('Choose a different file for the overlay, not an input PDF.')
    with TemporaryDirectory(dir=os.path.dirname(os.path.abspath(destination))) as folder:
        path = os.path.join(folder, 'overlay.pdf')
        result = run_job(window, 'Compare', _worker, old, new, path, options)
        if result is not None:
            os.replace(path, destination)
        return result
