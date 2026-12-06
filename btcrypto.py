#!/usr/bin/env python3
"""btcrypto — BLE sifreleme katmani analizi ve cozumleme.

Ne yapar
--------
1. Bir cihazin her karakteristigini tek tek okumayi dener, ATT hata kodlarindan
   gercek koruma seviyesini cikarir (duz metin / kimlik dogrulama / sifreleme).
2. Isletim sistemi seviyesinde eslestirme (bonding) baslatir. Basarili olursa
   sifreli ozellikler Windows'un anahtar deposu uzerinden acilir.
3. MiBeacon (Xiaomi 0xFE95) sifreli reklam yuklerini AES-128-CCM ile cozer —
   anahtar verilirse. Cozumun dogrulugu MIC ile kanitlanir; yanlis anahtar
   matematiksel olarak reddedilir.
4. Kirilabilirlik raporu: AES-128'in neden kirilamayacagini sayisal olarak
   gosterir ve gercekten ise yarayan yollari listeler.

Dogrulama (--selftest)
----------------------
Uretilen yapay bir vektor ile AES-CCM hattinin uctan uca dogru calistigini
kanitlar. Gercek cihaz anahtari olmadan yapilabilecek tek durust dogrulama budur.
"""
from __future__ import annotations

import os
import struct
import sys

# Cikti kodlamasi: Turkce Windows'ta varsayilan cp1254 olur ve blok/simge
# karakterleri UnicodeEncodeError verir. Her zaman UTF-8'e sabitle.
for _akis in (sys.stdout, sys.stderr):
    try:
        _akis.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESCCM
    _AES_VAR = True
except ImportError:
    _AES_VAR = False

# ---------------------------------------------------------------------------
# ATT hata kodlari (Bluetooth Core Spec, Vol 3, Part F, 3.4.1.1)
# ---------------------------------------------------------------------------

ATT = {
    0x01: ("GEÇERSİZ_HANDLE", "geçersiz tutamaç"),
    0x02: ("OKUNAMAZ", "okunamaz"),
    0x03: ("YAZILAMAZ", "yazılamaz"),
    0x04: ("GEÇERSİZ_PDU", "geçersiz PDU"),
    0x05: ("KİMLİK_GEREKLİ", "kimlik doğrulama gerekli"),
    0x06: ("DESTEKLENMİYOR", "istek desteklenmiyor"),
    0x07: ("GEÇERSİZ_OFFSET", "geçersiz offset"),
    0x08: ("YETERSİZ_YETKİ", "yetki yetersiz"),
    0x09: ("Hazır değil", "hazır değil"),
    0x0A: ("ABONE_YOK", "abone bulunamadı"),
    0x0B: ("DİZİ_SINIRI", "dizi sınırı aşıldı"),
    0x0C: ("YETERSİZ_KAYNAK", "yetersiz kaynak"),
    0x0D: ("BOYUT_AŞILDI", "boyut aşıldı"),
    0x0E: ("KOPYALANMAMIŞ", "kopyalanmamış (bonding yok)"),
    0x0F: ("ŞİFRELEME_GEREKLİ", "şifreleme gerekli"),
    0x11: ("ANAHTAR_BOYUTU", "anahtar boyutu desteklenmiyor"),
    0x12: ("DEĞER_BOYUTU", "değer boyutu geçersiz"),
    0x15: ("ENGELSİZ_OKUNAMaz", "şifrelenmemiş okuma reddedildi"),
}

KORUMA_DUZ = "düz metin"
KORUMA_KIMLIK = "kimlik doğrulama"
KORUMA_SIFRE = "şifreleme"
KORUMA_YOK = "okunamaz"

SERVIS_ADI = {
    "0000180a": "cihaz bilgisi", "0000180f": "batarya", "0000181a": "ortam",
    "0000fe95": "MiBeacon (Xiaomi)", "0000fe9f": "MiBeacon 2",
    "ebe0ccb0": "Xiaomi özel", "fafafa00": "Xiaomi OTA/DFU",
    "8edffff0": "Xiaomi yapılandırma",
}

