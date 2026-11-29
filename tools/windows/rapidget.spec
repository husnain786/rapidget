# PyInstaller spec for the Windows build: pyinstaller tools/windows/rapidget.spec
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parents[1]

a = Analysis(
    [str(ROOT / "tools" / "windows" / "launcher.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "data" / "icons"), "data/icons"), *collect_data_files("yt_dlp_ejs")],
    hiddenimports=collect_submodules("yt_dlp_ejs"),
    # Kept as .py files on disk so a newer yt-dlp downloaded at runtime can take their place on sys.path.
    module_collection_mode={"yt_dlp": "py", "yt_dlp_ejs": "py"},
    excludes=["tkinter", "rapidget.platform.linux", "PySide6.QtDBus", "PySide6.QtQml", "PySide6.QtQuick",
              "PySide6.QtWebEngineCore", "PySide6.QtPdf", "PySide6.QtMultimedia", "PySide6.Qt3DCore"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="RapidGet",
    console=False,
    icon=str(ROOT / "build" / "rapidget.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="RapidGet")
