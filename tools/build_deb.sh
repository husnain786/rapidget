#!/bin/bash
# Build an installable Ubuntu package: dist/rapidget_<version>_amd64.deb
# Install it with:  sudo apt install ./dist/rapidget_<version>_amd64.deb
set -e
DIR="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
VERSION=$(/usr/bin/python3 -c "import sys; sys.path.insert(0, '$DIR'); import rapidget; print(rapidget.VERSION)")
PKG="rapidget_${VERSION}_amd64"
APT_URL="${APT_URL:-https://husnain786.github.io/rapidget}"
BUILD="$(mktemp -d)"
ROOT="$BUILD/$PKG"
trap 'rm -rf "$BUILD"' EXIT

if [ ! -d "$DIR/vendor/yt_dlp" ]; then
  echo "vendor/yt_dlp is missing, run ./install.sh first" >&2
  exit 1
fi

echo "==> Building $PKG.deb"
/usr/bin/python3 "$DIR/tools/make_icons.py" >/dev/null

# App files -> /opt/rapidget (same layout as the project folder)
mkdir -p "$ROOT/opt/rapidget"
for d in bin rapidget vendor data extension; do cp -a "$DIR/$d" "$ROOT/opt/rapidget/"; done
cp "$DIR/README.md" "$ROOT/opt/rapidget/"
# pip's console scripts and man pages carry the build machine's interpreter path
rm -rf "$ROOT/opt/rapidget/vendor/bin" "$ROOT/opt/rapidget/vendor/share"
find "$ROOT/opt/rapidget" -name __pycache__ -type d -prune -exec rm -rf {} +
chmod 755 "$ROOT/opt/rapidget/bin/rapidget"

# /opt is read-only for users, so ship the bytecode or every start recompiles yt-dlp
/usr/bin/python3 -m compileall -q -j0 -s "$ROOT" -p / \
  "$ROOT/opt/rapidget/rapidget" "$ROOT/opt/rapidget/vendor" >/dev/null

# Command, menu entry, icons, start at login
mkdir -p "$ROOT/usr/bin" "$ROOT/usr/share/applications" "$ROOT/etc/xdg/autostart"
ln -s /opt/rapidget/bin/rapidget "$ROOT/usr/bin/rapidget"
for n in 16 32 48 64 128 256; do
  install -Dm644 "$DIR/data/icons/hicolor/${n}x${n}/apps/rapidget.png" \
    "$ROOT/usr/share/icons/hicolor/${n}x${n}/apps/rapidget.png"
done
cat > "$ROOT/usr/share/applications/io.github.rapidget.RapidGet.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=RapidGet
GenericName=Download Manager
Comment=Fast multi-connection downloads and video downloader
Exec=/usr/bin/rapidget %U
Icon=rapidget
Terminal=false
Categories=Network;FileTransfer;Qt;
Keywords=download;idm;video;youtube;manager;torrent;magnet;
MimeType=x-scheme-handler/magnet;application/x-bittorrent;
StartupNotify=true
StartupWMClass=io.github.rapidget.RapidGet
EOF
cat > "$ROOT/etc/xdg/autostart/rapidget.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=RapidGet
Exec=/usr/bin/rapidget --background
Icon=rapidget
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF

# APT source, so later versions arrive through the normal Ubuntu updates
install -Dm644 "$DIR/data/rapidget-archive-keyring.gpg" \
  "$ROOT/usr/share/keyrings/rapidget-archive-keyring.gpg"
mkdir -p "$ROOT/etc/apt/sources.list.d"
cat > "$ROOT/etc/apt/sources.list.d/rapidget.sources" <<EOF
Types: deb
URIs: $APT_URL
Suites: stable
Components: main
Architectures: amd64
Signed-By: /usr/share/keyrings/rapidget-archive-keyring.gpg
EOF

# Clean permissions (dirs 755, files 644, scripts keep +x)
chmod -R u+rwX,go+rX,go-w "$ROOT"

# Package metadata
mkdir -p "$ROOT/DEBIAN"
SIZE=$(du -sk "$ROOT" --exclude=DEBIAN | cut -f1)
cat > "$ROOT/DEBIAN/control" <<EOF
Package: rapidget
Version: $VERSION
Architecture: amd64
Maintainer: Hasnain Raza <30142180+husnain786@users.noreply.github.com>
Installed-Size: $SIZE
Depends: python3 (>= 3.14), python3 (<< 3.15), python3-pyside6.qtwidgets, python3-pyside6.qtnetwork, python3-pyside6.qtdbus, libglib2.0-bin, libx11-6
Recommends: ffmpeg, python3-libtorrent
Section: net
Priority: optional
Homepage: https://github.com/husnain786/rapidget
Description: IDM-style download manager for Ubuntu
 Multi-connection downloads with pause/resume, a video downloader for
 YouTube and 1000+ sites (yt-dlp, bundled), torrents (python3-libtorrent),
 and a Chrome/Brave extension
 (in /opt/rapidget/extension) that hands browser downloads to RapidGet.
EOF
cat > "$ROOT/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null && update-desktop-database -q /usr/share/applications || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t /usr/share/icons/hicolor || true
exit 0
EOF
printf "%s\n" /etc/xdg/autostart/rapidget.desktop /etc/apt/sources.list.d/rapidget.sources > "$ROOT/DEBIAN/conffiles"
cp "$ROOT/DEBIAN/postinst" "$ROOT/DEBIAN/postrm"
chmod 755 "$ROOT/DEBIAN/postinst" "$ROOT/DEBIAN/postrm"

mkdir -p "$DIR/dist"
fakeroot dpkg-deb --build --root-owner-group -Zxz "$ROOT" "$DIR/dist/$PKG.deb" >/dev/null
echo "==> dist/$PKG.deb ($(du -h "$DIR/dist/$PKG.deb" | cut -f1))"
echo "Install:  sudo apt install $DIR/dist/$PKG.deb"
