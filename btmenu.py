#!/usr/bin/env python3
"""BT KONSOL — Bluetooth adaptör kontrolü, tarama, cihaz işlemleri, şifreleme.

Çalıştır: BT Konsol.cmd  (veya .v\\Scripts\\python.exe btmenu.py)

Katmanlar
---------
btcore.py   çekirdek: tarama, ayarlar, isim çözümleme, WOL
btcrypto.py şifreleme analizi, eşleştirme, MiBeacon çözümleme
bttv.py     Samsung TV kumandası (8002 kanalı)
btcli.py    komut satırı (cron/otomasyon)
btmenu.py   bu dosya — etkileşimli menü
"""
from __future__ import annotations

import asyncio
import ctypes
import struct
import sys
from datetime import datetime
import time

import btcore
import btcrypto

# ----------------------------------------------------------------------------
# Konsol hazırlığı
# ----------------------------------------------------------------------------

def _vt() -> bool:
    try:
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if not k.GetConsoleMode(h, ctypes.byref(mode)):
            return False
        return bool(k.SetConsoleMode(h, mode.value | 0x0004))
    except Exception:
        return False


_HAS_VT = _vt()
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


class C:
    R = "\033[0m"; B = "\033[1m"; D = "\033[2m"
    GR = "\033[92m"; YL = "\033[93m"; RD = "\033[91m"
    CY = "\033[96m"; BL = "\033[94m"; MG = "\033[95m"; WH = "\033[97m"

    @classmethod
    def off(cls):
        cls.R = cls.B = cls.D = cls.GR = cls.YL = cls.RD = ""
        cls.CY = cls.BL = cls.MG = cls.WH = ""


if not _HAS_VT:
    C.off()


def w(*a, **k):
    print(*a, **k, flush=True)


def hline(ch="─", n=78, col=None):
    w((col or C.D) + ch * n + C.R)


def title(txt):
    w()
    w(f"{C.B}{C.CY}  {txt}{C.R}")


_BOSLUK = " ⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def _spin(yazi: str):
    """Kısa animasyonlu bekleme — yalnızca gerçek terminalde."""
    if not _HAS_VT or not sys.stdout.isatty():
        w(f"  {C.D}{yazi}{C.R}")
        return
    for i in range(1, 5):
        sys.stdout.write(f"\r  {C.CY}{_BOSLUK[(i - 1) % 10 + 1]}{C.R} {C.D}{yazi}{C.R}")
        sys.stdout.flush()
        time.sleep(0.12)
    sys.stdout.write("\r" + " " * (len(yazi) + 6) + "\r")
    sys.stdout.flush()


class _GirisBitti(BaseException):
    """stdin kapandı (pipe/cron/terminal kapandı) — menüler sonsuz dönmesin.

    BaseException: aradaki `except Exception` kalkanları bunu yutmasın,
    doğrudan main'e kadar çıksın.
    """


def _sor(etiket: str, varsayilan: str = "") -> str:
    try:
        v = input(f"  {C.CY}{etiket}{C.R} › ").strip()
    except KeyboardInterrupt:
        w()
        raise
    except EOFError:
        w()
        raise _GirisBitti from None
    return v or varsayilan


AYAR = btcore.Ayarlar()


# ----------------------------------------------------------------------------
# Tablo
# ----------------------------------------------------------------------------

def _ekran_temizle():
    """Listeyi her zaman ekranın en üstünden başlat — üst satırlar kaymasın."""
    if not _HAS_VT or not sys.stdout.isatty():
        return
    sys.stdout.write("\033[2J\033[H")
    sys.stdout.flush()


def tablo_yaz(cihazlar: list[btcore.Cihaz], canli: bool = False):
    """TEK ekran, TEK liste: en yakın en üstte, aşağı doğru zayıflar."""
    if not cihazlar:
        w(f"  {C.YL}cihaz bulunamadı{C.R}")
        return

    ad_w = min(max([len(c.etiket[:26]) for c in cihazlar] + [18]), 26)

    w(f"  {C.B}{C.CY}{len(cihazlar)} cihaz · en yakın en üstte{C.R}")
    w(f"  {C.D}{'#':>2}  {'CİHAZ':<{ad_w}}  {'dBm':>4}  {'YAKINLIK':<9}  "
      f"{'MAC':<17}  TÜR{C.R}")
    hline("·", 76)
    for i, c in enumerate(cihazlar, 1):
        isaret = f"{C.GR}*{C.R}" if (c.eslesmis or c.takma) else " "
        ad = c.etiket[:ad_w]
        ad_s = f"{C.WH}{ad:<{ad_w}}{C.R}" if (c.eslesmis or c.takma) else f"{C.D}{ad:<{ad_w}}{C.R}"

        if c.bayat:
            w(f"  {C.D}{i:>2}{C.R}{isaret} {ad_s}  {C.D} --{C.R}  "
              f"{C.YL}{('son ' + _yas(c)):<9}{C.R}  {C.D}{c.mac}{C.R}  "
              f"{C.D}{btcore.TIP_ADI.get(c.tip, c.tip or '—')}{C.R}")
            continue

        rssi = c.rssi if c.rssi is not None else -127
        renk = C.GR if rssi >= -60 else (C.YL if rssi >= -75 else C.RD)
        w(f"  {C.D}{i:>2}{C.R}{isaret} {ad_s}  {renk}{rssi:>4}{C.R}  "
          f"{renk}{btcore.mesafe(rssi):<9}{C.R}  {C.D}{c.mac}{C.R}  "
          f"{C.D}{btcore.TIP_ADI.get(c.tip, c.tip or '—')}{C.R}"
          + (f"  {C.CY}{btcore.sparkline(c.rssi_gecmis[-10:])}{C.R}" if canli else ""))


