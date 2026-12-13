# PyInstaller spec: one folder with the application. Build with:  pyinstaller packaging/openrevu.spec
import os
import sys

from PyInstaller.utils.hooks import copy_metadata
from PyInstaller.utils.hooks.qt import pyqt5_library_info

root = os.path.abspath(os.path.join(SPECPATH, ".."))

# PyInstaller's Qt hook does not always find the Qt plugins (the display plugin is essential: without it the
# program cannot open a window). Collect them explicitly, so the result is the same on every machine.
plugin_binaries = pyqt5_library_info.collect_plugins("platforms")
native = {"darwin": "qcocoa", "win32": "qwindows"}.get(sys.platform, "qxcb")
for plugin in (native, "qoffscreen"):
    if not any(plugin in os.path.basename(src) for src, _ in plugin_binaries):
        raise SystemExit("Required Qt platform plugin missing: " + plugin)
for sub in ("imageformats", "iconengines", "styles", "platformthemes", "xcbglintegrations", "printsupport"):
    plugin_binaries.extend(pyqt5_library_info.collect_plugins(sub))

a = Analysis(
    [os.path.join(SPECPATH, "run_openrevu.py")],
    pathex=[root],
    binaries=plugin_binaries,
    datas=copy_metadata("cryptography") + [
        (os.path.join(root, "openrevu", "icons_svg"), os.path.join("openrevu", "icons_svg")),
        (os.path.join(root, "LICENSE"), "."),
        (os.path.join(root, "THIRD_PARTY_NOTICES.md"), "."),
    ],
    hiddenimports=["PyQt5.QtSvg", "PyQt5.QtPrintSupport", "scipy.ndimage",
                   "cryptography.hazmat.bindings._rust", "openrevu.peer_transport"],
    excludes=["tkinter", "matplotlib", "IPython", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="OpenRevu", console=False)
coll = COLLECT(exe, a.binaries, a.datas, name="OpenRevu")
app = BUNDLE(coll, name="OpenRevu.app", bundle_identifier="org.openrevu.OpenRevu") if sys.platform == "darwin" else None
