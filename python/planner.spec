# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 스펙 — 단일 exe (일정관리기)

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

# holidays 라이브러리는 국가별 서브모듈을 동적으로 import 하므로 모두 포함
_hidden = collect_submodules('holidays')
# PDF 병합(v1.37, 고객정보) — pypdf 는 필터 · 암호 처리 부품을 그때그때 불러오므로 모두 넣는다
_hidden += collect_submodules('pypdf')
# 숨은 오목(v1.49) 실시간 연결 — 웹소켓(TLS 는 QtNetwork 플러그인)
_hidden += ['PySide6.QtWebSockets', 'PySide6.QtNetwork']

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    # CHANGELOG.md 는 저장소 맨 위에 있다. 이 spec 은 python/ 에서 돌므로 ../ 다.
    # 앱의 [변경 이력] 창이 exe 안에서 이걸 읽는다(planner/changelog.py).
    datas=[('planner.ico', '.'), ('../CHANGELOG.md', '.')],
    hiddenimports=_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',
        'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtWebEngineCore',
        'PySide6.QtWebEngineWidgets', 'PySide6.Qt3DCore', 'PySide6.QtMultimedia',
        'PySide6.QtCharts', 'PySide6.QtDataVisualization',
        # QtPdf 는 빼지 않는다 — '고객정보' 탭의 PDF 미리보기가 이걸 쓴다.
        # (예전엔 쓰는 데가 없어서 용량 줄이려고 빼 두었다)
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='일정관리기',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # 콘솔 창 없음 (GUI 전용)
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='planner.ico',
)