def _yas(c: btcore.Cihaz) -> str:
    try:
        dk = (datetime.now() - c.son_gorulme).total_seconds() / 60.0
    except Exception:
        return "—"
    return f"{dk:.0f} dk" if dk < 60 else f"{dk/60:.1f} sa"


# ----------------------------------------------------------------------------
# Tarama
# ----------------------------------------------------------------------------

def tara(sure: float | None = None, canli: bool = False) -> list[btcore.Cihaz]:
    if sure is None:
        sure = AYAR.al("tarama_suresi", 20)

    def ilerleme(n, kalan):
        if not sys.stdout.isatty():
            return
        sys.stdout.write(f"\r  {C.CY}⠿{C.R} taranıyor… {C.WH}{n}{C.R} cihaz · "
                         f"{C.D}{kalan:4.0f}s{C.R}   ")
        sys.stdout.flush()

    w(f"  {C.D}{sure:.0f} saniye taranıyor…{C.R}")
    cihazlar = btcore.tara(sure=sure, ayarlar=AYAR, ilerleme=ilerleme)
    if sys.stdout.isatty():
        sys.stdout.write("\r" + " " * 52 + "\r")
        sys.stdout.flush()

    # Tek tarama bir anlık görüntüdür: BLE yayını gönüllü olduğu için tanıdık
    # bir cihaz o 30 saniyede paket göndermezse listeden tamamen düşer.
    # Son 60 dakikada görülen tanıdık cihazları "bayat" olarak geri ekle —
    # adresi bilinen cihaza bağlanmak için yayın gerekmez.
    mevcut = {c.mac for c in cihazlar}
    bayat = 0
    try:
        for k in btcore.son_gorulenler(maks_dk=60):
            if k["mac"] in mevcut:
                continue
            if AYAR.gizli_mi(k["mac"]):
                continue
            c = btcore.Cihaz(k["mac"], ad=k["ad"], rssi=None, tip=k["tip"],
                             takma=k["takma"], eslesmis=True)
            c.bayat = True
            try:
                c.son_gorulme = datetime.fromtimestamp(
                    __import__("time").time() - k["yas_dk"] * 60)
            except Exception:
                pass
            cihazlar.append(c)
            bayat += 1
    except Exception:
        pass
    tara.son_bayat = bayat
    return cihazlar


# ----------------------------------------------------------------------------
# Cihaz detayı
# ----------------------------------------------------------------------------

def cihaz_detay(c: btcore.Cihaz):
    title(c.etiket)
    w(f"  {C.D}MAC      :{C.R} {c.mac}")
    if c.ad and c.ad != c.etiket:
        w(f"  {C.D}Reklam adı:{C.R} {c.ad}")
    if c.bayat:
        w(f"  {C.D}Sinyal   :{C.R} {C.YL}bu taramada yayın yok{C.R} "
          f"{C.D}· son {_yas(c)} önce görüldü{C.R}")
        w(f"  {C.D}          adresi biliniyor, bağlanmayı deneyebilirsin{C.R}")
    else:
        w(f"  {C.D}Sinyal   :{C.R} {btcore.sinyal_bar(c.rssi)} {c.rssi} dBm"
          f"   {C.D}·{C.R} {btcore.mesafe(c.rssi)}")
    if len(c.rssi_gecmis) > 1:
        ort = c.rssi_ort or 0
        w(f"  {C.D}Geçmiş   :{C.R} {C.CY}{btcore.sparkline(c.rssi_gecmis[-24:])}{C.R}"
          f"  {C.D}(ort {ort:.0f}){C.R}")
    _kay = btcore.oui_kaynak(c.mac)
    _kaymetin = {"elle": "küratörlü liste", "IEEE": "IEEE veritabanı",
                 "": "reklam paketi" }.get(_kay, _kay)
    if btcore.rastgele_mac_mi(c.mac):
        w(f"  {C.D}Üretici  :{C.R} {c.vendor or '—'}"
          f"   {C.YL}rastgele MAC{C.R} {C.D}(gizlilik özelliği){C.R}")
        w(f"  {C.D}          {C.D}telefon/tablet/kulaklık MAC'ini gizliyor; "
          f"adres üretici kaydında yok{C.R}")
    else:
        w(f"  {C.D}Üretici  :{C.R} {c.vendor or '—'}"
          f"   {C.D}({_kaymetin}){C.R}")
    w(f"  {C.D}Tür      :{C.R} {btcore.TIP_ADI.get(c.tip, c.tip or '—')}")
    sv = c.servisler
    w(f"  {C.D}Servis   :{C.R} {', '.join(sv) if sv else '—'}")
    w(f"  {C.D}Durum    :{C.R} "
      f"{C.GR + 'eşleşmiş' + C.R if c.eslesmis else C.D + 'eşleşmemiş' + C.R}"
      + (f"   {C.MG}takma ad: {c.takma}{C.R}" if c.takma else ""))
    if c.pil is not None:
        w(f"  {C.D}Pil      :{C.R} {c.pil}%")


# ----------------------------------------------------------------------------
# İşlemler
# ----------------------------------------------------------------------------

def _yaz(s=""):
    w(s)


