# -*- mode: python ; coding: utf-8 -*-
"""BT Konsol 2.0 — PyInstaller derleme tanımı.

Tek dosya (--onefile) yerine klasör (--onedir) seçildi:
  - onefile her açılışta ~300 MB'ı geçici klasöre açar; WebView2 başlatırken
    bu 3-6 saniye gecikme demek.
  - onedir anında açılır, DLL'ler bir kez diskte durur.
Kullanıcı için fark yok: tek bir "BT Konsol.exe" çift tıklanır.

_MEIPASS yerine _internal klasörü: PyInstaller 6+ varsayılanı.
"""
import os

BURADA = os.path.abspath(".")

a = Analysis(
    ["btui.py"],
    pathex=[BURADA],
    binaries=[],
    datas=[
        ("ui/index.html", "ui"),
        ("assets/BTKonsol.ico", "assets"),
        # isim veritabanı — 59k kayıt, gömülmezse tüm cihazlar "bilinmeyen" olur
        ("veri/oui.tsv", "veri"),
        ("veri/sig.tsv", "veri"),
        ("veri/servis.tsv", "veri"),
    ],
    hiddenimports=[
        # pywebview .NET/Edge backend — dinamik yüklenir, statik analiz görmez
        "webview",
        "webview.platforms.edgechromium",
        "webview.platforms.winforms",
        # bleak Windows backend
        "bleak",
        "bleak.backends.winrt",
        "bleak.backends.winrt.client",
        "bleak.backends.winrt.scanner",
        # winrt modülleri (bleak + btcore'un radyo/WOL kısımları)
        "winrt.windows.devices.bluetooth",
        "winrt.windows.devices.bluetooth.advertisement",
        "winrt.windows.devices.bluetooth.genericattributeprofile",
        "winrt.windows.devices.enumeration",
        "winrt.windows.devices.radios",
        "winrt.windows.foundation",
        "winrt.windows.storage.streams",
        # pythonnet (webview WinForms köprüsü)
        "clr",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # gereksiz ağırlık — paketin içine girmesin
        "tkinter", "matplotlib", "numpy", "scipy", "pandas",
        "PyQt5", "PyQt6", "PySide2", "PySide6",
        "pytest", "IPython", "notebook",
    ],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="BT Konsol",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                      # UPX antivirüs tetikliyor, kapalı
    console=False,                  # PENCERE UYGULAMASI — konsol açılmaz
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="assets/BTKonsol.ico",
    version=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="BTKonsol",
)
