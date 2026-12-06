#!/usr/bin/env python3
"""Xiaomi/Miaomiaoce BLE termometre toplayici + uyari motoru.

--topla : iki cihazi oku, CSV'ye yaz
--uyari : son duruma bak, sadece sorun varsa stdout'a yaz (bos = Telegram'a gitmez)
"""
import argparse
import asyncio
import csv
import json
import os
import struct
import sys
from datetime import datetime, timezone, timedelta

# Windows konsolu/boru cp1254 oldugunda emoji yazimi UnicodeEncodeError veriyor.
# Bu betik cron tarafindan yakalandigi icin cikti her zaman UTF-8 olmali.
for _ak in (sys.stdout, sys.stderr):
    try:
        _ak.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BASE = os.path.expandvars(r"%LOCALAPPDATA%\hermes")
CSV_PATH = os.path.join(BASE, "telemetry", "ortam.csv")
AYAR_PATH = os.path.join(BASE, "telemetry", "ortam-ayar.json")
DURUM_PATH = os.path.join(BASE, "cron", "ortam-watch", "durum.json")

CHAR = "ebe0ccc1-7a0a-4b0c-8a1a-6ff2997da3a6"
KOLONLAR = ["zaman", "cihaz", "sicaklik", "nem", "pil_mv"]

# esikler
NEM_YUKSEK = 70
NEM_DUSUK = 30
SICAK_YUKSEK = 30.0
SICAK_DUSUK = 12.0
PIL_ZAYIF_MV = 2500
SINYAL_YOK_DK = 90
TEKRAR_SAAT = 6

VARSAYILAN_AYAR = {
    "cihazlar": {
        "11:22:33:44:55:02": {"ad": "Sensor-1", "oda": "?"},
        "11:22:33:44:55:03": {"ad": "Sensor-2", "oda": "?"},
    }
}


def simdi():
    return datetime.now(timezone(timedelta(hours=3)))


def ayar_oku():
    if not os.path.exists(AYAR_PATH):
        os.makedirs(os.path.dirname(AYAR_PATH), exist_ok=True)
        with open(AYAR_PATH, "w", encoding="utf-8") as f:
            json.dump(VARSAYILAN_AYAR, f, ensure_ascii=False, indent=2)
        return VARSAYILAN_AYAR
    with open(AYAR_PATH, encoding="utf-8") as f:
        return json.load(f)