async def _gatt(mac, dev=None):
    from bleak import BleakClient
    w(f"\n  {C.D}bağlanılıyor…{C.R}")
    try:
        async with BleakClient(dev or mac, timeout=25) as cl:
            w(f"  {C.GR}bağlı{C.R} · MTU {getattr(cl, 'mtu_size', '?')}\n")
            for s in cl.services:
                et = btcore.SVC.get(s.uuid[:8].lower(), "")
                w(f"  {C.B}{s.uuid[:8]}{C.R}  {C.D}{et}{C.R}")
                for ch in s.characteristics:
                    p = ",".join(ch.properties)
                    w(f"    {C.D}└{C.R} {ch.uuid[:8]}  {C.D}{p}{C.R}")
    except asyncio.TimeoutError:
        w(f"  {C.YL}zaman aşımı{C.R} {C.D}— cihaz uykuda, düğmesine basıp tekrar dene{C.R}")
    except Exception as e:
        w(f"  {C.RD}{type(e).__name__}: {str(e)[:90]}{C.R}")


async def _sinyal_izle(mac: str, sure: int = None, dev=None):
    """Tek tarayıcıyla canlı RSSI — her turda yeni tarama başlatmaz.

    Pasif dinleme: cihaz yayın yapana kadar bekler. LYWSD03MMC gibi uyku
    modundaki sensörler bazen 20 sn'de tek paket bile göndermez, bu yüzden
    ekranda geçen süre gösterilir — "dondu" sanılmasın.
    """
    from bleak import BleakScanner

    sure = sure or AYAR.al("sinyal_izleme_suresi", 30)
    w(f"\n  {C.D}{sure}s canlı izleme — bitirmek için Ctrl+C{C.R}")
    gecmis: list[float] = []
    paket = [0]

    def cb(d, adv):
        if btcore.mac_norm(d.address or "") == mac and adv.rssi is not None:
            paket[0] += 1
            gecmis.append(adv.rssi)

    sc = BleakScanner(detection_callback=cb)
    t0 = time.time()
    son_cizim = 0.0
    try:
        await sc.start()
        while True:
            gecen = time.time() - t0
            if gecen >= sure:
                break
            await asyncio.sleep(0.25)
            if gecmis and time.time() - son_cizim > 0.3:
                son_cizim = time.time()
                son = gecmis[-1]
                sys.stdout.write(
                    f"\r  {C.CY}{btcore.sparkline(gecmis[-40:]):<40}{C.R} "
                    f"{son:>4} dBm  {C.D}ort {sum(gecmis)/len(gecmis):>4.0f}"
                    f" · {int(gecen)}/{sure}s{C.R}  ")
                sys.stdout.flush()
            elif not gecmis:
                sys.stdout.write(
                    f"\r  {C.D}dinleniyor… {int(gecen)}/{sure}s "
                    f"(cihaz yayın yapınca başlar){C.R}   ")
                sys.stdout.flush()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            await sc.stop()
        except Exception:
            pass
    w()
    if gecmis:
        w(f"  {len(gecmis)} paket · min {min(gecmis)} · maks {max(gecmis)} · "
          f"ort {sum(gecmis)/len(gecmis):.0f} dBm")
    else:
        w(f"  {C.YL}bu sürede yayın yakalanmadı{C.R} "
          f"{C.D}— sensörler aralıklı yayın yapar; süreyi artır "
          f"(ayar: sinyal_izleme_suresi) veya cihazın düğmesine bas{C.R}")


async def _bekleme_carkasi(mesaj: str, is_):
    """Uzun süren bağlantıda 'dondu' sanılmasın diye dönen gösterge."""
    kare = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    i = 0
    gorev = asyncio.ensure_future(is_)
    while not gorev.done():
        sys.stdout.write(f"\r  {C.D}{kare[i % len(kare)]} {mesaj}{C.R}   ")
        sys.stdout.flush()
        i += 1
        try:
            await asyncio.wait_for(asyncio.shield(gorev), timeout=0.12)
        except asyncio.TimeoutError:
            pass
    sys.stdout.write("\r" + " " * (len(mesaj) + 8) + "\r")
    sys.stdout.flush()
    return gorev.result()


async def _pil(mac: str, dev=None):
    w(f"\n  {C.D}pil okunuyor…{C.R}")
    p = await _bekleme_carkasi("cihaza bağlanılıyor", btcore.pil_oku_async(mac, dev))
    if p is None:
        w(f"  {C.YL}pil okunamadı{C.R} {C.D}— cihaz uykuda veya batarya servisi yok{C.R}")
    else:
        dolu = int(p / 10)
        renk = C.GR if p > 40 else (C.YL if p > 15 else C.RD)
        w(f"  {renk}{'█' * dolu}{'░' * (10 - dolu)}{C.R}  {C.WH}{p}%{C.R}")


async def _ad_oku(mac: str, dev=None):
    w(f"\n  {C.D}cihaz adı isteniyor (0x2A00)…{C.R}")
    ad = await btcore.ad_oku_async(mac, dev)
    if ad:
        w(f"  {C.WH}{ad}{C.R}")
        if _sor("takma ad olarak kaydet? [e/h]").lower() in ("e", "y", "evet"):
            AYAR.takma_ayarla(mac, ad)
            w(f"  {C.GR}kaydedildi{C.R}")
    else:
        w(f"  {C.YL}okunamadı{C.R}")


# ----------------------------------------------------------------------------
# Şifreleme katmanı (btcrypto)
# ----------------------------------------------------------------------------

def sifreleme_analizi(c: btcore.Cihaz):
    title(f"Şifreleme analizi — {c.etiket}")
    try:
        sonuc = asyncio.run(btcrypto.sonda(c.mac, c.dev, yazdir=_yaz))
    except KeyboardInterrupt:
        return
    if not sonuc:
        return
    o = btcrypto.ozet(sonuc)
    w()
    hline()
    w(f"  {C.WH}{o['toplam']}{C.R} karakteristik · "
      f"{C.GR}{o['acik']} düz metin{C.R} · "
      f"{C.YL if o['kimlik'] else C.D}{o['kimlik']} kimlik{C.R} · "
      f"{C.RD if o['sifre'] else C.D}{o['sifre']} şifreli{C.R}")
    if o["korumali"] == 0:
        w(f"  {C.GR}✓ kırılacak bir şey yok — cihaz hiç şifreleme uygulamıyor{C.R}")
    else:
        w(f"  {C.YL}korumalı özellikler:{C.R}")
        for u in o["korumali_liste"]:
            w(f"    · {u}")
        w(f"  {C.D}→ eşleştirme (pair) denenebilir{C.R}")


