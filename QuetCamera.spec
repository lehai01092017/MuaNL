# -*- mode: python ; coding: utf-8 -*-
# Đóng gói QuetCamera.exe: pyinstaller --noconfirm QuetCamera.spec
# Video đọc bằng PyAV (có FFmpeg riêng) nên bỏ FFmpeg đi kèm OpenCV (~39 MB) để exe < 100 MB (giới hạn file GitHub).
# Bỏ luôn tkinter test/demo và các module không dùng.

a = Analysis(
    ['QuetCamera.py'],
    pathex=[],
    binaries=[],
    datas=[('data/oui_db.txt.gz', 'data')],          # dữ liệu hãng MAC (IEEE)
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter.test', 'unittest', 'pydoc', 'pytest', 'matplotlib', 'scipy', 'pandas'],
    noarchive=False,
    optimize=0,
)
a.binaries = [b for b in a.binaries if 'opencv_videoio_ffmpeg' not in b[0].lower()]
a.datas = [d for d in a.datas if 'opencv_videoio_ffmpeg' not in d[0].lower()]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='QuetCamera',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