def durum_oku():
    if not os.path.exists(DURUM_PATH):
        return {}
    try:
        with open(DURUM_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def durum_yaz(d):
    os.makedirs(os.path.dirname(DURUM_PATH), exist_ok=True)
    with open(DURUM_PATH, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)


def csv_yaz(satirlar):
    os.makedirs(os.path.dirname(CSV_PATH), exist_ok=True)
    yeni = not os.path.exists(CSV_PATH)
    with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if yeni:
            w.writerow(KOLONLAR)
        for r in satirlar:
            w.writerow([r[k] for k in KOLONLAR])


def csv_oku():
    if not os.path.exists(CSV_PATH):
        return []
    with open(CSV_PATH, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def coz(b):
    if len(b) < 5:
        return None
    return struct.unpack("<h", b[0:2])[0] / 100.0, b[2], struct.unpack("<h", b[3:5])[0]


def kisa(addr):
    return addr.replace(":", "")[-4:]


async def topla():
    from bleak import BleakScanner, BleakClient

    ayar = ayar_oku()
    hedefler = {k.upper(): v for k, v in ayar["cihazlar"].items()}

    # cihaz nesnelerini topla; bulunamayanlar icin tekrar tara
    bulunan = {}
    for tur, sure in enumerate((12, 16, 16), start=1):
        eksik = [a for a in hedefler if a not in bulunan]
        if not eksik:
            break
        devs = await BleakScanner.discover(timeout=sure, return_adv=True)
        for a, (d, _adv) in devs.items():
            if a.upper() in hedefler:
                bulunan[a.upper()] = d
        if tur < 3:
            print(f"[tarama {tur}] eksik: {[kisa(a) for a in eksik]}")

    satirlar = []
    for addr, meta in hedefler.items():
        dev = bulunan.get(addr)
        if dev is None:
            print(f"[yok] {meta['ad']} ({kisa(addr)}) taramada gorunmedi")
            continue
        for deneme in (1, 2):
            try:
                async with BleakClient(dev, timeout=25) as c:
                    v = bytes(await c.read_gatt_char(CHAR))
                sonuc = coz(v)
                if not sonuc:
                    raise ValueError(f"kisa veri {v.hex()}")
                t, h, mv = sonuc
                satirlar.append({
                    "zaman": simdi().strftime("%Y-%m-%d %H:%M:%S"),
                    "cihaz": meta["ad"],
                    "sicaklik": f"{t:.2f}",
                    "nem": h,
                    "pil_mv": mv,
                })
                print(f"[ok] {meta['ad']} ({kisa(addr)}): {t:.2f} C, %{h}, {mv} mV")
                break
            except (Exception, asyncio.CancelledError) as e:
                # CancelledError, Exception'in alt sinifi DEGIL (BaseException).
                # Windows WinRT, GATT servis listesini iptal ettiginde bunu firlatir
                # (cihaz uykuya girdi/menzil disi). Tek cihaz yuzunden tum
                # toplama olmesin diye burada yakalaniyor.
                if deneme == 2:
                    print(f"[hata] {meta['ad']} ({kisa(addr)}): {type(e).__name__}: {e}")
                else:
                    await asyncio.sleep(2)

    if satirlar:
        csv_yaz(satirlar)

    d = durum_oku()
    d.setdefault("son_gorulme", {})
    for s in satirlar:
        d["son_gorulme"][s["cihaz"]] = s["zaman"]
    d["son_toplama"] = simdi().strftime("%Y-%m-%d %H:%M:%S")
    durum_yaz(d)
    return satirlar


def uyari():
    ayar = ayar_oku()
    d = durum_oku()

    # Toplayici kendisi uzun suredir calismadiysa (makine kapali/uykuda) tek tek
    # sensorler icin "veri yok" demek yanlis alarm: her sey bayat, suc sensorun degil.
    sg_top = d.get("son_toplama")
    if sg_top:
        try:
            t0 = datetime.strptime(sg_top, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=3)))
            if (simdi() - t0).total_seconds() / 60 > SINYAL_YOK_DK:
                return
        except Exception:
            pass

    def tekrar(anahtar):
        """True -> bu uyari son TEKRAR_SAAT icinde gonderilmedi."""
        gecmis = d.setdefault("uyarilar", {})
        onceki = gecmis.get(anahtar)
        simdi_s = simdi()
        if onceki:
            try:
                t = datetime.strptime(onceki, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=3)))
                if (simdi_s - t).total_seconds() < TEKRAR_SAAT * 3600:
                    return False
            except Exception:
                pass
        gecmis[anahtar] = simdi_s.strftime("%Y-%m-%d %H:%M:%S")
        return True

    satirlar = csv_oku()
    if not satirlar:
        if tekrar("genel:veri-yok"):
            print("Ortam sensörü: hiç veri yok. Toplayıcı çalışmamış olabilir.")
        durum_yaz(d)
        return

    son = {}
    for r in satirlar:
        son[r["cihaz"]] = r

    mesajlar = []

    for addr, meta in ayar["cihazlar"].items():
        ad = meta["ad"]
        oda = meta.get("oda", "?")
        etiket = oda if oda and oda != "?" else ad
        r = son.get(ad)

        if r is None:
            if tekrar(f"{ad}:veri-yok"):
                mesajlar.append(f"⚪ {etiket}: hic okunamadi")
            continue

        try:
            t = float(r["sicaklik"])
            h = int(r["nem"])
            mv = int(r["pil_mv"])
        except Exception:
            continue

        if h >= NEM_YUKSEK and tekrar(f"{ad}:nem-yuksek"):
            mesajlar.append(f"💧 {etiket}: nem %{h} — küf riski, havalandır")
        if h <= NEM_DUSUK and tekrar(f"{ad}:nem-dusuk"):
            mesajlar.append(f"🌵 {etiket}: nem %{h} — çok kuru")
        if t >= SICAK_YUKSEK and tekrar(f"{ad}:sicak"):
            mesajlar.append(f"🔥 {etiket}: {t:.1f}°C — sıcak")
        if t <= SICAK_DUSUK and tekrar(f"{ad}:soguk"):
            mesajlar.append(f"❄️ {etiket}: {t:.1f}°C — soğuk")
        if mv < PIL_ZAYIF_MV and tekrar(f"{ad}:pil"):
            mesajlar.append(f"🔋 {etiket}: pil {mv} mV — yakında değiştir")

        # sinyal tazeligi
        sg = d.get("son_gorulme", {}).get(ad)
        if sg:
            try:
                t0 = datetime.strptime(sg, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=3)))
                dk = (simdi() - t0).total_seconds() / 60
                if dk > SINYAL_YOK_DK and tekrar(f"{ad}:sinyal"):
                    mesajlar.append(f"📡 {etiket}: {int(dk)} dakikadır veri yok (pil/sinyal?)")
            except Exception:
                pass

    durum_yaz(d)

    if mesajlar:
        print("Ortam sensörleri:")
        for m in mesajlar:
            print("  " + m)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--topla", action="store_true")
    p.add_argument("--uyari", action="store_true")
    p.add_argument("--durum", action="store_true")
    p.add_argument("--calis", action="store_true", help="topla + uyari (cron icin)")
    a = p.parse_args()

    if a.calis:
        import contextlib
        import io as _io
        try:
            with contextlib.redirect_stdout(_io.StringIO()):
                asyncio.run(topla())
        except (Exception, asyncio.CancelledError) as e:
            d = durum_oku()
            anahtar = "genel:ble-hata"
            simdi_s = simdi()
            gecmis = d.setdefault("uyarilar", {})
            onceki = gecmis.get(anahtar)
            gonder = True
            if onceki:
                try:
                    t = datetime.strptime(onceki, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=3)))
                    gonder = (simdi_s - t).total_seconds() >= TEKRAR_SAAT * 3600
                except Exception:
                    pass
            if gonder:
                gecmis[anahtar] = simdi_s.strftime("%Y-%m-%d %H:%M:%S")
                durum_yaz(d)
                print(f"⚠️ Ortam sensörü okunamadı: {type(e).__name__}: {e}")
                print("Bluetooth kapalı olabilir.")
        uyari()
    elif a.topla:
        asyncio.run(topla())
    elif a.uyari:
        uyari()
    elif a.durum:
        rows = csv_oku()
        if not rows:
            print("veri yok")
        else:
            son = {}
            for r in rows:
                son[r["cihaz"]] = r
            oda_harita = {m["ad"]: m.get("oda", "?") for m in ayar_oku()["cihazlar"].values()}
            for ad, r in sorted(son.items()):
                etiket = oda_harita.get(ad, ad)
                etiket = etiket if etiket and etiket != "?" else ad
                print(f"{etiket:14s} {r['sicaklik']:>6} C  %{r['nem']:<3} {r['pil_mv']} mV   ({r['zaman']})")
    else:
        asyncio.run(topla())
