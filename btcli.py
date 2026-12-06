#!/usr/bin/env python3
"""btcli — BT Konsol'un komut satırı arayüzü.

Cron'a, zamanlanmış göreve, betiklere bağlanabilir. Ekran süsü basmaz,
makine okunabilir çıktı verir.

  btcli.py tara                      cihazları listele
  btcli.py tara --json               JSON (pipe için)
  btcli.py tara --csv c.csv          CSV dosyasına yaz
  btcli.py tara --sure 10 --min-rssi -75 --bilinen
  btcli.py tara --takma --pil        isim ve pil bilgisini tamamla

  btcli.py izle --sure 15            varlık değişimini bildir (sessiz izleme)
  btcli.py izle --dongu 60           sürekli, her turda sadece değişimi bas

  btcli.py cihazlar                  Windows'un bildiği cihazlar
  btcli.py adlandir <mac> <ad>
  btcli.py gizle <mac> [--geri-al]
  btcli.py ayar                      mevcut ayarlar
  btcli.py ayar tarama_suresi 25

  btcli.py pil <mac>
  btcli.py sinyal <mac> --sure 15    canlı RSSI sparkline
  btcli.py adaptor                   adaptör durumu / aç

  btcli.py tv                        durum
  btcli.py tv ac | kapat | tus KOD
"""
from __future__ import annotations

import argparse
import os
import json
import sys

# Cikti kodlamasi: Turkce Windows'ta varsayilan cp1254 olur ve blok/simge
# karakterleri UnicodeEncodeError verir. Her zaman UTF-8'e sabitle.
for _akis in (sys.stdout, sys.stderr):
    try:
        _akis.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import btcore


def _yaz(*a):
    print(*a, flush=True)


def _tablo(cihazlar: list[btcore.Cihaz], ayar: btcore.Ayarlar) -> str:
    if not cihazlar:
        return "  cihaz bulunamadı"
    satirlar = [f"  {'#':>2}  {'CİHAZ':<28}  {'MAC':<17}  {'SİNYAL':<6} {'dBm':>4}  "
                f"{'MESAFE':>8}  TÜR"]
    for i, c in enumerate(cihazlar, 1):
        yildiz = "*" if c.eslesmis or c.takma else " "
        pil = f" {c.pil}%" if c.pil is not None else ""
        satirlar.append(
            f"  {i:>2}{yildiz} {c.etiket[:28]:<28}  {c.mac:<17}  "
            f"{btcore.sinyal_bar(c.rssi):<6} {c.rssi or 0:>4}  "
            f"{btcore.mesafe(c.rssi):>8}  {btcore.TIP_ADI.get(c.tip, c.tip)}{pil}")
    return "\n".join(satirlar)


# ---------------------------------------------------------------------------
# tara
# ---------------------------------------------------------------------------