KARAKTER_ADI = {
    "00002a25": "seri no", "00002a26": "yazılım sürümü", "00002a27": "donanım sürümü",
    "00002a28": "yazılım revizyonu", "00002a29": "üretici", "00002a24": "model",
    "ebe0ccc1": "ölçüm verisi", "ebe0ccc4": "pil yüzdesi", "ebe0ccbe": "ölçüm anahtarı",
    "ebe0ccc7": "sıcaklık/h nem", "ebe0ccb7": "cihaz anahtarı",
    "00000010": "MiBeacon auth kanalı", "00000004": "MiBeacon sürüm",
}


def hata_kodu(e: Exception):
    """Bleak istisnasindan ATT hata kodunu cikar (mumkunse)."""
    for attr in ("err_code", "code", "status"):
        v = getattr(e, attr, None)
        if isinstance(v, int):
            return v
    s = str(e)
    for k, (ad, _) in ATT.items():
        if ad.lower() in s.lower():
            return k
    for kalip in ("Insufficient Authentication", "Authentication is required"):
        if kalip.lower() in s.lower():
            return 0x05
    for kalip in ("Insufficient Encryption", "not encrypted", "Encryption required"):
        if kalip.lower() in s.lower():
            return 0x0F
    if "NotPermitted" in s or "not permitted" in s.lower():
        return 0x08
    if "read is not supported" in s.lower() or "not supported" in s.lower():
        return 0x06
    return None


def koruma_seviyesi(e: Exception | None) -> str:
    if e is None:
        return KORUMA_DUZ
    k = hata_kodu(e)
    if k == 0x05:
        return KORUMA_KIMLIK
    if k in (0x0F, 0x15):
        return KORUMA_SIFRE
    if k == 0x0E:
        return "bonding gerekli"
    return KORUMA_YOK


def uuid_kisa(u: str) -> str:
    u = u.lower()
    return u[4:8] if u.endswith("-0000-1000-8000-00805f9b34fb") else u[:8]


def servis_etiketi(u: str) -> str:
    k = uuid_kisa(u)
    return SERVIS_ADI.get(k, "")


def karakter_etiketi(u: str) -> str:
    k = uuid_kisa(u)
    return KARAKTER_ADI.get(k, "")


# ---------------------------------------------------------------------------
# Karakteristik sondasi
# ---------------------------------------------------------------------------

async def _bul(mac: str, timeout: float = 30.0, deneme: int = 3):
    """Cihazi menzilde ara. Xiaomi termometreler ~10 sn'de bir yayin yapar,
    bu yuzden tek deneme yetmez."""
    from bleak import BleakScanner
    hedef = mac.upper()
    for i in range(deneme):
        d = await BleakScanner.find_device_by_filter(
            lambda dev, a: (dev.address or "").upper() == hedef,
            timeout=timeout)
        if d is not None:
            return d
    return None


def baglan_hazirla(mac: str):
    """Baglanti icin (cihaz, hata) dondur — tekrar denemeli."""
    import asyncio
    for i in range(3):
        try:
            d = asyncio.run(_bul(mac, timeout=20, deneme=1))
            if d is not None:
                return d, None
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"
    return None, "menzilde bulunamadı"


async def sonda(mac: str, dev=None, yazdir=None) -> list[dict]:
    """Her karakteristigi okumayi dene; koruma seviyesini raporla."""
    from bleak import BleakClient

    def y(s=""):
        if yazdir:
            yazdir(s)
        else:
            print(s, flush=True)

    if dev is None:
        dev = await _bul(mac)
        if dev is None:
            y("  cihaz bulunamadı (menzilde değil)")
            return []

    sonuc = []
    son_hata = None
    for deneme in range(2):
        try:
            async with BleakClient(dev, timeout=25) as cl:
                sonuc = await _sonda_ic(cl, y)
            break
        except Exception as e:
            son_hata = e
            if deneme == 0:
                y("  bağlantı kurulamadı, cihaz yeniden aranıyor…")
                yeni = await _bul(mac, timeout=20, deneme=2)
                if yeni is None:
                    break
                dev = yeni
                continue
    if sonuc:
        return sonuc
    if son_hata is not None:
        y(f"  bağlantı hatası: {type(son_hata).__name__}: {str(son_hata)[:70]}")
        y("  ipucu: cihaz uykuda olabilir — düğmesine basıp 10 sn içinde tekrar dene")
    return sonuc