def eslestirme(c: btcore.Cihaz):
    title(f"Eşleştirme — {c.etiket}")
    w(f"  {C.D}Just Works eşleştirme PIN istemez; cihazda onay gerekebilir.{C.R}")
    if _sor("Devam? [e/h]").lower() not in ("e", "y", "evet"):
        return
    try:
        ok = asyncio.run(btcrypto.eslestir(c.mac, c.dev, yazdir=_yaz))
    except KeyboardInterrupt:
        return
    if ok:
        w(f"  {C.GR}✓ anahtar Windows deposuna yazıldı{C.R}")
    else:
        w(f"  {C.YL}başarısız{C.R} {C.D}— cihaz başka bir merkeze bağlı olabilir{C.R}")


def mibeacon_ekrani(c: btcore.Cihaz):
    title("MiBeacon çözümleme")
    w(f"  {C.D}Xiaomi reklam yükleri AES-128-CCM ile şifrelenir (0xFE95).{C.R}")
    w(f"  {C.D}Anahtar: Mi Home hesabına cihaz bağlanırken verilen 16 baytlık bind key.{C.R}")
    w()
    h = _sor("16 bayt anahtar (hex, boş = vazgeç)")
    if not h:
        return
    try:
        anahtar = bytes.fromhex(h.replace(" ", "").replace(":", ""))
    except ValueError:
        w(f"  {C.RD}geçersiz hex{C.R}")
        return
    if len(anahtar) != 16:
        w(f"  {C.RD}16 bayt olmalı, {len(anahtar)} girdin{C.R}")
        return
    w(f"  {C.D}reklam paketi bekleniyor…{C.R}")
    try:
        paket = asyncio.run(_reklam_yakala(c.mac, 12))
    except KeyboardInterrupt:
        return
    if not paket:
        w(f"  {C.YL}şifreli yük yakalanamadı{C.R}")
        return
    w(f"  {C.D}paket: {paket.hex()}{C.R}")
    r = btcrypto.mibeacon_coz(paket, anahtar)
    if r:
        w(f"  {C.GR}✓ anahtar doğrulandı (MIC tuttu){C.R}")
        w(f"  düzen    : {r['duzen']}")
        w(f"  düz metin: {C.WH}{r['duz_metin']}{C.R}")
    else:
        w(f"  {C.RD}✗ MIC tutmadı — anahtar yanlış veya yük şifreli değil{C.R}")


async def _reklam_yakala(mac: str, sure: int):
    from bleak import BleakScanner
    kutu = {}

    def cb(dev, adv):
        if btcore.mac_norm(dev.address or "") != mac:
            return
        for u, v in (adv.service_data or {}).items():
            if "fe95" in u.lower():
                kutu["p"] = bytes(v)

    sc = BleakScanner(detection_callback=cb)
    await sc.start()
    try:
        for _ in range(sure * 10):
            if "p" in kutu:
                break
            await asyncio.sleep(0.1)
    finally:
        await sc.stop()
    return kutu.get("p")


def kirilabilirlik_raporu():
    title("Kırılabilirlik raporu")
    w(btcrypto.entropi_raporu())
    w()
    hline()
    w(f"  {C.B}Gerçekten işe yarayan yollar{C.R}\n")
    w(btcrypto.yollar_raporu())
    w()
    hline()
    w(f"  {C.D}Kayıtlı LE anahtarı (bu makine):{C.R}")
    a = btcrypto.bagli_anahtarlar()
    if a:
        for m, v in a.items():
            w(f"    {C.WH}{m}{C.R}  {C.D}{v}{C.R}")
    else:
        w(f"    {C.D}yok — hiçbir cihaz LE eşleşmesi yapmamış{C.R}")
    w(f"  {C.D}not: Keys alt anahtarı SYSTEM yetkisi ister; buradan görünmez.{C.R}")


def mac_kopyala(mac: str):
    try:
        u = ctypes.windll.user32
        k = ctypes.windll.kernel32
        u.OpenClipboard(None)
        u.EmptyClipboard()
        k.GlobalAlloc.restype = ctypes.c_void_p
        k.GlobalLock.restype = ctypes.c_void_p
        h = k.GlobalAlloc(0x0042, (len(mac) + 1) * 2)
        p = k.GlobalLock(ctypes.c_void_p(h))
        ctypes.memmove(p, mac.encode("utf-16-le") + b"\x00\x00", (len(mac) + 1) * 2)
        k.GlobalUnlock(ctypes.c_void_p(h))
        u.SetClipboardData(13, ctypes.c_void_p(h))
        u.CloseClipboard()
        w(f"  {C.GR}kopyalandı:{C.R} {mac}")
    except Exception as e:
        w(f"  {C.RD}kopyalanamadı: {e}{C.R}")


# ----------------------------------------------------------------------------
# TV
# ----------------------------------------------------------------------------

