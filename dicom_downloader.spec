# -*- mode: python ; coding: utf-8 -*-
# DICOM PACS 批量下载工具 PyInstaller 打包配置

import sys
from pathlib import Path

block_cipher = None

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[
        'PyQt6.QtSvg',
        'PyQt6.QtWidgets',
        'PyQt6.QtCore',
        'PyQt6.QtGui',
        'pydicom',
        'pynetdicom',
        'openpyxl',
        'core',
        'core.dicom_query',
        'core.dicom_retrieve',
        'core.node_store',
        'core.file_organizer',
        'core.task_io',
        'ui',
        'ui.main_window',
        'ui.node_manager',
        'models',
        'models.study_model',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter', 'matplotlib', 'numpy', 'scipy',
        'PIL', 'IPython', 'notebook',
    ],
    noarchive=False,
    cipher=block_cipher,
)

pyz = PYZ(a.pure, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='DICOM-PACS下载工具',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,           # 不显示控制台窗口
    disable_windowed_traceback=False,
    icon=None,               # 暂无图标文件
)