async def _sonda_ic(cl, y) -> list[dict]:
    sonuc = []
    y(f"  bağlandı · MTU {getattr(cl, 'mtu_size', '?')}")
    for srv in cl.services:
        et = servis_etiketi(srv.uuid)
        y(f"\n  ┌ {srv.uuid[:8]}  {et}")
        for ch in srv.characteristics:
            kayit = {
                "uuid": ch.uuid, "ad": karakter_etiketi(ch.uuid),
                "props": list(ch.properties), "okundu": False,
                "veri": None, "koruma": "—", "hata": None,
            }
            if "read" in ch.properties:
                try:
                    v = await cl.read_gatt_char(ch)
                    kayit["okundu"] = True
                    kayit["veri"] = v.hex()
                    kayit["koruma"] = KORUMA_DUZ
                except Exception as e:
                    kayit["hata"] = f"{type(e).__name__}: {str(e)[:70]}"
                    kayit["koruma"] = koruma_seviyesi(e)
            else:
                kayit["koruma"] = "salt yazma/bildirim"
            sonuc.append(kayit)

            isaret = {"düz metin": "AÇIK ", "kimlik doğrulama": "KİMLİK",
                      "şifreleme": "ŞİFRE", "okunamaz": "HATA "}.get(
                kayit["koruma"], "  ·  ")
            ad = kayit["ad"] or uuid_kisa(ch.uuid)
            if kayit["okundu"]:
                y(f"  │ [{isaret}] {ad:<22} {kayit['veri'][:28]}")
            else:
                y(f"  │ [{isaret}] {ad:<22} {kayit['koruma']}")
    y("  └")
    return sonuc


def ozet(sonuc: list[dict]) -> dict:
    okunabilir = [r for r in sonuc if r["okundu"]]
    kimlik = [r for r in sonuc if r["koruma"] == KORUMA_KIMLIK]
    sifre = [r for r in sonuc if r["koruma"] == KORUMA_SIFRE]
    return {
        "toplam": len(sonuc), "acik": len(okunabilir),
        "kimlik": len(kimlik), "sifre": len(sifre),
        "korumali": len(kimlik) + len(sifre),
        "korumali_liste": [r["uuid"] for r in kimlik + sifre],
    }


# ---------------------------------------------------------------------------
# Eslestirme (bonding) — mesru anahtar edinme yolu
# ---------------------------------------------------------------------------

async def eslestir(mac: str, dev=None, yazdir=None) -> bool:
    """Windows uzerinden LE eslestirme baslat. Basariliysa anahtar depoya yazilir."""
    from bleak import BleakClient

    def y(s=""):
        if yazdir:
            yazdir(s)
        else:
            print(s, flush=True)

    if dev is None:
        dev = await _bul(mac)
        if dev is None:
            y("  cihaz bulunamadı")
            return False
    try:
        async with BleakClient(dev, timeout=25) as cl:
            if hasattr(cl, "pair"):
                y("  eşleştirme isteniyor (cihazda onay gerekebilir)…")
                ok = await cl.pair()
                y(f"  sonuç: {'başarılı' if ok else 'reddedildi'}")
                return bool(ok)
            y("  bu sürümde pair() yok")
    except Exception as e:
        y(f"  eşleştirme hatası: {type(e).__name__}: {str(e)[:90]}")
    return False


def bagli_anahtarlar() -> dict[str, str]:
    """Windows BTHPORT altinda kayitli LE anahtarlarini listele (ad, var/yok)."""
    try:
        import winreg
    except ImportError:
        return {}
    base = r"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices"
    out = {}
    try:
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base)
    except OSError:
        return {}
    i = 0
    while True:
        try:
            alt = winreg.EnumKey(k, i)
        except OSError:
            break
        i += 1
        mac = ":".join(alt[j:j + 2] for j in range(0, 12, 2)).upper()
        try:
            dk = winreg.OpenKey(k, alt + r"\Keys")
            n = winreg.QueryInfoKey(dk)[1]
            adlar = [winreg.EnumValue(dk, j)[0] for j in range(n)]
            if adlar:
                out[mac] = ",".join(adlar)
        except (FileNotFoundError, PermissionError):
            pass
    return out


