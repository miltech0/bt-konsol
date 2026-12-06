#!/usr/bin/env python3
"""veritabani — cihaz adı/üretici veritabanını indir ve derle.

Neden gerekli: MAC adresinin ilk 3 baytı üreticiye aittir (IEEE OUI). Ama
taramada görünen cihazların çoğu ya rastgele MAC kullanır (telefon/tablet)
ya da adını yayınlamaz. Üretici veritabanı olmadan bu satırlar "bilinmeyen"
kalır; olduğunda "Xiaomi cihazı", "Apple cihazı" gibi anlamlı etiket çıkar.

Kaynaklar (hepsi ücretsiz, kayıt gerekmez)
------------------------------------------
* IEEE OUI/MA-M/MA-S  : MAC öneki → kuruluş adı
* Bluetooth SIG       : Company Identifier → şirket adı
* Bluetooth SIG       : Service UUID → servis adı

Kullanım
--------
    python veritabani.py --guncelle     indir + derle
    python veritabani.py --durum        mevcut veritabanı bilgisi
    python veritabani.py --ara 4A:D1:BA

Çıktı `veri/` klasörüne yazılır: oui.tsv, sig.tsv, servis.tsv
"""
from __future__ import annotations

import os
import re
import sys
import time

for _akis in (sys.stdout, sys.stderr):
    try:
        _akis.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

BURASI = os.path.dirname(os.path.abspath(__file__))
VERI = os.path.join(BURASI, "veri")

KAYNAKLAR = {
    "oui": "https://standards-oui.ieee.org/oui/oui.csv",
    "mam": "https://standards-oui.ieee.org/oui28/mam.csv",
    "mas": "https://standards-oui.ieee.org/oui36/oui36.csv",
    "sig": "https://bitbucket.org/bluetooth-SIG/public/raw/main/assigned_numbers/"
           "company_identifiers/company_identifiers.yaml",
    "servis": "https://bitbucket.org/bluetooth-SIG/public/raw/main/assigned_numbers/"
              "uuids/service_uuids.yaml",
    "uyesrv": "https://bitbucket.org/bluetooth-SIG/public/raw/main/assigned_numbers/"
              "uuids/member_uuids.yaml",
}

# Kuruluş adından hukuki ekleri at. "Xiaomi Communications Co., Ltd." → "Xiaomi"
_TUZAK = [
    r"\bco\.,?\s*ltd\.?", r"\bco\.,?\s*limited\b", r"\bltd\.?", r"\blimited\b",
    r"\binc\.?", r"\bcorporation\b", r"\bcorp\.?", r"\bgmbh\b", r"\bllc\b",
    r"\bplc\b", r"\bs\.?a\.?u?\b", r"\bb\.?v\.?\b", r"\bag\b", r"\bkg\b",
    r"\bs\.?r\.?l\.?\b", r"\bsarl\b", r"\bpty\b", r"\bkk\b", r"\bspa\b",
    r"\bcompany\b", r"\bholdings?\b", r"\bgroup\b", r"\btech\.?\b",
    r"\btechnolog(y|ies)\b", r"\belectronics?\b", r"\belectric(al)?\b",
    r"\bcommunications?\b", r"\btelecom(munications)?\b", r"\bmobile\b",
    r"\bindustrial\b", r"\bint'?l\b", r"\binternational\b", r"\bcorporate\b",
    r"\bbranch\b", r"\boffice\b", r"\bchina\b", r"\b(shenzhen|dongguan|guangzhou|"
    r"shanghai|beijing|hangzhou|suzhou|ningbo)\b",
]
_TUZAK_RE = re.compile("|".join(_TUZAK), re.I)


def kisalt(ad: str, maks: int = 30) -> str:
    """IEEE'nin uzun kuruluş adını okunur kısa ada çevir."""
    a = (ad or "").strip().strip('"')
    a = re.sub(r"\s+", " ", a)
    onceki = None
    while onceki != a:                       # art arda ekleri at
        onceki = a
        a = _TUZAK_RE.sub(" ", a)
        a = re.sub(r"[\s,.;&/-]+$", "", re.sub(r"^[\s,.;&/-]+", "", a))
        a = re.sub(r"\s{2,}", " ", a).strip()
    a = re.sub(r"[\s,;.-]+$", "", a).strip()
    if not a:
        a = (ad or "").strip().strip('"')[:maks]
    if len(a) > maks:                        # kelime sınırında kes
        kes = a[:maks]
        if " " in kes:
            kes = kes.rsplit(" ", 1)[0]
        a = kes
    return a


def _indir(ad: str, url: str, hedef: str) -> str:
    import urllib.request
    print(f"  {ad:<8} indiriliyor…", end="", flush=True)
    t0 = time.time()
    istek = urllib.request.Request(url, headers={"User-Agent": "bt-konsol/2"})
    with urllib.request.urlopen(istek, timeout=180) as r:
        ham = r.read()
    open(hedef, "wb").write(ham)
    print(f"\r  {ad:<8} {len(ham)/1024:>7.0f} KB  {time.time()-t0:4.1f}s")
    return hedef


def _csv_oku(yol: str, uzunluk: int) -> dict[str, str]:
    """IEEE CSV: Registry,Assignment,Organization Name,Address"""
    import csv
    d: dict[str, str] = {}
    with open(yol, encoding="utf-8", errors="replace", newline="") as f:
        for satir in csv.DictReader(f):
            pref = (satir.get("Assignment") or "").strip().upper()
            org = (satir.get("Organization Name") or "").strip()
            if len(pref) == uzunluk and org:
                d[pref] = kisalt(org)
    return d