def tv_menusu(c: btcore.Cihaz):
    import bttv
    while True:
        title(f"TV — {c.etiket}")
        acik = btcore.tv_online(ayarlar=AYAR)
        token = bool(bttv.token_oku())
        w(f"  {C.D}IP     :{C.R} {AYAR.al('tv_ip')}  "
          f"{C.GR + 'açık' + C.R if acik else C.D + 'kapalı/uykuda' + C.R}")
        w(f"  {C.D}Kumanda:{C.R} " + (f"{C.GR}token hazır{C.R}" if token
                                     else f"{C.YL}token yok{C.R} {C.D}→ [7]{C.R}"))
        w()
        w(f"  {C.YL}[1]{C.R} Aç (Wake-on-LAN)")
        w(f"  {C.YL}[2]{C.R} Kapat (kumanda)")
        w(f"  {C.YL}[3]{C.R} Ağda mı (ping)")
        w(f"  {C.YL}[4]{C.R} Ses +   {C.YL}[5]{C.R} Ses −   {C.YL}[6]{C.R} Sessiz")
        w(f"  {C.YL}[7]{C.R} Kumandayı eşleştir (token al)")
        w(f"  {C.YL}[8]{C.R} Tuş gönder…")
        w(f"  {C.YL}[9]{C.R} Medya: oynat / duraklat / dur")
        w(f"  {C.YL}[0]{C.R} ← Geri")
        s = _sor("seçim")
        if s in ("0", ""):
            return
        if s == "1":
            ok = bttv.ac(AYAR)
            if ok:
                w(f"  {C.GR}✓ açık{C.R}")
        elif s == "2":
            w(f"  {C.D}token yoksa TV ekranında izin isteyecek{C.R}")
            bttv.kapat()
        elif s == "3":
            w(f"  {C.GR}açık{C.R}" if btcore.tv_online(ayarlar=AYAR)
              else f"  {C.YL}yanıt yok{C.R}")
        elif s == "4":
            bttv.tus_gonder("ses+", 3)
        elif s == "5":
            bttv.tus_gonder("ses-", 3)
        elif s == "6":
            bttv.tus_gonder("sessiz")
        elif s == "7":
            w(f"  {C.YL}TV ekranında 'İzin ver' penceresi çıkacak — kumandayla onayla{C.R}")
            try:
                t = bttv.Tv(sessiz=False)
                t.baglan(bekleme=60)
                t.kapat()
                w(f"  {C.GR}✓ token kaydedildi{C.R}")
            except Exception as e:
                w(f"  {C.RD}{e}{C.R}")
        elif s == "8":
            w(f"  {C.D}örnek: KEY_HOME, KEY_ENTER, KEY_UP, KEY_MENU, KEY_SOURCE{C.R}")
            kod = _sor("tuş kodu")
            if kod:
                bttv.tus_gonder(kod)
        elif s == "9":
            w(f"  {C.YL}[1]{C.R} oynat  {C.YL}[2]{C.R} duraklat  {C.YL}[3]{C.R} dur")
            k = _sor("seçim")
            bttv.tus_gonder({"1": "oynat", "2": "duraklat", "3": "dur"}.get(k, ""))


# ----------------------------------------------------------------------------
# Cihaz menüsü
# ----------------------------------------------------------------------------

def islem_menusu(c: btcore.Cihaz) -> bool:
    """True dönerse cihaz listeden gizlendi."""
    while True:
        cihaz_detay(c)
        sec = []
        if c.tip == "tv":
            sec.append(("tv", "TV işlemleri (aç / kumanda)"))
            sec.append(("ping", "Ağda mı (ping)"))
        if c.tip == "sensor" or (c.mac.startswith("A4:C1:38") and c.tip in ("sensor", "")):
            sec.append(("sicaklik", "Sıcaklık / nem oku"))
        sec.append(("pil", "Pil seviyesi"))
        sec.append(("sifre", "Şifreleme durumu (karakteristik sondası)"))
        sec.append(("eslestir", "Eşleştirmeyi dene (bonding)"))
        if c.mac.startswith("A4:C1:38"):
            sec.append(("mibeacon", "MiBeacon çöz (bind key ile)"))
        sec += [
            ("gatt", "GATT servislerini dök"),
            ("ad", "Cihaz adını oku (0x2A00)"),
            ("sinyal", "Sinyal izle (canlı)"),
            ("adlandir", "Takma ad ver"),
            ("gizle", "Listeden gizle"),
            ("kopya", "MAC kopyala"),
        ]
        w()
        for i, (_, etiket) in enumerate(sec, 1):
            w(f"  {C.YL}[{i}]{C.R} {etiket}")
        w(f"  {C.YL}[0]{C.R} ← Geri")

        try:
            s = input(f"\n  {C.CY}seçim{C.R} › ").strip()
        except (EOFError, KeyboardInterrupt):
            w()
            return False
        if s in ("0", ""):
            return False
        if not s.isdigit() or not (1 <= int(s) <= len(sec)):
            continue
        eylem = sec[int(s) - 1][0]

        try:
            if eylem == "tv":
                tv_menusu(c)
            elif eylem == "ping":
                online = btcore.tv_online(ayarlar=AYAR)
                w(f"  {C.GR}açık{C.R}" if online else f"  {C.YL}yanıt yok{C.R}")
            elif eylem == "sicaklik":
                asyncio.run(_sicaklik(c.mac, c.dev))
            elif eylem == "pil":
                asyncio.run(_pil(c.mac, c.dev))
            elif eylem == "ad":
                asyncio.run(_ad_oku(c.mac, c.dev))
            elif eylem == "sifre":
                sifreleme_analizi(c)
            elif eylem == "eslestir":
                eslestirme(c)
            elif eylem == "mibeacon":
                mibeacon_ekrani(c)
            elif eylem == "gatt":
                asyncio.run(_gatt(c.mac, c.dev))
            elif eylem == "sinyal":
                asyncio.run(_sinyal_izle(c.mac, 15, c.dev))
            elif eylem == "adlandir":
                yeni = _sor(f"yeni ad (şimdiki: {c.etiket}, boş = sil)")
                AYAR.takma_ayarla(c.mac, yeni)
                c.takma = yeni
                w(f"  {C.GR}kaydedildi{C.R}")
            elif eylem == "gizle":
                AYAR.gizle(c.mac, True)
                c.gizli = True
                w(f"  {C.D}listeden gizlendi — ayarlardan geri alınabilir{C.R}")
                return True
            elif eylem == "kopya":
                mac_kopyala(c.mac)
        except KeyboardInterrupt:
            w()
        except Exception as e:
            # Tek bir işlem patladı diye menü kapanmasın.
            w(f"\n  {C.RD}işlem başarısız{C.R}: {type(e).__name__}: {str(e)[:120]}")
            w(f"  {C.D}menüye dönülüyor — cihaz uykuda olabilir{C.R}")
            time.sleep(0.6)