# ---------------------------------------------------------------------------
# MiBeacon cozumleme
# ---------------------------------------------------------------------------

def _aday_nonce(layout: str, mac: bytes, pid: int, sayac: int) -> bytes:
    ters_mac = bytes(reversed(mac))
    if layout == "v2":       # MAC(ters) + pid(LE2) + sayac(1) + 000000
        return ters_mac + struct.pack("<H", pid) + bytes([sayac & 0xFF]) + b"\x00\x00\x00"
    if layout == "v4":       # pid(LE2) + sayac(LE4) + MAC(ters)  ... 12 bayt
        return struct.pack("<H", pid) + struct.pack("<I", sayac) + ters_mac
    if layout == "v5":       # MAC(ters) + pid(LE2) + sayac(LE4)
        return ters_mac + struct.pack("<H", pid) + struct.pack("<I", sayac)
    raise ValueError(layout)


def _aday_aad(layout: str, baslik: bytes) -> bytes | None:
    if layout == "v2":
        return baslik       # 11 bayt duz baslik
    if layout in ("v4", "v5"):
        return None
    raise ValueError(layout)


def mibeacon_coz(svc_data: bytes, anahtar: bytes, dene_hepsi: bool = True) -> dict | None:
    """AES-128-CCM ile MiBeacon yukunu coz. MIC dogrulamasi basarisizsa None.

    svc_data: 0xFE95 servis verisi (frame control ile baslar)
    anahtar : 16 bayt bind key / token
    """
    if not _AES_VAR:
        raise RuntimeError("cryptography kurulu değil")
    if len(svc_data) < 18:
        return None
    if len(anahtar) != 16:
        raise ValueError("anahtar 16 bayt olmalı")

    fc = struct.unpack("<H", svc_data[0:2])[0]
    pid = struct.unpack("<H", svc_data[2:4])[0]
    sayac = svc_data[4]
    mac = bytes(reversed(svc_data[5:11]))
    baslik = svc_data[0:11]
    govde = svc_data[11:]

    if len(govde) < 4:
        return None

    duzenler = ["v2", "v5", "v4"] if dene_hepsi else ["v2"]
    for d in duzenler:
        nonce = _aday_nonce(d, mac, pid, sayac)
        aad = _aday_aad(d, baslik)
        for tag_len in (4,):
            try:
                aes = AESCCM(anahtar, tag_length=tag_len)
                duz = aes.decrypt(nonce, govde, aad)
            except Exception:
                continue
            return {
                "frame_control": fc, "product_id": pid, "sayac": sayac,
                "mac": ":".join(f"{b:02X}" for b in mac),
                "duzen": d, "duz_metin": duz.hex(), "uzunluk": len(duz),
            }
    return None


def mibeacon_selftest() -> tuple[bool, str]:
    """Yapay vektor ile AES-CCM hattini uctan uca dogrula."""
    if not _AES_VAR:
        return False, "cryptography yok"
    anahtar = bytes(range(16))
    mac = bytes.fromhex("A4C13862F83A")
    pid = 0x055B
    sayac = 23
    duz = bytes.fromhex("f0004800")           # yapay yuk
    baslik = struct.pack("<H", 0x5858) + struct.pack("<H", pid) + bytes([sayac]) \
        + bytes(reversed(mac))
    nonce = _aday_nonce("v2", mac, pid, sayac)
    ct = AESCCM(anahtar, tag_length=4).encrypt(nonce, duz, baslik)
    paket = baslik + ct
    r = mibeacon_coz(paket, anahtar)
    if r is None:
        return False, "cozum basarisiz"
    if r["duz_metin"] != duz.hex():
        return False, f"yanlis duz metin: {r['duz_metin']}"
    # yanlis anahtar reddedilmeli
    yanlis = mibeacon_coz(paket, bytes([0xFF] * 16))
    if yanlis is not None:
        return False, "yanlis anahtar kabul edildi (MIC calismiyor)"
    return True, f"OK · duzen={r['duzen']} · düz={r['duz_metin']} · yanlış anahtar reddedildi"


