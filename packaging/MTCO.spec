# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

SPEC_DIR = Path(SPECPATH).resolve()
ROOT = SPEC_DIR.parent if SPEC_DIR.name.lower() == "packaging" else SPEC_DIR
DATA = ROOT / "src" / "mtco" / "data"

a = Analysis(
    [str(ROOT / "packaging" / "run_mtco.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[(str(DATA), "mtco/data")],
    hiddenimports=[
        "reportlab.pdfbase._fontdata",
        "reportlab.pdfbase.ttfonts",
        "reportlab.platypus",
        "PySide6.QtPrintSupport",
        "xlsxwriter",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "IPython", "pytest"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MTCO",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="MTCO",
)
