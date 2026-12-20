# PyInstaller spec for MD Studio (Windows build, run on Windows by CI).
#
# Build with:  pyinstaller MDStudio.spec --noconfirm
# The result is dist/MD Studio/MD Studio.exe (windowed, no console).

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

BASE = Path(SPECPATH).resolve()

datas = [
    (str(BASE / "index.html"), "."),
    (str(BASE / "assets" / "mdstudio.ico"), "assets"),
    (str(BASE / "assets" / "mdstudio-stopped.ico"), "assets"),
    (str(BASE / "tessdata" / "ara.traineddata"), "tessdata"),
    (str(BASE / "tessdata" / "eng.traineddata"), "tessdata"),
]

hiddenimports = (
    collect_submodules("uvicorn")
    + collect_submodules("markitdown")
    + collect_submodules("pystray")
    + [
        "app",
        "ocr_engines",
        "PIL._tkinter_finder",
        "pkg_resources.py2_warn",
        "multipart",
        "magika",
        "onnxruntime",
    ]
)

a = Analysis(
    [str(BASE / "launcher.py")],
    pathex=[str(BASE)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pytest", "notebook"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MD Studio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,          # no console window
    icon=str(BASE / "assets" / "mdstudio.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="MD Studio",
)