async def _sicaklik(mac: str, dev=None):
    """LYWSD03MMC: önce doğrudan oku, olmazsa bildirime düş."""
    from bleak import BleakClient
    CH = "ebe0ccc1-7a0a-4b0c-8a1a-6ff2997da3a6"
    ANAHTAR = "ebe0ccbe-7a0a-4b0c-8a1a-6ff2997da3a6"
    PILP = "ebe0ccc4-7a0a-4b0c-8a1a-6ff2997da3a6"

    w(f"\n  {C.D}bağlanılıyor…{C.R}")
    try:
        async with BleakClient(dev or mac, timeout=25) as cl:
            veri = None
            try:
                anahtar = await cl.read_gatt_char(ANAHTAR)
                if anahtar and anahtar[0] != 0:
                    w(f"  {C.YL}ölçüm anahtarı = {anahtar.hex()} "
                      f"(0 değil → veri şifreli olabilir){C.R}")
                veri = await cl.read_gatt_char(CH)
            except Exception:
                veri = None
            if not veri:
                kutu = {}
                ev = asyncio.Event()

                def cb(_h, data):
                    kutu["v"] = bytes(data)
                    ev.set()

                await cl.start_notify(CH, cb)
                try:
                    await asyncio.wait_for(ev.wait(), timeout=12)
                except asyncio.TimeoutError:
                    pass
                await cl.stop_notify(CH)
                veri = kutu.get("v")
            pil = None
            try:
                pil = (await cl.read_gatt_char(PILP))[0]
            except Exception:
                pass
    except asyncio.TimeoutError:
        w(f"  {C.YL}zaman aşımı{C.R} {C.D}— termometre sürekli bağlantı kabul etmez. "
          f"Düğmesine bas, 10 sn içinde tekrar dene.{C.R}")
        return
    except Exception as e:
        w(f"  {C.RD}{type(e).__name__}: {str(e)[:80]}{C.R}")
        return

    if not veri or len(veri) < 5:
        w(f"  {C.RD}veri gelmedi{C.R}")
        return
    t = struct.unpack("<h", veri[0:2])[0] / 100.0
    nem = veri[2]
    mv = struct.unpack("<h", veri[3:5])[0]
    w(f"  {C.WH}Sıcaklık : {C.R}{C.B}{t:.2f} °C{C.R}")
    w(f"  {C.WH}Nem      : {C.R}{nem} %")
    if pil is not None:
        w(f"  {C.WH}Pil      : {C.R}{pil} %")
    if mv:
        w(f"  {C.WH}Gerilim  : {C.R}{mv} mV")
    w(f"  {C.D}ham: {veri.hex()}{C.R}")


# ----------------------------------------------------------------------------
# Ayarlar / varlık
# ----------------------------------------------------------------------------

def ayar_menusu():
    while True:
        title("Ayarlar")
        su = AYAR.al("tarama_suresi")
        mr = AYAR.al("min_rssi")
        sb = AYAR.al("sadece_bilinen")
        gh = AYAR.al("gecmis_yaz")
        gizli = AYAR.al("gizli") or []
        takma = AYAR.al("takma_adlar") or {}
        w(f"  {C.YL}[1]{C.R} Tarama süresi        {C.WH}{su}s{C.R}")
        w(f"  {C.YL}[2]{C.R} Minimum sinyal       {C.WH}{mr} dBm{C.R} "
          f"{C.D}(altındakiler gizlenir){C.R}")
        w(f"  {C.YL}[3]{C.R} Sadece tanıdıklar    {C.WH}{'açık' if sb else 'kapalı'}{C.R}")
        w(f"  {C.YL}[4]{C.R} CSV geçmiş kaydı     {C.WH}{'açık' if gh else 'kapalı'}{C.R}")
        w(f"  {C.YL}[5]{C.R} Gizli cihazlar        {C.WH}{len(gizli)}{C.R}")
        w(f"  {C.YL}[6]{C.R} Takma adlar           {C.WH}{len(takma)}{C.R}")
        _vt = "var" if btcore.vt_var_mi() else "yok"
        _vtn = len(btcore._vt_yukle("oui")) if btcore.vt_var_mi() else 0
        w(f"  {C.YL}[7]{C.R} Cihaz veritabanı     {C.WH}{_vt}{C.R}"
          f" {C.D}({_vtn:,} MAC öneki)".replace(",", ".") + f"{C.R}")
        w(f"  {C.YL}[8]{C.R} Ayarları sıfırla")
        w(f"  {C.YL}[0]{C.R} ← Geri")
        w(f"\n  {C.D}dosya: {AYAR.yol}{C.R}")
        s = _sor("seçim")
        if s in ("0", ""):
            return
        if s == "1":
            v = _sor(f"saniye (5-120) [{su}]")
            if v.isdigit() and 5 <= int(v) <= 120:
                AYAR.ayarla("tarama_suresi", int(v))
        elif s == "2":
            v = _sor(f"dBm (-127 = filtre kapalı) [{mr}]")
            try:
                AYAR.ayarla("min_rssi", int(v))
            except ValueError:
                pass
        elif s == "3":
            AYAR.ayarla("sadece_bilinen", not sb)
        elif s == "4":
            AYAR.ayarla("gecmis_yaz", not gh)
        elif s == "5":
            if not gizli:
                w(f"  {C.D}gizli cihaz yok{C.R}")
                continue
            for i, m in enumerate(gizli, 1):
                w(f"    {C.YL}[{i}]{C.R} {m}")
            v = _sor("geri alınacak numara (boş = vazgeç)")
            if v.isdigit() and 1 <= int(v) <= len(gizli):
                AYAR.gizle(gizli[int(v) - 1], False)
                w(f"  {C.GR}geri alındı{C.R}")
        elif s == "6":
            if not takma:
                w(f"  {C.D}takma ad yok{C.R}")
                continue
            for m, a in takma.items():
                w(f"    {m}  {C.WH}{a}{C.R}")
            v = _sor("silinecek MAC (boş = vazgeç)")
            if btcore.mac_gecerli(v):
                AYAR.takma_ayarla(btcore.mac_norm(v), "")
                w(f"  {C.GR}silindi{C.R}")
        elif s == "7":
            _vt_menusu()
        elif s == "8":
            if _sor("emin misin? [e/h]").lower() in ("e", "y", "evet"):
                AYAR.veri = dict(btcore.VARSAYILAN_AYAR)
                AYAR.kaydet()
                w(f"  {C.GR}sıfırlandı{C.R}")