def _yaml_oku(yol: str) -> list[tuple[int, str]]:
    """SIG YAML: '- value: 0x004C\\n    name: 'Apple, Inc.'' — bağımlılıksız."""
    sonuc: list[tuple[int, str]] = []
    deger = None
    for satir in open(yol, encoding="utf-8", errors="replace"):
        m = re.match(r"\s*-\s*(?:value|uuid):\s*(0x[0-9A-Fa-f]+|\d+)", satir)
        if m:
            deger = int(m.group(1), 0)
            continue
        m = re.match(r"\s*name:\s*[\"']?(.*?)[\"']?\s*$", satir)
        if m and deger is not None:
            sonuc.append((deger, m.group(1).replace("''", "'").strip()))
            deger = None
    return sonuc


def guncelle() -> int:
    os.makedirs(VERI, exist_ok=True)
    gecici = os.path.join(VERI, "_indirilen")
    os.makedirs(gecici, exist_ok=True)
    print("\n  kaynaklar")

    yollar = {}
    for ad, url in KAYNAKLAR.items():
        yol = os.path.join(gecici, ad + os.path.splitext(url)[1])
        try:
            yollar[ad] = _indir(ad, url, yol)
        except Exception as e:
            print(f"\r  {ad:<8} HATA: {type(e).__name__}: {str(e)[:70]}")
            if ad in ("oui", "sig"):
                print("  !! zorunlu kaynak inmedi, iptal")
                return 1

    print("\n  derleniyor")
    oui: dict[str, str] = {}
    for anahtar, uzunluk in (("oui", 6), ("mam", 7), ("mas", 9)):
        if anahtar in yollar:
            parca = _csv_oku(yollar[anahtar], uzunluk)
            oui.update(parca)
            print(f"  {anahtar:<8} {len(parca):>6} önek")

    satirlar = sorted(oui.items(), key=lambda x: (len(x[0]), x[0]))
    with open(os.path.join(VERI, "oui.tsv"), "w", encoding="utf-8", newline="\n") as f:
        for p, a in satirlar:
            f.write(f"{p}\t{a}\n")
    print(f"  oui.tsv  {len(satirlar):>6} satır")

    if "sig" in yollar:
        sig = _yaml_oku(yollar["sig"])
        with open(os.path.join(VERI, "sig.tsv"), "w", encoding="utf-8", newline="\n") as f:
            for v, a in sorted(sig):
                f.write(f"{v}\t{kisalt(a, 34)}\n")
        print(f"  sig.tsv  {len(sig):>6} satır")

    srv: dict[int, str] = {}
    if "servis" in yollar:
        srv.update(dict(_yaml_oku(yollar["servis"])))
    if "uyesrv" in yollar:
        for v, a in _yaml_oku(yollar["uyesrv"]):
            srv.setdefault(v, kisalt(a, 34) + " (üye)")
    if srv:
        with open(os.path.join(VERI, "servis.tsv"), "w", encoding="utf-8", newline="\n") as f:
            for v, a in sorted(srv.items()):
                f.write(f"{v:04X}\t{a}\n")
        print(f"  servis.tsv {len(srv):>5} satır")

    import shutil
    shutil.rmtree(gecici, ignore_errors=True)
    toplam = sum(os.path.getsize(os.path.join(VERI, x))
                 for x in os.listdir(VERI) if x.endswith(".tsv"))
    print(f"\n  bitti · veri/ toplam {toplam/1024:.0f} KB")
    return 0


def durum() -> int:
    if not os.path.isdir(VERI):
        print("\n  veri/ yok — çalıştır: python veritabani.py --guncelle\n")
        return 1
    print()
    for ad in ("oui.tsv", "sig.tsv", "servis.tsv"):
        yol = os.path.join(VERI, ad)
        if os.path.exists(yol):
            n = sum(1 for _ in open(yol, encoding="utf-8", errors="replace"))
            yas = (time.time() - os.path.getmtime(yol)) / 86400
            print(f"  {ad:<12} {n:>6} satır  {os.path.getsize(yol)/1024:>6.0f} KB"
                  f"  ({yas:.0f} gün önce)")
        else:
            print(f"  {ad:<12} yok")
    print("\n  tazelemek için: python veritabani.py --guncelle\n")
    return 0


def ara(mac: str) -> int:
    sys.path.insert(0, BURASI)
    import btcore
    mac = btcore.mac_norm(mac)
    print(f"\n  {mac}")
    if btcore.rastgele_mac_mi(mac):
        print("  tür     : RASTGELE MAC (telefon/tablet — OUI'de kaydı yoktur)")
    print(f"  üretici : {btcore.oui_of(mac) or '(veritabanında yok)'}")
    print(f"  kaynak  : {btcore.oui_kaynak(mac) or '—'}")
    print()
    return 0


def main(argv: list[str]) -> int:
    if "--guncelle" in argv:
        return guncelle()
    if "--ara" in argv:
        i = argv.index("--ara")
        if i + 1 >= len(argv):
            print("  kullanım: --ara AA:BB:CC")
            return 2
        return ara(argv[i + 1])
    return durum()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
