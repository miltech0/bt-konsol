#!/usr/bin/env python3
"""paketle — BT Konsol'u başka bir Windows makinesine taşımak için zip üret.

`.v` sanal ortamı pakete girmez: içinde mutlak yollar ve bu makinenin Python
sürümüne bağlı ikili dosyalar var. Hedef makinede `kur.cmd` onu yeniden kurar.

Kullanım
--------
    python paketle.py                 bt-konsol.zip (masaüstüne)
    python paketle.py --yer C:\\x.zip   belirtilen yola
"""
from __future__ import annotations

import os
import sys

# Cikti kodlamasi: Turkce Windows'ta varsayilan cp1254 olur ve blok/simge
# karakterleri UnicodeEncodeError verir. Her zaman UTF-8'e sabitle.
for _akis in (sys.stdout, sys.stderr):
    try:
        _akis.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
import zipfile

BURASI = os.path.dirname(os.path.abspath(__file__))

# Pakete girecek dosyalar — araç için gerçekten gerekli olanlar.
DOSYALAR = [
    "btcore.py",        # çekirdek
    "btcrypto.py",      # şifreleme katmanı
    "bttv.py",          # TV kumandası
    "btcli.py",         # komut satırı
    "btmenu.py",        # menü
    "kur.py",           # kurulum
    "btmenu.cmd",
    "btcli.cmd",
    "kur.cmd",
    "bt-on.ps1",        # adaptör açma
    "veritabani.py",    # cihaz veritabanı aracı
    "README.md",
    "test.py",
]

# Klasör olarak girenler (veri/ = oui.tsv, sig.tsv, servis.tsv)
KLASORLER = ["veri"]

# Pakete ASLA girmeyecekler
HARIC = {".v", "__pycache__", ".git", "ayarlar.json", "durum.json",
         "tv-token.txt", "gecmis.csv"}


def topla() -> list[str]:
    var = []
    for d in DOSYALAR:
        p = os.path.join(BURASI, d)
        if os.path.isfile(p):
            var.append(d)
        else:
            print(f"  uyarı: {d} yok, atlandı")
    for k in KLASORLER:
        d = os.path.join(BURASI, k)
        if os.path.isdir(d):
            for kok, _alt, dosyalar in os.walk(d):
                for f in dosyalar:
                    tam = os.path.join(kok, f)
                    var.append(os.path.relpath(tam, BURASI).replace("\\", "/"))
    return var


def main(argv: list[str]) -> int:
    hedef = os.path.join(os.path.expanduser("~"), "Desktop", "bt-konsol.zip")
    if "--yer" in argv:
        i = argv.index("--yer")
        if i + 1 < len(argv):
            hedef = os.path.abspath(argv[i + 1])

    dosyalar = topla()
    if not dosyalar:
        print("  paketlenecek dosya bulunamadı")
        return 1

    os.makedirs(os.path.dirname(hedef) or ".", exist_ok=True)
    with zipfile.ZipFile(hedef, "w", zipfile.ZIP_DEFLATED) as z:
        for d in dosyalar:
            z.write(os.path.join(BURASI, d), os.path.join("bt-konsol", d))

    boyut = os.path.getsize(hedef)
    print(f"  {len(dosyalar)} dosya → {hedef}")
    print(f"  boyut: {boyut / 1024:.0f} KB")
    print()
    print("  Hedef makinede:")
    print("    1. zip'i çıkar")
    print("    2. kur.cmd çift tıkla   (Python 3.10+ kurulu olmalı)")
    print("    3. btmenu.cmd ile başlat")
    print()
    print("  Not: .v sanal ortamı pakete girmedi — kur.cmd yeniden kurar.")
    print("       Takma adlar/gizli cihazlar makineye özeldir, taşınmaz.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
