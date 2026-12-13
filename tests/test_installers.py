"""Simulate release.yml's archives, including the extra Actions ZIP layer."""
import io
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tarfile
import zipfile

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "packaging" / "make_installers.py"


def make(path, *, ok=True):
    out = path.parent / "output"
    result = subprocess.run([sys.executable, SCRIPT, "-o", out, path], capture_output=True, text=True)
    assert (result.returncode == 0) == ok, result.stderr
    return out


def test_actions_zips(tmp_path):
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    for system, binary in [("Windows", "OpenRevu.exe"), ("macOS", "OpenRevu")]:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as payload:
            payload.writestr("OpenRevu/" + binary, b"binary")
            payload.writestr("OpenRevu/_internal/library", b"runtime")
        with zipfile.ZipFile(downloads / f"OpenRevu-{system}.zip", "w") as wrapper:
            wrapper.writestr(f"OpenRevu-1.2.3-{system}.zip", buf.getvalue())
    out = make(downloads)
    with zipfile.ZipFile(out / "OpenRevu-1.2.3-macOS-app.zip") as app:
        base = "OpenRevu.app/Contents/"
        exe = plistlib.loads(app.read(base + "Info.plist"))["CFBundleExecutable"]
        assert (app.getinfo(base + "MacOS/" + exe).external_attr >> 16) & 0o111
        assert app.read(base + "Frameworks/library") == b"runtime"
    with zipfile.ZipFile(out / "OpenRevu-1.2.3-Windows-Install.zip") as win:
        cmd = win.read("Install.cmd")
        assert b"@VERSION@" not in cmd and b"1.2.3" in cmd
        assert b"CreateShortcut" in cmd and b"Bypass" not in cmd
        assert win.read("OpenRevu/OpenRevu.exe") == b"binary"
    make(downloads, ok=False)  # never overwrite


def linux_archive(tmp_path, target="lib/runtime"):
    path = tmp_path / "OpenRevu-1.2.3-Linux.tar.gz"
    with tarfile.open(path, "w:gz") as src:
        for name in ["OpenRevu/OpenRevu", "OpenRevu/_internal/lib/runtime"]:
            entry = tarfile.TarInfo(name)
            entry.size = 4
            src.addfile(entry, io.BytesIO(b"test"))
        link = tarfile.TarInfo("OpenRevu/_internal/runtime")
        link.type, link.linkname = tarfile.SYMTYPE, target
        src.addfile(link)
    return path


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="GNU user install")
def test_linux_install(tmp_path):
    out = make(linux_archive(tmp_path))
    subprocess.run(["tar", "xzf", next(out.glob("*.tar.gz")), "-C", out], check=True)
    data = tmp_path / "user data"
    env = dict(os.environ, XDG_DATA_HOME=str(data))
    script = out / "Install.sh"
    subprocess.run([script], check=True, env=env)
    dest = data / "OpenRevu/1.2.3"
    assert os.access(dest / "OpenRevu", os.X_OK)
    assert (dest / "_internal/runtime").read_bytes() == b"test"
    menu = data / "applications/OpenRevu-1.2.3.desktop"
    assert f'Exec="{dest}/OpenRevu"' in menu.read_text()
    (dest / "OpenRevu").write_bytes(b"existing")
    assert subprocess.run([script], env=env).returncode != 0
    assert (dest / "OpenRevu").read_bytes() == b"existing"


def test_invalid_members(tmp_path):
    assert not list(make(linux_archive(tmp_path, "../../../escape"), ok=False).iterdir())
    path = tmp_path / "OpenRevu-1.2.3-Windows.zip"
    with zipfile.ZipFile(path, "w") as payload:
        payload.writestr("OpenRevu/OpenRevu.exe", b"binary")
        payload.writestr("OpenRevu/_internal/../../escape", b"bad")
    assert not list(make(path, ok=False).iterdir())
