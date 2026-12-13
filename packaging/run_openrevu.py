"""Entry point for the packaged application (PyInstaller)."""
import multiprocessing
import sys


def check_runtime():
    from pathlib import Path

    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
    from PyQt5 import QtPrintSupport, QtSvg  # noqa: F401
    from scipy import ndimage  # noqa: F401

    from openrevu.icons import SVG_DIR

    X25519PrivateKey.generate()
    ChaCha20Poly1305(ChaCha20Poly1305.generate_key()).encrypt(bytes(12), b"test", None)
    if not QtSvg.QSvgRenderer(str(Path(SVG_DIR) / "stamp.svg")).isValid():
        raise RuntimeError("Missing or unreadable packaged SVG icons")


if __name__ == "__main__":
    multiprocessing.freeze_support()
    from openrevu.gui import main

    if sys.argv[1:2] == ["--selftest"]:
        check_runtime()
    raise SystemExit(main())