# ---------------------------------------------------------------------------
# Kirilabilirlik raporu
# ---------------------------------------------------------------------------

def entropi_raporu() -> str:
    """AES-128 kaba kuvvetinin neden imkansiz oldugunu sayisal goster."""
    kombinasyon = 2 ** 128
    satirlar = []
    satirlar.append(f"  AES-128 anahtar uzayı : 2^128 = {kombinasyon:.3e} olasılık")
    for ad, hiz in (("tek CPU çekirdeği", 1e6), ("yüksek seviye GPU", 1e9),
                    ("varsayımsal 10.000 GPU çiftliği", 1e13),
                    ("teorik sınır (tüm gezegen)", 1e20)):
        saniye = kombinasyon / hiz
        yil = saniye / 3.156e7
        evren = yil / 1.38e10
        if yil > 1e6:
            satirlar.append(f"  {ad:<34}: {yil:.2e} yıl  ({evren:.1e} × evren yaşı)")
        else:
            satirlar.append(f"  {ad:<34}: {yil:.2e} yıl")
    satirlar.append("")
    satirlar.append("  Sonuç: anahtar uzayı taranamaz. Doğru anahtar olmadan")
    satirlar.append("  AES-128-CCM çözülemez — bu bir yazılım eksikliği değil,")
    satirlar.append("  matematiğin kendisi. Gerçek yollar aşağıda.")
    return "\n".join(satirlar)


YOLLAR = [
    ("1", "Düz metin GATT", "Cihaz şifreleme uygulamıyorsa veri zaten açıktır.",
     "Doğrudan okuma — en sık işe yarayan yol."),
    ("2", "Eşleştirme (bonding)", "Just Works eşleştirme PIN istemez; anahtar "
     "Windows deposuna yazılır ve şifreli özellikler açılır.",
     "pair() + sonrasında yeniden sonda."),
    ("3", "Bind key edinme", "MiBeacon reklamları AES anahtarı ister. Anahtar "
     "cihaza bağlanma anında uygulamaya verilir; Xiaomi bulut hesabından alınabilir.",
     "Hesap girişi gerektirir — kullanıcı yapar."),
    ("4", "Alternatif firmware", "LYWSD03MMC gibi cihazlarda pvvx/ATC yazılımı "
     "şifrelemeyi tamamen kaldırır, ölçümleri düz metin yayınlar.",
     "OTA DFU ile yazılır; geri dönüş mümkün. Cihazı değiştirir."),
    ("5", "Zayıf yapılandırma", "Bazı firmware'ler yönetici komutlarını "
     "kimlik istemeden kabul eder (TV 8001 API gibi).",
     "Uç nokta taraması."),
]


def yollar_raporu() -> str:
    out = []
    for no, ad, aciklama, nasil in YOLLAR:
        out.append(f"  [{no}] {ad}")
        out.append(f"      {aciklama}")
        out.append(f"      → {nasil}")
        out.append("")
    return "\n".join(out).rstrip()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _cli(argv: list[str]) -> int:
    if "--selftest" in argv:
        ok, mesaj = mibeacon_selftest()
        print(("✓ " if ok else "✗ ") + mesaj)
        return 0 if ok else 1
    if "--entropi" in argv:
        print(entropi_raporu())
        return 0
    if "--yollar" in argv:
        print(yollar_raporu())
        return 0
    if "--anahtarlar" in argv:
        a = bagli_anahtarlar()
        print(f"kayıtlı LE anahtarı olan cihaz: {len(a)}")
        for m, v in a.items():
            print(f"  {m}  {v}")
        return 0
    if "--sonda" in argv:
        import asyncio
        mac = argv[argv.index("--sonda") + 1]
        s = asyncio.run(sonda(mac))
        print()
        print(f"  özet: {ozet(s)}")
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