def cmd_tara(a) -> int:
    ayar = btcore.Ayarlar()
    if a.sure:
        ayar.veri["tarama_suresi"] = a.sure
    if a.min_rssi is not None:
        ayar.veri["min_rssi"] = a.min_rssi
    if a.bilinen:
        ayar.veri["sadece_bilinen"] = True

    son = {"n": 0}
    canli = sys.stderr.isatty()

    def ilerleme(n, kalan):
        if not canli:
            return
        son["n"] = n
        sys.stderr.write(f"\r  taranıyor… {n} cihaz · {kalan:4.0f}s ")
        sys.stderr.flush()

    cihazlar = btcore.tara(ayarlar=ayar, ilerleme=ilerleme)
    if canli:
        sys.stderr.write("\r" + " " * 46 + "\r")
        sys.stderr.flush()

    if a.takma:
        eksik = [c for c in cihazlar if not c.ad][: a.takma_limit]
        for i, c in enumerate(eksik, 1):
            print(f"\r  ad okunuyor {i}/{len(eksik)}  {c.mac}", end="", file=sys.stderr, flush=True)
            ad = btcore.ad_oku(c.mac, c.dev)
            if ad:
                c.ad = ad
                c.tip = c.tip or btcore.tip_tahmin(c.mac, ad, c.adv)
        if eksik:
            print(file=sys.stderr)

    if a.pil:
        # Pil servisi yalnızca sensör/tartı/saat gibi cihazlarda olur.
        # TV ve bilinmeyen cihazlara bağlanmak 20 sn boşa beklemektir.
        # tip_tahmin() su degerleri dondurur: tv, scale, sensor, audio,
        # phone, wearable, robot, pc veya "".
        ADAY_TIP = {"sensor", "scale", "wearable", "robot", "audio"}
        aday = [c for c in cihazlar if (c.tip or "").lower() in ADAY_TIP]
        aday = aday[: a.pil_limit]
        if aday:
            print(f"  pil okunacak {len(aday)} cihaz (her biri ~10-20 sn)",
                  file=sys.stderr, flush=True)
        for i, c in enumerate(aday, 1):
            print(f"\r  pil {i}/{len(aday)}  {c.etiket[:24]:<24}", end="",
                  file=sys.stderr, flush=True)
            c.pil = btcore.pil_oku(c.mac, c.dev)
        if aday:
            print(file=sys.stderr)

    if ayar.al("gecmis_yaz"):
        btcore.gecmise_ekle(cihazlar)

    if a.csv:
        n = btcore.csv_yaz(cihazlar, a.csv)
        _yaz(f"  {n} cihaz → {a.csv}")
        return 0
    if a.json:
        yol = None if a.json in (True, "1", "-") else a.json
        metin = btcore.json_yaz(cihazlar, yol)
        if yol:
            _yaz(f"  {len(cihazlar)} cihaz → {yol}")
        else:
            _yaz(metin)
        return 0

    _yaz(_tablo(cihazlar, ayar))
    _yaz()
    _yaz(f"  {btcore.ozet_satiri(cihazlar)}   (* = tanıdık)")
    gizli = getattr(btcore.tara, "son_gizli", 0)
    if gizli:
        _yaz(f"  {gizli} cihaz listeden gizli — görmek için: btcli.cmd gizle <MAC> --geri-al")
    return 0


# ---------------------------------------------------------------------------
# izle
# ---------------------------------------------------------------------------

def cmd_izle(a) -> int:
    """Varlık değişimi. İlk turda sadece bilinen durumla karşılaştırır."""
    ayar = btcore.Ayarlar()
    sure = a.sure or ayar.al("tarama_suresi", 20)
    esik = ayar.al("varlik_esigi_sn")
    gecmis_var = os.path.exists(btcore.DURUM_YOLU)
    ilk = True
    try:
        while True:
            cihazlar = btcore.tara(sure=sure, ayarlar=ayar)
            r = btcore.varlik_guncelle(cihazlar, ayar)
            satirlar = [f"  + {ad}  ({mac})" for mac, ad in r["gelen"]]
            satirlar += [f"  - {ad}  ({mac})" for mac, ad in r["giden"]]

            if ilk:
                _yaz(f"  izleme başladı · {r['gorunen']} cihaz görünür · "
                     f"eşik {esik}s")
                ilk = False
                if not gecmis_var:          # soğuk başlangıç: herkes "yeni"
                    satirlar = []
            if satirlar:
                _yaz(f"  [{time.strftime('%H:%M:%S')}]")
                _yaz("\n".join(satirlar))
            if not a.dongu:
                break
            time.sleep(max(5.0, a.dongu - sure))
    except KeyboardInterrupt:
        _yaz("\n  durduruldu")
    return 0


# ---------------------------------------------------------------------------
# diğer
# ---------------------------------------------------------------------------

def cmd_cihazlar(a) -> int:
    kayitlar = btcore.bthport_kayitlari()
    anahtarlar = btcore.bagli_anahtarlar()
    if not kayitlar:
        _yaz("  kayıtlı cihaz yok")
        return 0
    _yaz(f"  {'MAC':<17}  {'AD':<28}  {'TÜR':<12}  ANAHTAR")
    for mac, k in sorted(kayitlar.items()):
        ad = k.get("ad") or "(isimsiz)"
        tur = k.get("tur") or k.get("uretici") or btcore.oui_of(mac) or "—"
        anah = "var" if mac in anahtarlar else "—"
        _yaz(f"  {mac:<17}  {ad[:28]:<28}  {tur[:12]:<12}  {anah}")
    _yaz()
    _yaz(f"  {len(kayitlar)} cihaz · {len(anahtarlar)} LE anahtarı")
    return 0


