#!/usr/bin/env python3
"""test — BT Konsol regresyon testleri.

ÖNEMLİ: Bu betik GERÇEK ayar dosyasına dokunmaz. `HERMES_BLE_DIR` ile
kendine geçici bir klasör açar, test bitince siler. Elle menü denemesi
yaparken de aynı yöntemi kullan: gerçek `ayarlar.json`'ı kirletme.

Kullanım
--------
    python test.py              tümü
    python test.py --hizli      bağlantı gerektirenleri atla
    python test.py --liste      sadece test adlarını yaz
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time

BURASI = os.path.dirname(os.path.abspath(__file__))
PY = os.path.join(BURASI, ".v", "Scripts", "python.exe")
if not os.path.exists(PY):
    PY = sys.executable

# Testler bu klasörde koşar; gerçek ayarlar %LOCALAPPDATA%\hermes\ble'de kalır.
IZOLE = os.path.join(tempfile.gettempdir(), "bt-konsol-test")


def _env() -> dict:
    e = {
        "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"),
        "PATH": os.path.join(BURASI, ".v", "Scripts") + r";C:\Windows\System32;C:\Windows",
        "LOCALAPPDATA": os.environ.get("LOCALAPPDATA", ""),
        "USERPROFILE": os.environ.get("USERPROFILE", ""),
        "TEMP": os.environ.get("TEMP", ""), "TMP": os.environ.get("TMP", ""),
        "SystemDrive": "C:",
        "HERMES_BLE_DIR": IZOLE,          # <<< asıl koruma
        "PYTHONPATH": "",
    }
    return e


def _kos(args: list[str], sure: int = 120, girdi: str | None = None):
    t0 = time.time()
    try:
        r = subprocess.run([PY] + args, capture_output=True, text=True, cwd=BURASI,
                           env=_env(), timeout=sure, input=girdi,
                           encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return None, "", f"zaman aşımı ({sure}s)", time.time() - t0
    cikti = (r.stdout or "") + (r.stderr or "")
    bozuk = "Traceback" in cikti
    return r.returncode, cikti, ("" if not bozuk else "traceback"), time.time() - t0


# (ad, argv, süre, bağlantı gerekir mi)
TESTLER = [
    ("tara",             ["btcli.py", "tara", "--sure", "6"], 90, True),
    ("tara --json",      ["btcli.py", "tara", "--sure", "6", "--json"], 90, True),
    ("tara --csv",       ["btcli.py", "tara", "--sure", "6", "--csv", os.path.join(IZOLE, "t.csv")], 90, True),
    ("tara --min-rssi",  ["btcli.py", "tara", "--sure", "6", "--min-rssi", "-70"], 90, True),
    ("tara --bilinen",   ["btcli.py", "tara", "--sure", "6", "--bilinen"], 90, True),
    ("izle",             ["btcli.py", "izle", "--sure", "6"], 90, True),
    ("cihazlar",         ["btcli.py", "cihazlar"], 60, False),
    ("ayar",             ["btcli.py", "ayar"], 60, False),
    ("ayar set",         ["btcli.py", "ayar", "tarama_suresi", "20"], 60, False),
    ("adlandir",         ["btcli.py", "adlandir", "AA:BB:CC:DD:EE:FF", "test"], 60, False),
    ("gizle",            ["btcli.py", "gizle", "AA:BB:CC:DD:EE:FF"], 60, False),
    ("gizle --geri-al",  ["btcli.py", "gizle", "AA:BB:CC:DD:EE:FF", "--geri-al"], 60, False),
    ("adaptor",          ["btcli.py", "adaptor"], 60, False),
    ("tv",               ["btcli.py", "tv"], 60, False),
    ("sinyal",           ["btcli.py", "sinyal", "11:22:33:44:55:0A", "--sure", "6"], 90, True),
    ("sinyal --json",    ["btcli.py", "sinyal", "11:22:33:44:55:0A", "--sure", "6", "--json"], 90, True),
    ("pil",              ["btcli.py", "pil", "11:22:33:44:55:02"], 120, True),
    ("tara --takma",     ["btcli.py", "tara", "--sure", "6", "--takma", "--takma-limit", "1"], 150, True),
    ("tara --pil",       ["btcli.py", "tara", "--sure", "6", "--pil", "--pil-limit", "1"], 150, True),
    ("crypto selftest",  ["btcrypto.py", "--selftest"], 90, False),
    ("crypto entropi",   ["btcrypto.py", "--entropi"], 60, False),
    ("crypto yollar",    ["btcrypto.py", "--yollar"], 60, False),
    ("crypto anahtarlar", ["btcrypto.py", "--anahtarlar"], 60, False),
    ("bttv durum",       ["bttv.py", "durum"], 60, False),
    ("veritabani durum", ["veritabani.py", "--durum"], 60, False),
    ("veritabani sorgu", ["veritabani.py", "--ara", "11:22:33:44:55:0A"], 60, False),
    ("kur --kontrol",    ["kur.py", "--kontrol"], 90, False),
    ("menü aç/kapa",     ["btmenu.py"], 90, False),
    ("menü: tara+seç",   ["btmenu.py"], 180, True),
]


def main(argv: list[str]) -> int:
    hizli = "--hizli" in argv
    if "--liste" in argv:
        for ad, _, _, bag in TESTLER:
            print(f"  {'[ağ] ' if bag else '     '}{ad}")
        return 0

    os.makedirs(IZOLE, exist_ok=True)
    gercek = os.path.join(os.environ.get("LOCALAPPDATA", ""), "hermes", "ble", "ayarlar.json")
    gercek_once = os.path.getmtime(gercek) if os.path.exists(gercek) else None

    print(f"\n  izole klasör: {IZOLE}")
    print(f"  gerçek ayarlar korunuyor: {gercek}\n")

    hata = []
    for ad, args, sure, bag in TESTLER:
        if hizli and bag:
            print(f"  [ATLA] {ad}")
            continue
        if ad == "menü: tara+seç":
            girdi = "1\n1\n0\n0\n0\n"      # tara · 1. cihaz · geri · ana menü · çıkış
        else:
            girdi = "0\n" if "menü" in ad else None
        kod, cikti, sorun, gecen = _kos(args, sure, girdi)
        if sorun:
            hata.append(ad)
            satir = [l for l in cikti.splitlines() if l.strip()][-1:] or [sorun]
            print(f"  [HATA] {ad:<18} {gecen:5.1f}s | {satir[0][:70]}")
        else:
            print(f"  [OK]   {ad:<18} {gecen:5.1f}s")

    # gerçek ayar dosyasına dokunuldu mu?
    gercek_sonra = os.path.getmtime(gercek) if os.path.exists(gercek) else None
    sizinti = gercek_once != gercek_sonra

    shutil.rmtree(IZOLE, ignore_errors=True)

    print()
    if sizinti:
        print("  !! UYARI: gerçek ayar dosyası değişti — test izolasyonu bozuk")
    else:
        print("  gerçek ayarlar dokunulmadı ✓")
    print(f"  {len(TESTLER)-len(hata)}/{len(TESTLER)} geçti" +
          (f" | hata: {', '.join(hata)}" if hata else ""))
    return 1 if hata else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
