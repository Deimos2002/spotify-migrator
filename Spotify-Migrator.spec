# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import copy_metadata

import sys
from pathlib import Path
datas = [(str(Path(sys.base_prefix) / 'LICENSE.txt'), 'python-license')]
datas += copy_metadata('comtypes')


a = Analysis(
    ['Spotify-Free.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=['comtypes.stream', 'comtypes.persist', 'comtypes.automation', 'comtypes.client._generate', 'comtypes.tools.codegenerator', 'comtypes.tools.tlbparser'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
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
    name='Spotify-Migrator',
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
)

