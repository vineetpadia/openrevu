"""Wrap trusted OpenRevu release archives or downloaded Actions artifact ZIPs.

Example: python packaging/make_installers.py -o installers downloads/
No platform tools required. Does not sign, execute or extract application code.
"""
import argparse
import io
import plistlib
import re
import shutil
import stat
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath


RELEASE = re.compile(r"OpenRevu-([0-9][a-zA-Z0-9]*(?:[.+-][a-zA-Z0-9]+)*)-(Linux\.tar\.gz|Windows\.zip|macOS\.zip)")
WRAPPERS = {"OpenRevu-Linux.zip", "OpenRevu-Windows.zip", "OpenRevu-macOS.zip"}
HERE = Path(__file__).resolve().parent
APP = "OpenRevu.app/Contents"


def template(name, version):
    return (HERE / name).read_text(encoding="utf8").replace("@VERSION@", version).encode()


def check_name(name, exe):
    # Only the workflow's PyInstaller 6 onedir layout is supported.
    if (not (name == exe or name.startswith("OpenRevu/_internal/"))
            or any(part in ("", ".", "..") or part.endswith((" ", ".")) for part in name.split("/"))
            or re.search(r'[\x00-\x1f\\:*?"<>|]', name)):
        raise ValueError(f"Unexpected archive entry: {name!r}")


def linux(source, output, version):
    exe = "OpenRevu/OpenRevu"
    script = template("install-linux.sh", version)
    with tarfile.open(fileobj=source, mode="r|gz") as src, \
            tarfile.open(fileobj=output, mode="w:gz", compresslevel=6) as dst:
        info = tarfile.TarInfo("Install.sh")
        info.mode, info.size = 0o755, len(script)
        dst.addfile(info, io.BytesIO(script))
        files, parents = set(), set()
        for member in src:
            if member.isdir():
                continue
            name = member.name
            check_name(name, exe)
            ancestors = {str(p) for p in PurePosixPath(name).parents}
            if name in files or name in parents or ancestors & files:
                raise ValueError(f"Conflicting entry: {name}")
            parents.update(ancestors)
            files.add(name)
            info = tarfile.TarInfo(name)
            if member.isfile():
                info.size = member.size
                info.mode = 0o755 if name == exe or member.mode & 0o111 else 0o644
                dst.addfile(info, src.extractfile(member))
            elif member.issym() and name != exe:
                # PyInstaller links top-level shared objects into package directories.
                check_name(str(PurePosixPath(name).parent / member.linkname), exe)
                info.type, info.linkname = tarfile.SYMTYPE, member.linkname
                dst.addfile(info)
            else:
                raise ValueError(f"Unsupported tar entry: {name}")
        if exe not in files or len(files) < 2:
            raise ValueError("Missing Linux executable or runtime")


def zip_bundle(source, output, version, mac):
    exe = "OpenRevu/OpenRevu" if mac else "OpenRevu/OpenRevu.exe"
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as dst:
        if mac:
            dst.writestr(f"{APP}/Info.plist", plistlib.dumps({
                "CFBundleName": "OpenRevu", "CFBundleExecutable": "OpenRevu",
                "CFBundleIdentifier": "org.openrevu.OpenRevu", "CFBundlePackageType": "APPL",
                "CFBundleVersion": version, "CFBundleShortVersionString": version,
                "NSHighResolutionCapable": True,
            }))
        else:
            cmd = template("install-windows.cmd", version).replace(b"\n", b"\r\n")
            dst.writestr("Install.cmd", cmd)
        seen = set()
        for entry in src.infolist():
            if entry.is_dir():
                continue
            name = entry.filename
            check_name(name, exe)
            if name.casefold() in seen or stat.S_ISLNK(entry.external_attr >> 16):
                raise ValueError(f"Duplicate or symlink in ZIP: {name}")
            seen.add(name.casefold())
            if mac:
                # The PyInstaller bootloader looks in Frameworks, NOT MacOS/_internal,
                # when launched from .app/Contents/MacOS.
                name = (f"{APP}/MacOS/OpenRevu" if name == exe else
                        f"{APP}/Frameworks/" + name.removeprefix("OpenRevu/_internal/"))
            info = zipfile.ZipInfo(name, entry.date_time)
            info.create_system = 3
            mode = 0o755 if entry.filename == exe or (entry.external_attr >> 16) & 0o111 else 0o644
            info.external_attr = (stat.S_IFREG | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            with src.open(entry) as data, dst.open(info, "w") as out:
                shutil.copyfileobj(data, out)
        if len(seen) < 2 or exe not in src.namelist():
            raise ValueError("Missing executable or runtime in ZIP")


def convert(name, source, folder):
    version, platform = RELEASE.fullmatch(name).groups()
    suffix = {"Linux.tar.gz": "Linux-Install.tar.gz", "Windows.zip": "Windows-Install.zip",
              "macOS.zip": "macOS-app.zip"}[platform]
    path = folder / f"OpenRevu-{version}-{suffix}"
    with path.open("xb") as output:
        try:
            if platform == "Linux.tar.gz":
                linux(source, output, version)
            else:
                zip_bundle(source, output, version, platform == "macOS.zip")
        except BaseException:
            output.close()
            path.unlink()
            raise
    print(path)


def process(path, folder):
    if RELEASE.fullmatch(path.name):
        with path.open("rb") as source:
            convert(path.name, source, folder)
        return
    with zipfile.ZipFile(path) as wrapper:
        archives = [e for e in wrapper.infolist() if RELEASE.fullmatch(PurePosixPath(e.filename).name)]
        if not archives:
            raise ValueError(f"No OpenRevu release archive in {path}")
        for entry in archives:
            with wrapper.open(entry) as data, tempfile.TemporaryFile() as source:
                shutil.copyfileobj(data, source)
                source.seek(0)
                convert(PurePosixPath(entry.filename).name, source, folder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", type=Path, nargs="+", help="release files, Actions ZIPs or directories")
    parser.add_argument("-o", "--output", type=Path, default=Path("installers"))
    args = parser.parse_args()
    try:
        args.output.mkdir(parents=True, exist_ok=True)
        for path in args.archives:
            if path.is_dir():
                paths = sorted(p for p in path.rglob("OpenRevu-*") if p.is_file() and
                               (RELEASE.fullmatch(p.name) or p.name in WRAPPERS))
                if not paths:
                    parser.error(f"No release archives found in {path}")
                for archive in paths:
                    process(archive, args.output)
            else:
                process(path, args.output)
    except (ValueError, OSError, tarfile.TarError, zipfile.BadZipFile, EOFError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