def cmd_adlandir(a) -> int:
    mac = btcore.mac_norm(a.mac)
    if not mac:
        _yaz("  geçersiz MAC")
        return 2
    ayar = btcore.Ayarlar()
    if ayar.takma_ayarla(mac, a.ad):
        _yaz(f"  {mac} → {a.ad}" if a.ad else f"  {mac} takma adı silindi")
        return 0
    _yaz("  kaydedilemedi")
    return 1


def cmd_gizle(a) -> int:
    mac = btcore.mac_norm(a.mac)
    if not mac:
        _yaz("  geçersiz MAC")
        return 2
    ayar = btcore.Ayarlar()
    ayar.gizle(mac, not a.geri_al)
    _yaz(f"  {mac} {'gösterilecek' if a.geri_al else 'gizlendi'}")
    return 0


def cmd_ayar(a) -> int:
    ayar = btcore.Ayarlar()
    if a.anahtar is None:
        for k, v in sorted(ayar.veri.items()):
            _yaz(f"  {k:<20} {v}")
        _yaz(f"\n  dosya: {ayar.yol}")
        return 0
    if a.deger is None:
        _yaz(f"  {a.anahtar} = {ayar.al(a.anahtar)}")
        return 0
    deger = a.deger
    for donustur in (int, float):
        try:
            deger = donustur(deger)
            break
        except ValueError:
            continue
    if isinstance(deger, str):
        if deger.lower() in ("true", "evet", "1"):
            deger = True
        elif deger.lower() in ("false", "hayir", "0"):
            deger = False
    ayar.ayarla(a.anahtar, deger)
    _yaz(f"  {a.anahtar} = {deger}")
    return 0


def cmd_pil(a) -> int:
    mac = btcore.mac_norm(a.mac)
    if not mac:
        _yaz("  geçersiz MAC")
        return 2
    _yaz("  aranıyor…")
    p = btcore.pil_oku(mac)
    if p is None:
        _yaz("  pil okunamadı (cihaz uykuda veya batarya servisi yok)")
        return 1
    _yaz(f"  {mac} pil: {p}%")
    return 0


def cmd_sinyal(a) -> int:
    """Tek tarayıcıyla canlı RSSI. Cihaz aralıklı yayın yapar; sessizce beklemez."""
    import asyncio
    from bleak import BleakScanner

    mac = btcore.mac_norm(a.mac)
    if not mac:
        _yaz("  geçersiz MAC")
        return 2
    ayar = btcore.Ayarlar()
    sure = a.sure or ayar.al("sinyal_izleme_suresi", 30)
    gecmis: list[float] = []

    def cb(d, adv):
        if btcore.mac_norm(d.address or "") == mac and adv.rssi is not None:
            gecmis.append(adv.rssi)
            if not getattr(a, 'json', False):
                print(f"\r  {btcore.sparkline(gecmis[-50:]):<50} {adv.rssi:>4} dBm",
                      end="", flush=True)

    async def kos():
        sc = BleakScanner(detection_callback=cb)
        await sc.start()
        try:
            await asyncio.sleep(sure)
        finally:
            try:
                await sc.stop()
            except Exception:
                pass

    if getattr(a, "json", False):
        print(f"  {mac} · {sure}s dinleniyor", file=sys.stderr, flush=True)
    else:
        _yaz(f"  {mac} · {sure}s dinleniyor")
    try:
        asyncio.run(kos())
    except KeyboardInterrupt:
        pass
    if not getattr(a, 'json', False):
        print()

    sonuc = {
        "mac": mac, "sure": sure, "ornek": len(gecmis),
        "min": min(gecmis) if gecmis else None,
        "maks": max(gecmis) if gecmis else None,
        "ort": round(sum(gecmis) / len(gecmis), 1) if gecmis else None,
    }
    if getattr(a, 'json', False):
        _yaz(json.dumps(sonuc, ensure_ascii=False))
        return 0 if gecmis else 1
    if not gecmis:
        _yaz(f"  bu sürede yayın yakalanmadı (sensörler aralıklı yayın yapar) — "
             f"süreyi artır: --sure 60")
        return 1
    _yaz(f"  {len(gecmis)} paket · min {min(gecmis)} · maks {max(gecmis)} · "
         f"ort {sum(gecmis)/len(gecmis):.0f} dBm")
    return 0