def _vt_menusu():
    """Cihaz veritabanı: durum, güncelle, sorgula."""
    import veritabani
    while True:
        title("Cihaz veritabanı")
        if not btcore.vt_var_mi():
            w(f"  {C.RD}veri/ klasörü yok{C.R}")
            w(f"  {C.D}MAC öneklerinden üretici adı çıkarılamıyor{C.R}")
        else:
            for ad, aciklama in (("oui", "MAC öneki → kuruluş (IEEE)"),
                                 ("sig", "Company ID → şirket (Bluetooth SIG)"),
                                 ("servis", "Servis UUID → ad (SIG)")):
                d = btcore._vt_yukle(ad)
                w(f"  {C.D}{aciklama:<34}{C.R} {C.WH}{len(d):>6}{C.R} kayıt")
            import os as _os
            yol = _os.path.join(btcore.VERI_DIR, "oui.tsv")
            if _os.path.exists(yol):
                import time as _t
                yas = (_t.time() - _os.path.getmtime(yol)) / 86400
                w(f"  {C.D}son güncelleme{C.R} {C.WH}{yas:.0f} gün önce{C.R}")
        w()
        w(f"  {C.YL}[1]{C.R} Güncelle (internet)")
        w(f"  {C.YL}[2]{C.R} MAC sorgula")
        w(f"  {C.YL}[0]{C.R} ← Geri")
        s = _sor("seçim")
        if s in ("0", ""):
            return
        if s == "1":
            w(f"  {C.D}~1.2 MB indirilecek, 15 sn sürer{C.R}")
            if _sor("devam? [e/h]").lower() not in ("e", "y", "evet"):
                continue
            w()
            rc = veritabani.guncelle()
            w(f"  {C.GR}veritabanı hazır{C.R}" if rc == 0 else f"  {C.RD}güncellenemedi{C.R}")
        elif s == "2":
            m = _sor("MAC")
            if not btcore.mac_gecerli(m):
                w(f"  {C.RD}geçersiz MAC{C.R}")
                continue
            m = btcore.mac_norm(m)
            w()
            w(f"  {C.D}MAC     :{C.R} {m}")
            if btcore.rastgele_mac_mi(m):
                w(f"  {C.YL}          rastgele MAC — üretici kaydı aranmaz{C.R}")
            w(f"  {C.D}Üretici :{C.R} {btcore.oui_of(m) or '—'}")
            w(f"  {C.D}Kaynak  :{C.R} {btcore.oui_kaynak(m) or '—'}")


def varlik_ekrani():
    title("Kim evde")
    w(f"  {C.D}görülenler — eşik {AYAR.al('varlik_esigi_sn')}s{C.R}")
    _spin("taranıyor…")
    cihazlar = tara()
    if not cihazlar:
        return
    r = btcore.varlik_guncelle(cihazlar, AYAR)
    w()
    w(f"  {C.WH}{r['gorunen']}{C.R} cihaz görünür · {r['bilinen']} tanesi kayıtlı")
    if r["gelen"]:
        w(f"\n  {C.GR}yeni gelenler:{C.R}")
        for mac, ad in r["gelen"]:
            w(f"    + {ad}  {C.D}{mac}{C.R}")
    if r["kayip"]:
        w(f"\n  {C.YL}artık görünmeyenler:{C.R}")
        for mac, ad in r["kayip"]:
            w(f"    · {ad}  {C.D}{mac}{C.R}")
    if not r["gelen"] and not r["kayip"]:
        w(f"\n  {C.D}değişiklik yok{C.R}")


# ----------------------------------------------------------------------------
# Ana menü
# ----------------------------------------------------------------------------

