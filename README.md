# RapidGet: a download manager for Ubuntu

A personal IDM-style download manager for Ubuntu (GNOME), written in Python + Qt 6 (PySide6).

![RapidGet main window](docs/screenshots/main-window.png)

<table>
  <tr>
    <td><img src="docs/screenshots/video-popup.png" alt="Download Video window"></td>
    <td><img src="docs/screenshots/download-popup.png" alt="Download File Info window"></td>
  </tr>
  <tr>
    <td align="center">Pick a video quality or audio only</td>
    <td align="center">Every browser download asks first</td>
  </tr>
</table>

<details>
<summary>Dark mode</summary>

![RapidGet main window in dark mode](docs/screenshots/main-window-dark.png)
</details>

## Features
- **Multi-connection downloads**: each file is split into up to 32 parts that download in
  parallel. When a part finishes early it takes over half of the slowest remaining part.
- **Pause / resume**, even after closing the app or restarting the PC (when the server supports it).
- **Video downloads** from YouTube and 1000+ sites (via yt-dlp), with a **format picker**
  (4K / 1080p / 720p … / MP3 / M4A) that shows the thumbnail and file sizes.
- **Chrome / Brave extension**:
  - A floating **⬇ Download this video** button on top of videos. It stays inside the video's
    top-right corner, and you can **drag it** anywhere inside the video (the position is remembered).
  - Clicking it opens a small **Download Video** window on top of the browser: quality (4K … 144p,
    MP3, M4A), file name and folder, then **Start Download**, **Download Later** or **Cancel**.
  - Normal downloads get the same IDM-style **Download File Info** window (turn it off in Preferences
    → *Ask before each browser download* to start them straight away).
  - The main window never pops up by itself; open it from the dock icon or the tray icon whenever you want.
  - Takes over normal browser downloads (PDF, ZIP, ISO…) automatically. You can turn this off.
  - Right-click menu: *Download with RapidGet* on links, images, videos and pages.
- Automatic sorting into `Videos`, `Music`, `Documents`, `Compressed`, `Programs`, `Images`, `Other`.
- Queue with a limit on simultaneous downloads, speed / ETA, and desktop notifications.
- IDM-style main window: toolbar, a category sidebar with counts (Compressed, Documents, Music,
  Programs, Video, Images, Other, Unfinished, Finished), sortable columns with progress bars,
  multi-select and a right-click menu. Follows the system light/dark style.
- Keeps running in the background when you close the window, so the browser button always works.
  Quit from the File menu or the tray icon.

## Install
```bash
sudo apt install python3-pyside6.qtwidgets python3-pyside6.qtnetwork python3-pyside6.qtdbus
./install.sh
sudo apt install ffmpeg   # needed for 720p+/4K video and MP3
```
Then open **RapidGet** from the app menu. The installer also pins it to the dock and makes it start
quietly in the background at every login (turn that off in Preferences → *Start at login*).

### Browser extension (Chrome or Brave)
The extension adds the video download button and sends browser downloads to RapidGet. It is not on
the Chrome Web Store, so you load it by hand once:

1. Find the extension folder. It comes with RapidGet:

   | How you installed RapidGet | Extension folder |
   |---|---|
   | `.deb` package | `/opt/rapidget/extension` |
   | Windows installer | `%LOCALAPPDATA%\Programs\RapidGet\extension` |
   | From source (`install.sh`) | the `extension` folder in this project |

   In RapidGet, the **Extension** button on the toolbar shows the same folder with a **Copy** button.
2. Open `chrome://extensions` in Chrome (or `brave://extensions` in Brave).
3. Turn on **Developer mode** with the switch in the top-right corner.
4. Click **Load unpacked** and choose the extension folder from step 1.
5. **RapidGet Integration** now shows in the list. Pin it from the puzzle icon if you like. Its popup
   has on/off switches and *Reset video button position*.
6. Refresh any tabs that were already open.

Keep the folder where it is: Chrome loads the extension from it every time it starts. After an update
of RapidGet, click the ↻ reload icon on the RapidGet Integration card in `chrome://extensions`.

## How it fits together
```
Chrome/Brave extension ──HTTP (127.0.0.1:47865, extension-only)──► RapidGet app (Qt 6)
                                                                     ├─ engine.py   multi-connection HTTP
                                                                     ├─ video.py    yt-dlp + format list
                                                                     └─ manager.py  queue, resume state
```
- The bridge only listens on `127.0.0.1` and only accepts requests carrying the extension's custom
  header, so websites can't trigger downloads.
- State: `~/.local/share/rapidget/downloads.json`. Settings: `~/.config/rapidget/settings.json`.
- RapidGet runs through XWayland so its popups can come to the front (GNOME blocks that for
  background Wayland apps). Set `RAPIDGET_WAYLAND=1` to run it as a native Wayland app instead.
- Run from source: `bin/rapidget` (uses the system `/usr/bin/python3` with PySide6 from apt).
- Update yt-dlp (do this if a video site stops working): run `./install.sh` again.

## Limits
- DRM-protected streaming (Netflix, Prime Video, Disney+, Spotify) can't be downloaded.
- Some servers don't allow multiple connections or resume. RapidGet then falls back to one connection.

## License
RapidGet is free software, released under the [GNU General Public License v3.0](LICENSE).