def cmd_adaptor(a) -> int:
    st, ad = btcore.adaptor_durumu()
    _yaz(f"  durum : {st}")
    _yaz(f"  adaptör: {ad}")
    if st != "On" and a.ac:
        _yaz("  açılıyor…")
        ok = btcore.adaptor_ac()
        st, ad = btcore.adaptor_durumu()
        _yaz(f"  sonuç : {st} ({ad})")
        return 0 if st == "On" else 1
    return 0


def cmd_tv(a) -> int:
    import bttv
    if a.alt == "ac":
        return 0 if bttv.ac() else 1
    if a.alt == "kapat":
        return 0 if bttv.kapat() else 1
    if a.alt == "tus":
        return 0 if bttv.tus_gonder(a.kod, a.tekrar) else 1
    d = bttv.durum()
    _yaz(f"  IP    : {d['ip']}")
    _yaz(f"  Durum : {'açık' if d['acik'] else 'kapalı/uykuda'}")
    _yaz(f"  Token : {'var' if d['token'] else 'yok — bttv.py pair'}")
    return 0


# ---------------------------------------------------------------------------
# argparse
# ---------------------------------------------------------------------------

def kur() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="btcli", description="BT Konsol komut satırı",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    alt = p.add_subparsers(dest="cmd")

    t = alt.add_parser("tara", help="cihazları tara")
    t.add_argument("--sure", type=float)
    t.add_argument("--min-rssi", type=int, dest="min_rssi")
    t.add_argument("--bilinen", action="store_true", help="sadece tanıdık cihazlar")
    t.add_argument("--takma", action="store_true", help="isimsizlere GATT adı sor")
    t.add_argument("--pil", action="store_true", help="pil seviyesini oku")
    t.add_argument("--pil-limit", type=int, default=4,
                   help="pilin okunacağı en fazla cihaz (varsayılan 4)")
    t.add_argument("--takma-limit", type=int, default=4,
                   help="adı sorulacak en fazla cihaz (varsayılan 4)")
    t.add_argument("--json", nargs="?", const=True, metavar="DOSYA")
    t.add_argument("--csv", metavar="DOSYA")

    i = alt.add_parser("izle", help="varlık değişimini bildir")
    i.add_argument("--sure", type=float, help="tur başına tarama süresi")
    i.add_argument("--dongu", type=float, help="turlar arası bekleme (sn), 0=yok")

    alt.add_parser("cihazlar", help="Windows'un bildiği cihazlar")

    ad = alt.add_parser("adlandir", help="takma ad ver")
    ad.add_argument("mac")
    ad.add_argument("ad", nargs="?", default="")

    g = alt.add_parser("gizle", help="cihazı listeden gizle")
    g.add_argument("mac")
    g.add_argument("--geri-al", action="store_true", dest="geri_al")

    ay = alt.add_parser("ayar", help="ayarları göster/değiştir")
    ay.add_argument("anahtar", nargs="?")
    ay.add_argument("deger", nargs="?")

    pl = alt.add_parser("pil", help="pil seviyesi")
    pl.add_argument("mac")

    sg = alt.add_parser("sinyal", help="canlı RSSI grafiği")
    sg.add_argument("mac")
    sg.add_argument("--sure", type=float)
    sg.add_argument("--json", action="store_true", help="JSON çıktı")

    ap = alt.add_parser("adaptor", help="adaptör durumu")
    ap.add_argument("--ac", action="store_true", help="kapalıysa açmayı dene")

    tv = alt.add_parser("tv", help="TV kontrolü")
    tv.add_argument("alt", nargs="?", default="durum",
                    choices=["durum", "ac", "kapat", "tus"])
    tv.add_argument("kod", nargs="?", default="")
    tv.add_argument("--tekrar", type=int, default=1)

    return p


def main(argv=None) -> int:
    a = kur().parse_args(argv)
    if not a.cmd:
        kur().print_help()
        return 0
    return {
        "tara": cmd_tara, "izle": cmd_izle, "cihazlar": cmd_cihazlar,
        "adlandir": cmd_adlandir, "gizle": cmd_gizle, "ayar": cmd_ayar,
        "pil": cmd_pil, "sinyal": cmd_sinyal, "adaptor": cmd_adaptor,
        "tv": cmd_tv,
    }[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
