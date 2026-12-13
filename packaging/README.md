# Desktop packages

Build on each target OS using the release workflow's `pip install ".[fill]" pyinstaller`
and `pyinstaller --noconfirm packaging/openrevu.spec`. The desktop build includes cryptography and pyHanko. Run the built executable with `--selftest`.

## Windows Setup

Extract the Windows release archive, then compile `packaging/windows.nsi` with NSIS 3. Example on Linux:

```sh
makensis -DVERSION=0.5.0 -DSOURCE=/absolute/path/to/OpenRevu packaging/windows.nsi
```

This creates a per-user Setup executable with a Start menu shortcut and uninstall entry in Windows Settings. Use either Setup or the ZIP installer, not both. The installer is unsigned unless separately signed before distribution.

## Supplementary downloads

Use trusted archives from the release job. On any host with Python 3.9+:

```sh
python packaging/make_installers.py -o installers downloads/
```

Pass a directory of `OpenRevu-{Linux,Windows,macOS}.zip` Actions artifacts or
versioned release archives, or specify individual files. Supply each build only
once. Outputs are created exclusively; use an empty output folder for a rebuild.
This tool repackages PyInstaller 6 onedir builds; it does not cross-compile, change
architecture, verify provenance, sign, notarize, or publish. Keep the originals.

* **Linux:** extract `*-Linux-Install.tar.gz` into a fresh directory and run
  `sh Install.sh` from there as your normal user. Requires GNU coreutils, a
  symlink-capable filesystem, compatible glibc and the system libraries needed by
  Qt (including the display driver). The app goes in `$XDG_DATA_HOME/OpenRevu/VERSION`
  and the launcher in `$XDG_DATA_HOME/applications/OpenRevu-VERSION.desktop`;
  `XDG_DATA_HOME` defaults to `~/.local/share`.
* **Windows:** Extract All from `*-Windows-Install.zip` into a short, fresh path,
  then double-click `Install.cmd`. Uses Windows PowerShell and WScript.Shell for
  a per-user Start menu shortcut. Installs in `%LOCALAPPDATA%\Programs\OpenRevu\VERSION`.
  If local policy blocks installation, consult your administrator. The extracted
  `OpenRevu` folder also contains the portable application.
* **macOS:** extract `*-macOS-app.zip` with Archive Utility. Move `OpenRevu.app`
  into `~/Applications` without replacing an existing app. This is a reconstructed
  bundle: the workflow archives the onedir folder, not PyInstaller's native `.app`.
  For distribution requiring signing/notarization use the original native `.app`
  from a macOS build. Test on matching hardware before distributing.

Linux and Windows installers don't launch the program or enable autostart. They
refuse existing version folders and shortcuts. To uninstall or retry a failed
install, inspect and remove only that version's files and shortcut. Do not
bypass platform warnings or protections for unsigned builds.
