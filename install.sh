#!/bin/bash
# RapidGet installer - adds the app to your menu, sets up autostart,
# and installs/updates yt-dlp inside the app folder. No sudo needed.
set -e
DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
APPS="$HOME/.local/share/applications"
ICONS="$HOME/.local/share/icons/hicolor"

echo "==> Checking system Python + Qt 6"
/usr/bin/python3 -c "from PySide6 import QtWidgets, QtNetwork, QtDBus" \
  || { echo "Missing PySide6. Run: sudo apt install python3-pyside6.qtwidgets python3-pyside6.qtnetwork python3-pyside6.qtdbus"; exit 1; }

echo "==> Installing/updating yt-dlp into $DIR/vendor"
PIP=""
if command -v pip3 >/dev/null; then PIP="pip3"; fi
if [ -z "$PIP" ] && /usr/bin/python3 -m pip --version >/dev/null 2>&1; then PIP="/usr/bin/python3 -m pip"; fi
if [ -n "$PIP" ]; then
  $PIP install --quiet --upgrade --target "$DIR/vendor" "yt-dlp[default]"
else
  echo "   (pip not found - skipping; existing vendor/ copy will be used)"
fi

echo "==> Generating icons"
/usr/bin/python3 "$DIR/tools/make_icons.py" >/dev/null

echo "==> Installing icons and menu entry"
for n in 16 32 48 64 128 256; do
  mkdir -p "$ICONS/${n}x${n}/apps"
  cp "$DIR/data/icons/hicolor/${n}x${n}/apps/rapidget.png" "$ICONS/${n}x${n}/apps/rapidget.png"
done
mkdir -p "$APPS"
cat > "$APPS/io.github.rapidget.RapidGet.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=RapidGet
GenericName=Download Manager
Comment=Fast multi-connection downloads and video downloader
Exec=$DIR/bin/rapidget %U
Icon=rapidget
Terminal=false
Categories=Network;FileTransfer;Qt;
Keywords=download;idm;video;youtube;manager;torrent;magnet;
MimeType=x-scheme-handler/magnet;application/x-bittorrent;
StartupNotify=true
StartupWMClass=io.github.rapidget.RapidGet
DBusActivatable=false
EOF
chmod +x "$DIR/bin/rapidget"
update-desktop-database "$APPS" >/dev/null 2>&1 || true
gtk-update-icon-cache -q "$ICONS" >/dev/null 2>&1 || true

echo "==> Enabling start at login (runs quietly in the background)"
mkdir -p "$HOME/.config/autostart"
cat > "$HOME/.config/autostart/rapidget.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=RapidGet
Exec=$DIR/bin/rapidget --background
Icon=rapidget
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF

echo "==> Pinning to the dock"
if command -v gsettings >/dev/null; then
  FAV=$(gsettings get org.gnome.shell favorite-apps 2>/dev/null || true)
  if [ -n "$FAV" ] && ! echo "$FAV" | grep -q rapidget; then
    if [ "$FAV" = "@as []" ]; then NEW="['io.github.rapidget.RapidGet.desktop']"
    else NEW="${FAV%]*}, 'io.github.rapidget.RapidGet.desktop']"; fi
    gsettings set org.gnome.shell favorite-apps "$NEW" || true
  fi
fi

echo
if ! command -v ffmpeg >/dev/null; then
  echo "!!  ffmpeg is not installed. For 720p+/4K video and MP3, run:"
  echo "      sudo apt install ffmpeg"
  echo
fi
if ! /usr/bin/python3 -c "import libtorrent" 2>/dev/null; then
  echo "!!  libtorrent is not installed. For torrent and magnet downloads, run:"
  echo "      sudo apt install python3-libtorrent"
  echo
fi
echo "Done! Open 'RapidGet' from your app menu."
echo "Browser extension: chrome://extensions (or brave://extensions) -> Developer mode -> Load unpacked -> $DIR/extension"