def menu_ana(cihazlar: list[btcore.Cihaz]) -> str:
    title("BT Konsol")
    st, ad = btcore.adaptor_durumu()
    renk = C.GR if st == "On" else C.RD
    w(f"  {C.D}adaptör:{C.R} {renk}{st}{C.R}  {C.D}{ad}{C.R}")
    w(f"  {C.D}ayar   :{C.R} {AYAR.al('tarama_suresi')}s tarama · "
      f"min {AYAR.al('min_rssi')} dBm"
      + ("  · sadece tanıdıklar" if AYAR.al("sadece_bilinen") else ""))
    if cihazlar:
        w(f"  {C.D}son     :{C.R} {btcore.ozet_satiri(cihazlar)}")
    w()
    w(f"  {C.YL}[1]{C.R} Cihaz tara")
    w(f"  {C.YL}[2]{C.R} Cihaz seç")
    w(f"  {C.YL}[3]{C.R} Adaptör durumu / aç")
    w(f"  {C.YL}[4]{C.R} Kim evde (varlık)")
    w(f"  {C.YL}[5]{C.R} Kırılabilirlik raporu")
    w(f"  {C.YL}[6]{C.R} Ayarlar")
    w(f"  {C.YL}[7]{C.R} Kayıtlı cihazlar (Windows)")
    w(f"  {C.YL}[0]{C.R} Çıkış")
    return _sor("seçim")


def kayitli_cihazlar():
    title("Windows'un bildiği cihazlar")
    kayitlar = btcore.bthport_kayitlari()
    anahtarlar = btcore.bagli_anahtarlar()
    if not kayitlar:
        w(f"  {C.D}kayıt yok{C.R}")
        return
    for mac, k in sorted(kayitlar.items()):
        ad = k.get("ad") or f"{C.D}(isimsiz){C.R}"
        tur = k.get("tur") or k.get("uretici") or btcore.oui_of(mac) or "—"
        w(f"  {mac}  {C.WH}{ad[:30]:<30}{C.R}  {C.D}{tur}{C.R}"
          + (f"  {C.MG}anahtar{C.R}" if mac in anahtarlar else ""))
    w()
    w(f"  {C.D}{len(kayitlar)} cihaz · {len(anahtarlar)} LE anahtarı{C.R}")


def cihaz_sec(cihazlar: list[btcore.Cihaz]) -> bool:
    """TEK ekran liste, en yakın en üstte. Numara gir → işlem menüsü.

    Döner: True ise "yeniden tara" istendi.
    """
    while True:
        _ekran_temizle()
        title("Cihaz seç")
        tablo_yaz(cihazlar)
        bayat = sum(1 for c in cihazlar if c.bayat)
        if bayat:
            w(f"  {C.D}{bayat} cihaz şu an yayın yapmıyor — adresi bilindiği "
              f"için seçilebilir{C.R}")
        w()
        w(f"  {C.D}numara gir · {C.YL}r{C.D} yeniden tara · {C.YL}0{C.D} ana menü{C.R}")
        sec = _sor("numara").strip().lower()

        if sec in ("0", ""):
            return False
        if sec == "r":
            return True
        if sec.isdigit() and 1 <= int(sec) <= len(cihazlar):
            hedef = cihazlar[int(sec) - 1]
            if islem_menusu(hedef):
                cihazlar.remove(hedef)
            continue
        w(f"  {C.RD}geçersiz seçim{C.R}")


def main() -> int:
    cihazlar: list[btcore.Cihaz] = []
    try:
        while True:
            s = menu_ana(cihazlar)
            if s in ("0", "q"):
                w(f"\n  {C.D}görüşürüz{C.R}\n")
                return 0
            if s == "1":
                # Tara → listeyi bas → doğrudan numara sor. Arada ikinci bir
                # tablo basılmaz: eski akışta tablo iki kez çiziliyor, ikinci
                # çizim üstteki satırları ekrandan yukarı kaydırıyordu.
                while True:
                    _ekran_temizle()
                    _spin("tarama başlıyor…")
                    cihazlar = tara()
                    _gizli = getattr(btcore.tara, "son_gizli", 0)
                    if _gizli:
                        w(f"  {C.YL}{_gizli} cihaz listeden gizli{C.R} "
                          f"{C.D}— Ayarlar → gizli listesi ile geri al{C.R}")
                    if not cihaz_sec(cihazlar):
                        break
            elif s == "2":
                if not cihazlar:
                    _spin("önce tarama…")
                    cihazlar = tara()
                cihaz_sec(cihazlar)
            elif s == "3":
                st, ad = btcore.adaptor_durumu()
                w(f"  durum  : {C.WH}{st}{C.R}")
                w(f"  adaptör: {C.D}{ad}{C.R}")
                if st != "On" and _sor("açmayı dene? [e/h]").lower() in ("e", "y", "evet"):
                    _spin("açılıyor…")
                    btcore.adaptor_ac()
                    st, ad = btcore.adaptor_durumu()
                    w(f"  sonuç  : {C.GR if st == 'On' else C.RD}{st}{C.R}")
            elif s == "4":
                varlik_ekrani()
            elif s == "5":
                kirilabilirlik_raporu()
            elif s == "6":
                ayar_menusu()
            elif s == "7":
                kayitli_cihazlar()
            elif s.isdigit() and 1 <= int(s) <= len(cihazlar):
                if islem_menusu(cihazlar[int(s) - 1]):
                    cihazlar.pop(int(s) - 1)
    except KeyboardInterrupt:
        w(f"\n\n  {C.D}kesildi{C.R}\n")
        return 130
    except _GirisBitti:
        w(f"\n\n  {C.D}giriş kapandı, çıkılıyor{C.R}\n")
        return 0
    except Exception as e:
        # Beklenmedik hata: traceback'i göster, ama pencereden bilgi kaçmasın.
        w(f"\n  {C.RD}beklenmedik hata{C.R}: {type(e).__name__}: {str(e)[:160]}")
        import traceback
        w(f"  {C.D}{traceback.format_exc(limit=4)}{C.R}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
