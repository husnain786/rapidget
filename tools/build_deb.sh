#!/bin/bash
# Build an installable Ubuntu package: dist/rapidget_<version>_amd64.deb
# Install it with:  sudo apt install ./dist/rapidget_<version>_amd64.deb
set -e
DIR="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
VERSION=$(/usr/bin/python3 -c "import sys; sys.path.insert(0, '$DIR'); import rapidget; print(rapidget.VERSION)")
PKG="rapidget_${VERSION}_amd64"
BUILD="$(mktemp -d)"
ROOT="$BUILD/$PKG"
trap 'rm -rf "$BUILD"' EXIT

echo "==> Building $PKG.deb"
/usr/bin/python3 "$DIR/tools/make_icons.py" >/dev/null

# App files -> /opt/rapidget (same layout as the project folder)
mkdir -p "$ROOT/opt/rapidget"
for d in bin rapidget vendor data extension; do cp -a "$DIR/$d" "$ROOT/opt/rapidget/"; done
cp "$DIR/README.md" "$ROOT/opt/rapidget/"
find "$ROOT/opt/rapidget" -name __pycache__ -type d -prune -exec rm -rf {} +
chmod 755 "$ROOT/opt/rapidget/bin/rapidget"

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
Categories=Network;FileTransfer;GTK;
Keywords=download;idm;video;youtube;manager;
StartupNotify=true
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
Recommends: ffmpeg
Section: net
Priority: optional
Homepage: https://github.com/husnain786/rapidget
Description: IDM-style download manager for Ubuntu
 Multi-connection downloads with pause/resume, a video downloader for
 YouTube and 1000+ sites (yt-dlp, bundled), and a Chrome/Brave extension
 (in /opt/rapidget/extension) that hands browser downloads to RapidGet.
EOF
cat > "$ROOT/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null && update-desktop-database -q /usr/share/applications || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t /usr/share/icons/hicolor || true
exit 0
EOF
cp "$ROOT/DEBIAN/postinst" "$ROOT/DEBIAN/postrm"
chmod 755 "$ROOT/DEBIAN/postinst" "$ROOT/DEBIAN/postrm"

mkdir -p "$DIR/dist"
fakeroot dpkg-deb --build --root-owner-group -Zxz "$ROOT" "$DIR/dist/$PKG.deb" >/dev/null
echo "==> dist/$PKG.deb ($(du -h "$DIR/dist/$PKG.deb" | cut -f1))"
echo "Install:  sudo apt install $DIR/dist/$PKG.deb"
