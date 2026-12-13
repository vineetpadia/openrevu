#!/bin/sh
set -eu
umask 077
version='@VERSION@'
cd -- "$(dirname -- "$0")"
data=${XDG_DATA_HOME:-"$HOME/.local/share"}
# Keep Exec a single literal argument, even in home directories with spaces.
case "$data" in
    /*) ;;
    *) echo 'Expected an absolute user data path.' >&2; exit 1 ;;
esac
case "$data" in
    *[![:alnum:]_./\ -]*) echo 'Unsupported special character in user data path.' >&2; exit 1 ;;
esac
dest="$data/OpenRevu/$version"
menu="$data/applications/OpenRevu-$version.desktop"
if [ ! -f OpenRevu/OpenRevu ] || [ ! -d OpenRevu/_internal ]; then
    echo 'Extract the entire archive before installing.' >&2
    exit 1
fi
if [ -e "$menu" ] || [ -L "$menu" ] || [ -e "$dest" ] || [ -L "$dest" ]; then
    echo "Refusing to replace $dest or $menu" >&2
    exit 1
fi
mkdir -p -- "$data/OpenRevu" "$data/applications"
mkdir -- "$dest"
cp -a -- OpenRevu/. "$dest/"
chmod u+x "$dest/OpenRevu"
cat > "$dest/launcher.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=OpenRevu $version
Exec="$dest/OpenRevu"
Icon=applications-graphics
Terminal=false
Categories=Office;Graphics;
EOF
ln -sT -- "$dest/launcher.desktop" "$menu"
printf 'Installed %s\nMenu entry: %s\n' "$dest" "$menu"
