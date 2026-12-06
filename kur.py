#!/usr/bin/env python3
"""kur — BT Konsol'u yeni bir Windows makinesine kur.

Ne yapar
--------
1. Python sürümünü kontrol eder (3.10+).
2. Bu klasörde .v sanal ortamı yoksa oluşturur.
3. Bağımlılıkları kurar: bleak + cryptography (winrt paketleri bleak ile gelir).
4. Bluetooth adaptörünü kontrol eder.
5. İsteğe bağlı masaüstü kısayolu oluşturur.

Hiçbir şey yönetici hakkı istemez. Hiçbir yere gizli dosya yazmaz.

Kullanım
--------
    python kur.py              normal kurulum
    python kur.py --kontrol    sadece ortamı denetle, hiçbir şey kurma
    python kur.py --kisayol    masaüstüne kısayol da ekle
    python kur.py --venv-yeni  var olan .v'yi sil ve baştan kur
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

# Cikti kodlamasi: Turkce Windows'ta varsayilan cp1254 olur ve blok/simge
# karakterleri UnicodeEncodeError verir. Her zaman UTF-8'e sabitle.
for _akis in (sys.stdout, sys.stderr):
    try:
        _akis.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

BURASI = os.path.dirname(os.path.abspath(__file__))
VENV = os.path.join(BURASI, ".v")
VENV_PY = os.path.join(VENV, "Scripts", "python.exe")
GEREKLI = ["bleak>=3.0", "cryptography>=41"]
MIN_PY = (3, 10)

_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def bas(s=""):
    print(s, flush=True)


def ok(s):
    print(f"  [OK]   {s}", flush=True)


def uyar(s):
    print(f"  [UYARI] {s}", flush=True)


def hata(s):
    print(f"  [HATA]  {s}", flush=True)


# ---------------------------------------------------------------------------
# Kontroller
# ---------------------------------------------------------------------------

def python_kontrol() -> bool:
    v = sys.version_info
    bas(f"  Python {v.major}.{v.minor}.{v.micro}  ({sys.executable})")
    if (v.major, v.minor) < MIN_PY:
        hata(f"Python {MIN_PY[0]}.{MIN_PY[1]}+ gerekli. "
             f"https://python.org/downloads adresinden kur "
             f"(kurulumda 'Add python.exe to PATH' işaretle).")
        return False
    ok("sürüm yeterli")
    return True


def venv_kontrol() -> bool:
    if os.path.exists(VENV_PY):
        ok(f"sanal ortam var: {VENV}")
        return True
    uyar("sanal ortam yok (.v)")
    return False


def paket_kontrol(py: str) -> dict:
    """Kurulu paketleri ve sürümlerini döndür."""
    try:
        r = subprocess.run([py, "-m", "pip", "list", "--format=freeze"],
                           capture_output=True, text=True, timeout=120,
                           creationflags=_NO_WIN)
    except (OSError, subprocess.SubprocessError) as e:
        return {"_hata": str(e)}
    d = {}
    for satir in (r.stdout or "").splitlines():
        if "==" in satir:
            ad, _, sv = satir.partition("==")
            d[ad.strip().lower()] = sv.strip()
    return d


def bt_kontrol(py: str) -> bool:
    """BLE tarama gerçekten çalışıyor mu? Adaptör + WinRT yığını testi."""
    kod = (
        "import asyncio\n"
        "from bleak import BleakScanner\n"
        "async def g():\n"
        "    d = await BleakScanner.discover(timeout=6)\n"
        "    print(len(d))\n"
        "asyncio.run(g())\n"
    )
    try:
        r = subprocess.run([py, "-c", kod], capture_output=True, text=True,
                           timeout=60, creationflags=_NO_WIN)
    except (OSError, subprocess.SubprocessError) as e:
        hata(f"tarama çalıştırılamadı: {e}")
        return False
    if r.returncode != 0:
        hata("BLE taraması başarısız:")
        for satir in (r.stderr or "").strip().splitlines()[-4:]:
            bas(f"         {satir}")
        bas("         → Bluetooth kapalı olabilir ya da adaptör yok.")
        return False
    n = (r.stdout or "0").strip().splitlines()[-1]
    if n.isdigit() and int(n) > 0:
        ok(f"BLE çalışıyor — {n} cihaz görüldü")
        return True
    uyar("BLE çalışıyor ama 6 sn'de cihaz görülmedi (ortamda kimse olmayabilir)")
    return True


def adaptor_adi(py: str) -> str:
    kod = ("import sys; sys.path.insert(0, r'%s')\n"
           "import btcore\n"
           "st, ad = btcore.adaptor_durumu(taze=True)\n"
           "print(f'{st}|{ad}')\n") % BURASI
    try:
        r = subprocess.run([py, "-c", kod], capture_output=True, text=True,
                           timeout=60, creationflags=_NO_WIN)
        return (r.stdout or "").strip().splitlines()[-1] if r.stdout else ""
    except (OSError, subprocess.SubprocessError):
        return ""


# ---------------------------------------------------------------------------
# Kurulum
# ---------------------------------------------------------------------------

def venv_olustur() -> bool:
    if os.path.exists(VENV):
        uyar("var olan .v siliniyor")
        shutil.rmtree(VENV, ignore_errors=True)
    bas("  sanal ortam oluşturuluyor…")
    try:
        r = subprocess.run([sys.executable, "-m", "venv", VENV],
                           capture_output=True, text=True, timeout=300,
                           creationflags=_NO_WIN)
    except (OSError, subprocess.SubprocessError) as e:
        hata(f"venv oluşturulamadı: {e}")
        return False
    if not os.path.exists(VENV_PY):
        hata("venv oluşmadı:")
        for satir in (r.stderr or "").strip().splitlines()[-4:]:
            bas(f"         {satir}")
        return False
    ok("oluşturuldu")
    return True


def paket_kur() -> bool:
    bas("  bağımlılıklar kuruluyor (internet gerekir)…")
    try:
        subprocess.run([VENV_PY, "-m", "pip", "install", "--upgrade", "pip", "-q"],
                       capture_output=True, text=True, timeout=300,
                       creationflags=_NO_WIN)
        r = subprocess.run([VENV_PY, "-m", "pip", "install", "-q", *GEREKLI],
                           capture_output=True, text=True, timeout=600,
                           creationflags=_NO_WIN)
    except (OSError, subprocess.SubprocessError) as e:
        hata(f"pip çalıştırılamadı: {e}")
        return False
    if r.returncode != 0:
        hata("kurulum başarısız:")
        for satir in (r.stderr or "").strip().splitlines()[-6:]:
            bas(f"         {satir}")
        return False
    d = paket_kontrol(VENV_PY)
    for ad in ("bleak", "cryptography"):
        bas(f"  {ad:<14} {d.get(ad, '?')}")
    for ad in sorted(d):
        if ad.startswith("winrt-"):
            bas(f"  {ad:<14} {d[ad]}")
    return "bleak" in d and "cryptography" in d


def kisayol_olustur() -> bool:
    """Masaüstüne BT Konsol.cmd kısayolu yaz."""
    masa = os.path.join(os.path.expanduser("~"), "Desktop")
    if not os.path.isdir(masa):
        masa = os.path.join(os.path.expanduser("~"), "Masaüstü")
    if not os.path.isdir(masa):
        uyar("masaüstü bulunamadı, kısayol atlandı")
        return False
    hedef = os.path.join(masa, "BT Konsol.cmd")
    icerik = ("@echo off\r\n"
              "title BT Konsol\r\n"
              "chcp 65001 >nul\r\n"
              f'cd /d "{BURASI}"\r\n'
              '".v\\Scripts\\python.exe" btmenu.py\r\n'
              "if errorlevel 1 pause\r\n")
    try:
        with open(hedef, "w", encoding="utf-8", newline="") as f:
            f.write(icerik)
    except OSError as e:
        uyar(f"kısayol yazılamadı: {e}")
        return False
    ok(f"kısayol: {hedef}")
    return True


# ---------------------------------------------------------------------------
# Girdi
# ---------------------------------------------------------------------------

def main(argv: list[str]) -> int:
    kontrol_modu = "--kontrol" in argv or "-k" in argv
    bas()
    bas("  BT Konsol — kurulum denetimi" if kontrol_modu else "  BT Konsol — kurulum")
    bas("  " + "─" * 58)
    bas()

    if not python_kontrol():
        return 1

    venv_var = venv_kontrol()
    py = VENV_PY if venv_var else sys.executable

    if venv_var:
        d = paket_kontrol(py)
        if "_hata" in d:
            uyar(f"pip list çalışmadı: {d['_hata']}")
        else:
            eksik = [a for a in ("bleak", "cryptography") if a not in d]
            if eksik:
                uyar(f"eksik paket: {', '.join(eksik)}")
            else:
                ok(f"bleak {d['bleak']} · cryptography {d['cryptography']}")

    ad = adaptor_adi(py)
    if ad:
        st, _, isim = ad.partition("|")
        if st == "On":
            ok(f"adaptör açık — {isim}")
        elif st == "Off":
            uyar(f"adaptör KAPALI — {isim} (menüden [3] ile açılabilir)")
        else:
            uyar(f"adaptör durumu okunamadı ({st}) — {isim}")

    if kontrol_modu:
        bas()
        bas("  denetim bitti. Kurmak için: python kur.py")
        return 0

    bas()
    if not venv_var or "--venv-yeni" in argv:
        if not venv_olustur():
            return 1
    if not paket_kur():
        return 1

    bas()
    bt_kontrol(VENV_PY)

    if "--kisayol" in argv:
        kisayol_olustur()

    bas()
    bas("  " + "─" * 58)
    bas("  Kurulum tamam. Başlatmak için:")
    bas(f"    btmenu.cmd            (menü)")
    bas(f"    btcli.cmd tara        (komut satırı)")
    bas()
    bas("  Not: TV ayarları bu eve ait varsayılanlarla gelir.")
    bas("       Başka bir ağda: btcli.cmd ayar tv_ip <IP>")
    bas()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
