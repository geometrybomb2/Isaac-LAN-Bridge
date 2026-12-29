# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).resolve().parent

datas = [
    (str(ROOT / 'launcher' / 'assets'), 'assets'),
    (str(ROOT / 'launcher' / 'item_catalog.json'), '.'),
    (str(ROOT / 'mod' / 'zzz_online_desync_shield'), 'zzz_online_desync_shield'),
]
winmm_dll = ROOT / 'build' / 'winmm.dll'
if winmm_dll.is_file():
    datas.append((str(winmm_dll), 'build'))
datas += collect_data_files('customtkinter')


a = Analysis(
    [str(ROOT / 'launcher' / 'launcher.py')],
    pathex=[str(ROOT / 'launcher')],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['numpy', 'PIL', 'pygame', 'psutil', 'scipy', 'matplotlib'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='IsaacLanBridge',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(ROOT / 'launcher' / 'assets' / 'app_icon.ico')],
)
