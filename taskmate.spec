# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 스펙.  빌드:  pyinstaller taskmate.spec --noconfirm

- onefile 대신 onedir 를 기본으로 한다. 실행 속도가 빠르고,
  백신 오탐이 적으며, 사내 PC 에서 문제가 생겼을 때 파일 단위로 확인하기 쉽다.
- 아이콘은 tools/make_icon.py 가 만든 build_assets/taskmate.ico 를 쓴다(없어도 빌드된다).
"""
from pathlib import Path

ROOT = Path(SPECPATH)
ICON = ROOT / "build_assets" / "taskmate.ico"

# 쓰지 않는 Qt 모듈을 빼서 배포 크기를 줄인다.
EXCLUDES = [
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtQuick", "PySide6.QtQml", "PySide6.Qt3DCore", "PySide6.QtCharts",
    "PySide6.QtDataVisualization", "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.QtOpenGL", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtBluetooth",
    "PySide6.QtPositioning", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtTest",
    "PySide6.QtNetworkAuth", "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtUiTools",
    "tkinter", "unittest", "pydoc_data", "pytest", "numpy", "matplotlib", "PIL",
]

a = Analysis(
    [str(ROOT / "run.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[],
    hiddenimports=["taskmate", "taskmate.app"],
    hookspath=[],
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="업무요청관리",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,               # 콘솔 창 없이 실행
    disable_windowed_traceback=False,
    icon=str(ICON) if ICON.exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="업무요청관리",
)
