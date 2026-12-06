#!/usr/bin/env python3
"""btcore — BT Konsol çekirdeği.

Tarama, cihaz modeli, isim çözümleme, kalıcı ayarlar, güç işlemleri,
dışa aktarma. Hem TUI (btmenu.py) hem CLI (btcli.py) bunu kullanır.

Tasarım kuralları
-----------------
* Çekirdek hiçbir zaman input() çağırmaz, ekrana süs basmaz.
  Geri bildirim `yazdir` callback'i ile verilir. Bu sayede cron içinde
  sessizce çalışabilir.
* Cihaz nesnesi taramadan sonra da geçerlidir: bağlantı gerektiğinde
  adres yeniden aranır (Windows'ta BLEDevice nesnesi tarama bitince ölür).
* Tüm durum %LOCALAPPDATA%\\hermes\\ble\\ altında JSON olarak tutulur.
"""
from __future__ import annotations

import asyncio
import csv
import json
import os
import sys
import re
import socket
import struct
import subprocess
import time
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Yollar
# ---------------------------------------------------------------------------

def _syspath_temizle() -> list[str]:
    """venv disindan sizan site-packages girdilerini sys.path'ten cikar.

    Sebep: baska bir uygulama (IDE, ajan ortami, global kurulum) PYTHONPATH
    ile yabanci bir `winrt` surumu sizdirirsa bleak'in WinRT arka ucu
    `AttributeError: module 'winrt.runtime._internals' has no attribute
    'load_projection'` ile olur — tarama hic baslamaz. `.cmd` sarmalayicilari
    PYTHONPATH'i temizliyor, ama `python btcli.py` diye dogrudan cagrildiginda
    ayni koruma yok. Burada venv disindaki site-packages yollari dusurulur.
    """
    if not sys.prefix or sys.prefix == getattr(sys, "base_prefix", sys.prefix):
        return []                       # venv degil, dokunma
    kok = os.path.normcase(os.path.abspath(sys.prefix))
    atilan = []
    for yol in list(sys.path):
        tam = os.path.normcase(os.path.abspath(yol or "."))
        if "site-packages" in tam and not tam.startswith(kok):
            try:
                sys.path.remove(yol)
            except ValueError:
                pass
            atilan.append(yol)
    return atilan


_SYS_PATH_ATILAN = _syspath_temizle()

BASE = os.path.expandvars(r"%LOCALAPPDATA%\hermes")

# Testler ve denemeler GERCEK ayar dosyasini bozmasin: HERMES_BLE_DIR ile
# ayri bir klasore yonlendirilebilir. Otomatik testler bunu kullanmak ZORUNDA.
BLE_DIR = os.environ.get("HERMES_BLE_DIR") or os.path.join(BASE, "ble")
AYAR_YOLU = os.path.join(BLE_DIR, "ayarlar.json")
DURUM_YOLU = os.path.join(BLE_DIR, "durum.json")
GECMIS_YOLU = os.path.join(BLE_DIR, "gecmis.csv")
TOKEN_YOLU = os.path.join(BLE_DIR, "tv-token.txt")


def _dizin():
    os.makedirs(BLE_DIR, exist_ok=True)


# ---------------------------------------------------------------------------
# Ayar deposu
# ---------------------------------------------------------------------------

VARSAYILAN_AYAR = {
    "tarama_suresi": 20,
    "min_rssi": -127,
    "sadece_bilinen": False,
    "gizli": [],
    "takma_adlar": {},
    "tv_ip": "",
    "tv_port": 8001,
    "tv_wifi_mac": "",
    "tv_ble_mac": "",
    "varlik_esigi_sn": 300,
    "sinyal_izleme_suresi": 30,
    "gecmis_yaz": False,
}


class Ayarlar:
    """JSON tabanlı kalıcı ayar deposu. Bozuk dosya sessizce sıfırlanır."""

    def __init__(self, yol: str = AYAR_YOLU):
        self.yol = yol
        self.veri = dict(VARSAYILAN_AYAR)
        self.yukle()

    def yukle(self):
        try:
            with open(self.yol, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                self.veri.update(d)
        except (OSError, json.JSONDecodeError):
            pass

    def kaydet(self) -> bool:
        _dizin()
        try:
            gecici = self.yol + ".tmp"
            with open(gecici, "w", encoding="utf-8") as f:
                json.dump(self.veri, f, ensure_ascii=False, indent=2, sort_keys=True)
            os.replace(gecici, self.yol)
            return True
        except OSError:
            return False

    def al(self, anahtar, varsayilan=None):
        return self.veri.get(anahtar, VARSAYILAN_AYAR.get(anahtar, varsayilan))

    def ayarla(self, anahtar, deger) -> bool:
        self.veri[anahtar] = deger
        return self.kaydet()

    # --- kısayollar ---------------------------------------------------------

    def takma(self, mac: str) -> str:
        return (self.veri.get("takma_adlar") or {}).get(mac.upper(), "")

    def takma_ayarla(self, mac: str, ad: str) -> bool:
        d = dict(self.veri.get("takma_adlar") or {})
        if ad:
            d[mac.upper()] = ad
        else:
            d.pop(mac.upper(), None)
        return self.ayarla("takma_adlar", d)

    def gizli_mi(self, mac: str) -> bool:
        return mac.upper() in {m.upper() for m in (self.veri.get("gizli") or [])}

    def gizle(self, mac: str, durum: bool = True) -> bool:
        s = {m.upper() for m in (self.veri.get("gizli") or [])}
        if durum:
            s.add(mac.upper())
        else:
            s.discard(mac.upper())
        return self.ayarla("gizli", sorted(s))


# ---------------------------------------------------------------------------
# Adres yardımcıları
# ---------------------------------------------------------------------------

_MAC_RE = re.compile(r"^[0-9A-F]{2}([:-]?)[0-9A-F]{2}(\1?[0-9A-F]{2}){4}$", re.I)


def mac_norm(s: str) -> str:
    """Her biçimi AA:BB:CC:DD:EE:FF'e çevir. Geçersizse boş döner."""
    if not s:
        return ""
    t = re.sub(r"[^0-9A-Fa-f]", "", s)
    if len(t) != 12:
        return ""
    return ":".join(t[i:i + 2] for i in range(0, 12, 2)).upper()


def mac_gecerli(s: str) -> bool:
    return bool(_MAC_RE.match((s or "").strip()))


# ---------------------------------------------------------------------------
# Windows kayıt defteri: eşleşmiş cihazlar
# ---------------------------------------------------------------------------

_OUI = {
    "A4:C1:38": "Xiaomi", "CC:20:AC": "Samsung", "FC:03:9F": "Samsung",
    "F8:E6:1A": "Samsung", "38:01:95": "Samsung", "84:38:38": "Samsung",
    "D0:03:DF": "Samsung", "00:1A:7D": "Telit", "F4:5E:AB": "Huawei",
    "44:5D:5E": "Huawei", "D8:3A:DD": "Raspberry Pi", "B8:27:EB": "Raspberry Pi",
    "58:2D:34": "Qingping", "E0:4F:43": "Ecofour", "48:87:2D": "Xiaomi",
    "7C:9E:BD": "Espressif", "24:0A:C4": "Espressif", "AC:67:B2": "Espressif",
    "D4:F5:47": "Google", "F8:8F:CA": "Google", "3C:28:6D": "Google",
    "44:07:0B": "Google", "94:EB:2C": "Google", "F4:F5:D8": "Google",
    "00:1E:C2": "Apple", "F0:18:98": "Apple", "AC:BC:32": "Apple",
    "58:7F:57": "Apple", "6C:19:C0": "Apple", "DC:2C:6E": "Apple",
    "00:62:6E": "Xiaomi", "64:B4:73": "Xiaomi", "78:11:DC": "Xiaomi",
    "C0:35:32": "Intel", "9C:B6:D0": "Rivet", "CC:4D:75": "Xiaomi",
    "50:5E:5C": "Marshall", "CF:3F:B9": "Marshall",
}

# Bluetooth Class of Device ana kategori kodları (24 bit, >> 8)
COD_TUR = {
    0x01: "bilgisayar", 0x02: "telefon", 0x03: "LAN erişim", 0x04: "ses/video",
    0x05: "çevre birimi", 0x06: "görüntüleme", 0x07: "giyilebilir",
    0x08: "oyuncak", 0x09: "sağlık",
}

# Üretici kimliği (Bluetooth SIG Company Identifier) — sık görülenler
MFG = {
    6: "Microsoft", 76: "Apple", 117: "Samsung", 70: "Samsung",
    93: "Xiaomi", 529: "Xiaomi", 2: "Intel", 15: "Broadcom",
    29: "Qualcomm", 224: "Google", 741: "Google", 65535: "test",
}


# ---------------------------------------------------------------------------
# Cihaz veritabanı (veri/ klasörü, `python veritabani.py --guncelle` üretir)
# ---------------------------------------------------------------------------

# PyInstaller'da dosyalar _MEIPASS altına açılır; __file__ oraya işaret etmez
_TABAN = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
VERI_DIR = os.path.join(_TABAN, "veri")
_VT: dict[str, dict] = {}


def _vt_yukle(ad: str) -> dict:
    """TSV → sözlük. Dosya yoksa boş sözlük (araç veritabanısız da çalışır)."""
    if ad in _VT:
        return _VT[ad]
    d: dict = {}
    yol = os.path.join(VERI_DIR, f"{ad}.tsv")
    try:
        with open(yol, encoding="utf-8", errors="replace") as f:
            for satir in f:
                k, _, v = satir.rstrip("\n").partition("\t")
                if k:
                    d[k] = v
    except OSError:
        pass
    _VT[ad] = d
    return d


def vt_var_mi() -> bool:
    return os.path.exists(os.path.join(VERI_DIR, "oui.tsv"))


def rastgele_mac_mi(mac: str) -> bool:
    """Yerel olarak atanmış (rastgele) MAC mi?

    Telefonlar ve modern kulaklıklar MAC'lerini gizlilik için rastgeleleştirir.
    Bu adresler IEEE kayıtlarında YOKTUR; OUI aramak yanlış üretici gösterir
    (ör. rastgele bir adres tesadüfen Samsung önekiyle başlayabilir).
    """
    h = (mac or "").replace("-", ":").replace(".", "").replace(":", "").upper()
    if len(h) < 2:
        return False
    try:
        ilk = int(h[:2], 16)
    except ValueError:
        return False
    return bool(ilk & 0x02)          # locally administered bit


def oui_kaynak(mac: str) -> str:
    """Bu ad 'elle' mi (küratörlü liste), 'IEEE' mi, yoksa ikisi de değil mi."""
    anahtar = (mac or "").upper().replace("-", ":")
    if anahtar[:8] in _OUI:
        return "elle"
    if rastgele_mac_mi(mac):
        return ""
    oui = _vt_yukle("oui")
    h = anahtar.replace(":", "")
    for n in (9, 7, 6):
        if len(h) >= n and h[:n] in oui:
            return "IEEE"
    return ""


def oui_of(mac: str) -> str:
    """MAC önekinden üretici/marka.

    Sıra önemli:
      1. Rastgele MAC  → boş (OUI aramak yanıltıcı olur)
      2. Elle yazılmış küratörlü liste → marka adı (Xiaomi gibi)
      3. IEEE veritabanı → genelde yonga üreticisi (Telink, Espressif…)

    Örnek: A4:C1:38 IEEE'de "Telink Semiconductor", ama bu MAC'i Xiaomi
    ürünleri kullanır; küratörlü liste markayı verir ve o daha işe yarar.
    """
    anahtar = (mac or "").upper().replace("-", ":")
    if rastgele_mac_mi(anahtar):
        return ""
    elle = _OUI.get(anahtar[:8], "")
    if elle:
        return elle
    oui = _vt_yukle("oui")
    h = anahtar.replace(":", "")
    for n in (9, 7, 6):                      # en özel önek önce
        if len(h) >= n and h[:n] in oui:
            return oui[h[:n]]
    return ""


def sig_uretici(cid) -> str:
    """Bluetooth SIG Company Identifier → şirket adı."""
    if cid is None:
        return ""
    try:
        return _vt_yukle("sig").get(str(int(cid)), "")
    except (TypeError, ValueError):
        return ""


def uuid_listesi(adv) -> list[str]:
    """Reklam paketindeki tüm servis UUID'leri.

    Windows/bleak bu listeyi `service_uuids` yerine `service_data` anahtarları
    içinde veriyor (Xiaomi MiBeacon FE95 böyle geliyor). İkisini birleştirmezsek
    cihazların servis bilgisi hep boş görünür.
    """
    out: list[str] = []
    for alan in ("service_uuids", "service_data"):
        try:
            deger = getattr(adv, alan, None) or []
            anahtarlar = deger.keys() if hasattr(deger, "keys") else deger
            for u in anahtarlar:
                u = str(u).lower()
                if u not in out:
                    out.append(u)
        except Exception:
            pass
    return out


def servis_adi(uuid: str) -> str:
    """16-bit servis UUID → ad ('FE95' → 'Xiaomi (üye)')."""
    u = (uuid or "").lower().replace("0x", "")
    if len(u) >= 8 and u.startswith("0000"):
        u = u[4:8]                           # 0000fe95-0000-1000-... → fe95
    elif len(u) > 4:
        return ""
    return _vt_yukle("servis").get(u.upper(), "")


def uretici_coz(mac: str, adv=None, kayit: dict | None = None) -> str:
    """En iyi üretici tahmini: OUI → SIG company id → Windows kaydı."""
    ad = oui_of(mac)
    if ad:
        return ad
    # Reklam paketindeki manufacturer data: ilk 2 bayt SIG company id
    try:
        md = getattr(adv, "manufacturer_data", None) or {}
        for cid in md.keys():
            s = sig_uretici(cid)
            if s:
                return s
    except Exception:
        pass
    if kayit and kayit.get("mfg"):
        s = sig_uretici(kayit["mfg"])
        if s:
            return s
    if kayit and kayit.get("uretici"):
        return kayit["uretici"]
    return ""


def bthport_kayitlari() -> dict[str, dict]:
    """Windows'un bildiği Bluetooth cihazları: {MAC: {ad, cod, mfg, tur}}.

    HKLM okuması yönetici gerektirmez (Keys alt anahtarı hariç).
    """
    sonuc: dict[str, dict] = {}
    try:
        import winreg
    except ImportError:
        return sonuc
    yol = r"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices"
    try:
        kok = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, yol)
    except OSError:
        return sonuc

    i = 0
    while True:
        try:
            alt = winreg.EnumKey(kok, i)
        except OSError:
            break
        i += 1
        mac = mac_norm(alt)
        if not mac:
            continue
        kayit = {"ad": "", "cod": None, "mfg": None, "tur": ""}
        try:
            sk = winreg.OpenKey(kok, alt)
            n = winreg.QueryInfoKey(sk)[1]
            for j in range(n):
                try:
                    ad, deger, _ = winreg.EnumValue(sk, j)
                except OSError:
                    continue
                if ad == "Name" and isinstance(deger, bytes):
                    kayit["ad"] = deger.rstrip(b"\x00").decode("utf-8", "replace").strip()
                elif ad == "COD" and isinstance(deger, int):
                    kayit["cod"] = deger
                elif ad == "ManufacturerId" and isinstance(deger, int):
                    kayit["mfg"] = deger
        except OSError:
            pass
        if kayit["cod"]:
            kayit["tur"] = COD_TUR.get((kayit["cod"] >> 8) & 0x1F, "")
        if kayit["mfg"] in MFG and not oui_of(mac):
            kayit["uretici"] = MFG[kayit["mfg"]]
        sonuc[mac] = kayit
    return sonuc


def bagli_anahtarlar() -> dict[str, str]:
    """LE eşleşme anahtarı olan cihazlar (SYSTEM yetkisi gerekir; yoksa boş)."""
    try:
        import winreg
    except ImportError:
        return {}
    yol = r"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices"
    out = {}
    try:
        kok = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, yol)
    except OSError:
        return out
    i = 0
    while True:
        try:
            alt = winreg.EnumKey(kok, i)
        except OSError:
            break
        i += 1
        mac = mac_norm(alt)
        if not mac:
            continue
        try:
            dk = winreg.OpenKey(kok, alt + r"\Keys")
            n = winreg.QueryInfoKey(dk)[1]
            adlar = []
            for j in range(n):
                try:
                    adlar.append(winreg.EnumValue(dk, j)[0])
                except OSError:
                    pass
            if adlar:
                out[mac] = ",".join(adlar)
        except (FileNotFoundError, PermissionError, OSError):
            pass
    return out


# ---------------------------------------------------------------------------
# Servis / tür tanıma
# ---------------------------------------------------------------------------

SVC = {
    "0000180f": "batarya", "00001809": "sıcaklık", "0000181a": "ortam",
    "0000181c": "kullanıcı", "0000180d": "kalp", "00001812": "HID",
    "0000180a": "cihaz bilgisi", "0000fe95": "Xiaomi MiBeacon",
    "0000fe9f": "Google", "0000fd6f": "temas izleme", "0000fef5": "Apple",
    "0000feaa": "Eddystone", "0000181d": "tartı", "0000181b": "vücut",
    "0000fe59": "Nordic DFU", "0000febe": "Tile", "0000fd5a": "Samsung",
    "0000fd69": "Samsung", "0000ffb7": "Xiaomi", "0000fee0": "Xiaomi",
    "0000fe26": "Amazon", "00001813": "sağlık", "0000181e": "aktivite",
    "0000fe65": "Suunto", "0000fd3d": "AirDrop",
}

TIP_ADI = {
    "tv": "Televizyon", "sensor": "Sıcaklık/nem", "scale": "Tartı",
    "audio": "Ses cihazı", "phone": "Telefon", "pc": "Bilgisayar",
    "wearable": "Giyilebilir", "robot": "Robot süpürge",
    "cevre": "Çevre birimi", "oyuncak": "Oyuncak",
    "apple": "Apple cihazı", "chip": "Çipli cihaz", "": "—",
}


def svc_names(adv) -> list[str]:
    out = []
    for u in (getattr(adv, "service_uuids", None) or []):
        k = u.lower().replace("-0000-1000-8000-00805f9b34fb", "")
        nm = SVC.get(k[:8], "")
        if nm and nm not in out:
            out.append(nm)
    return out


# Ünlü markaların tipik ürün aileleri — ad bilinmese de marka biliniyorsa
# kullanıcıya hangi cihaz olduğunu tahmin etmede yardımcı olur.
MARKA_AILESI = {
    "Apple": "Apple cihazı", "Samsung": "Samsung cihazı",
    "Xiaomi": "Xiaomi cihazı", "Huawei": "Huawei cihazı",
    "Google": "Google cihazı", "Sony": "Sony cihazı",
    "JBL": "JBL hoparlör/kulaklık", "Bose": "Bose ses cihazı",
    "Marshall": "Marshall hoparlör", "Roborock": "Roborock robot süpürge",
    "Dreame": "Dreame robot süpürge", "Garmin": "Garmin saat",
    "Fitbit": "Fitbit bileklik", "Amazfit": "Amazfit saat",
    "Espressif": "ESP32 tabanlı cihaz", "Telink": "Telink çipli cihaz",
    "Realtek": "Realtek çipli cihaz", "Nordic": "Nordic çipli cihaz",
    "Tile": "Tile takip cihazı", "Bosch": "Bosch cihazı",
    "Philips": "Philips cihazı", "LG": "LG cihazı", "Logitech": "Logitech çevre birimi",
    "Microsoft": "Microsoft cihazı", "Intel": "Intel cihazı",
}

# 16-bit servis UUID → tip
SERVIS_TIP = {
    "181D": "scale", "181B": "sensor", "181A": "sensor", "1815": "sensor",
    "1809": "sensor", "180F": "sensor", "1812": "audio", "110B": "audio",
    "110A": "audio", "1108": "audio", "1844": "audio",
    "180D": "wearable", "1809": "sensor", "1810": "sensor",
    "1812": "audio", "1816": "sensor", "181C": "sensor", "181E": "sensor",
    "1843": "sensor", "1814": "wearable",
}

_AD_ANAHTAR = {
    "tv": ("tv", "television", "[tv]", "oled", "qled", "bravia", "webos", "tizen"),
    "scale": ("scale", "tarti", "tartı", "s400", "weight"),
    "sensor": ("lywsd", "miaomiaoce", "thermo", "sensor", "temp", "humid",
               "aqara", "qingping", "hue", "yeelight", "lifx", "bulb", "lamp"),
    "audio": ("buds", "headphone", "speaker", "minor", "airpods", "soundbar",
              "marshall", "jbl", "bose", "sonos", "wh-", "wf-", "freebuds",
              "soundcore", "anker", "beats", "echo", "homepod", "audio"),
    "phone": ("phone", "galaxy s", "galaxy a", "pixel", "redmi", "poco",
              "iphone", "ipad", "oneplus", "oppo", "vivo", "honor", "xperia"),
    "wearable": ("mi band", "watch", "band", "amazfit", "gtr", "gts", "fitbit",
                 "garmin", "fenix", "forerunner", "versa", "charge"),
    "robot": ("roborock", "qrevo", "dreame", "vacuum", "ecovacs", "deebot",
              "roomba", "irobot", "s7", "s8"),
    "pc": ("desktop", "laptop", "thinkpad", "ideapad", "macbook", "surface"),
}


def _anlamsiz_ad(ad: str) -> bool:
    """'0102000000', 'BLE', '0' gibi ad yerine geçmeyen yayın adlarını ayıkla."""
    a = (ad or "").strip()
    if len(a) < 3:
        return True
    if a.upper() in ("BLE", "NULL", "N/A", "UNKNOWN", "NONE"):
        return True
    return a.isdigit()


def tip_tahmin(mac: str, ad: str, adv, kayit: dict | None = None,
               vendor: str = "") -> str:
    """Cihaz tipini tahmin et: önce ad, sonra servis UUID, sonra marka/kayıt."""
    nm = (ad or "").lower()
    for tip, anahtarlar in _AD_ANAHTAR.items():
        if any(k in nm for k in anahtarlar):
            return tip

    sv = uuid_listesi(adv)
    for u in sv:
        kisa = u.replace("0x", "")
        if len(kisa) >= 8 and kisa.startswith("0000"):
            kisa = kisa[4:8]
        t = SERVIS_TIP.get(kisa.upper())
        if t:
            return t
    # Xiaomi MiBeacon (FE95) / Samsung (FD5A) / Apple (FD6F sürekli ölçüm)
    kat = " ".join(sv)
    if "fd5a" in kat or "fd69" in kat:
        return "tv"
    if "fe95" in kat:
        return "sensor"
    if "fe9f" in kat or "fd6f" in kat:
        return "sensor"
    if "febe" in kat or "fe07" in kat:
        return "audio"

    if kayit and kayit.get("tur"):
        t = kayit["tur"]
        esle = {"ses/video": "audio", "telefon": "phone", "giyilebilir": "wearable",
                "bilgisayar": "pc", "çevre birimi": "cevre", "sağlık": "sensor",
                "oyuncak": "oyuncak", "görüntüleme": "cevre"}
        if t in esle:
            return esle[t]

    # Marka biliniyorsa kaba tahmin (Apple cihazı çoğunlukla telefon/saat/kulaklık)
    v = (vendor or "").lower()
    if "apple" in v:
        return "apple"
    if "espressif" in v or "telink" in v or "nordic" in v or "realtek" in v:
        return "chip"
    return ""


# ---------------------------------------------------------------------------
# Sinyal yardımcıları
# ---------------------------------------------------------------------------

def mesafe(rssi) -> str:
    """Log-distance path loss: tx=-59 dBm @1m, n=2.

    DİKKAT: Bu formül açık alan içindir. Ev içinde duvar, gövde ve yansıma
    yüzünden 10 dB'ye kadar sapma olur — yani "28 m" gerçekte 5 m olabilir.
    Bu yüzden -80 dBm'in altında metre uydurmuyoruz, kaba bant veriyoruz.
    """
    if rssi is None or rssi < -120:
        return "—"
    # Zayıf sinyalde mesafe tahmini güvenilmez: bant göster.
    if rssi <= -85:
        return "çok zayıf"
    if rssi <= -78:
        return "zayıf"
    d = 10 ** ((-59 - rssi) / 20.0)
    d = max(0.15, min(20, d))
    if d < 0.5:
        return "<0.5 m"
    if d < 1:
        return f"~{d*100:.0f} cm"
    if d < 10:
        return f"~{d:.1f} m"
    return "~10 m+"


def sinyal_bar(rssi, genislik: int = 4) -> str:
    if rssi is None:
        return "░" * genislik
    if rssi >= -55:
        dolu = genislik
    elif rssi >= -67:
        dolu = max(1, genislik - 1)
    elif rssi >= -78:
        dolu = max(1, genislik - 2)
    elif rssi >= -88:
        dolu = 1
    else:
        dolu = 0
    return "█" * dolu + "░" * (genislik - dolu)


_SPARK = "▁▂▃▄▅▆▇█"


def sparkline(degerler: list[float]) -> str:
    """RSSI geçmişini tek satır grafiğe çevir (zayıf→güçlü)."""
    v = [x for x in degerler if x is not None]
    if not v:
        return ""
    lo, hi = min(v), max(v)
    if hi - lo < 3:                      # dar aralık: mutlak ölçeğe göre çiz
        return "".join(_SPARK[min(7, max(0, int((x + 100) / 8)))] for x in v)
    return "".join(_SPARK[min(7, max(0, int((x - lo) / (hi - lo) * 7)))] for x in v)


# ---------------------------------------------------------------------------
# Cihaz modeli
# ---------------------------------------------------------------------------

class Cihaz:
    """Bir BLE cihazının tarama anlık görüntüsü + zenginleştirilmiş bilgi."""

    __slots__ = ("mac", "ad", "rssi", "rssi_gecmis", "adv", "dev", "tip",
                 "vendor", "takma", "pil", "eslesmis", "gizli", "son_gorulme",
                 "bayat")

    def __init__(self, mac, ad="", rssi=None, adv=None, dev=None,
                 tip="", vendor="", takma="", eslesmis=False, gizli=False):
        self.mac = mac
        self.ad = ad or ""
        self.rssi = rssi
        self.rssi_gecmis: list[float] = [rssi] if rssi is not None else []
        self.adv = adv
        self.dev = dev
        self.tip = tip
        self.vendor = vendor
        self.takma = takma
        self.pil = None
        self.eslesmis = eslesmis
        self.gizli = gizli
        self.son_gorulme = datetime.now()
        # True ise cihaz BU taramada yayın yapmadı; son görülme kaydından geldi.
        self.bayat = False

    @property
    def etiket(self) -> str:
        if self.takma:
            return self.takma
        if self.ad and not _anlamsiz_ad(self.ad):
            return self.ad
        if self.vendor:
            # Aynı markadan 11 cihaz olabiliyor (Apple…); MAC kuyruğu olmadan
            # satırlar birbirinden ayırt edilemiyor.
            return f"{self.vendor} …{self.mac[-5:].replace(':', '')}"
        return "rastgele MAC" if rastgele_mac_mi(self.mac) else "bilinmeyen"

    @property
    def rssi_ort(self):
        v = [x for x in self.rssi_gecmis if x is not None]
        return sum(v) / len(v) if v else None

    @property
    def servisler(self) -> list[str]:
        """Bilinen servis adları: önce kendi tablomuz, sonra SIG veritabanı."""
        out = svc_names(self.adv) if self.adv else []
        for u in (uuid_listesi(self.adv) if self.adv else []):
            ad = servis_adi(str(u))
            if ad:
                ad = ad.replace(" (üye)", "")
                if ad not in out:
                    out.append(ad)
        return out

    def sozluk(self) -> dict:
        return {
            "mac": self.mac, "ad": self.etiket, "ham_ad": self.ad,
            "rssi": self.rssi, "rssi_ort": round(self.rssi_ort, 1) if self.rssi_ort else None,
            "mesafe": mesafe(self.rssi), "tip": self.tip,
            "vendor": self.vendor, "pil": self.pil,
            "eslesmis": self.eslesmis, "servisler": self.servisler,
            "son_gorulme": self.son_gorulme.isoformat(timespec="seconds"),
        }

    def __repr__(self):
        return f"<Cihaz {self.mac} {self.etiket!r} {self.rssi}>"


# ---------------------------------------------------------------------------
# Tarama
# ---------------------------------------------------------------------------

async def tara_async(sure: float = 20, ayarlar: Ayarlar | None = None,
                     ilerleme=None) -> list[Cihaz]:
    """BLE taraması. ilerleme(sayi, kalan_sn) callback'i her turda çağrılır."""
    from bleak import BleakScanner

    ayarlar = ayarlar or Ayarlar()
    kayitlar = bthport_kayitlari()
    gorulen: dict[str, dict] = {}

    def cb(dev, adv):
        mac = mac_norm(dev.address or "")
        if not mac:
            return
        r = adv.rssi if adv.rssi is not None else None
        k = gorulen.get(mac)
        if k is None:
            gorulen[mac] = {"dev": dev, "adv": adv, "ad": dev.name or adv.local_name or "",
                            "rssi": r, "gecmis": [r] if r else []}
        else:
            if dev.name or adv.local_name:
                k["ad"] = dev.name or adv.local_name
            if r is not None:
                k["rssi"] = r
                k["gecmis"].append(r)
                k["gecmis"] = k["gecmis"][-40:]
            k["dev"] = dev
            k["adv"] = adv

    sc = BleakScanner(detection_callback=cb)
    await sc.start()
    t0 = time.time()
    try:
        while time.time() - t0 < sure:
            if ilerleme:
                try:
                    ilerleme(len(gorulen), max(0.0, sure - (time.time() - t0)))
                except Exception:
                    pass
            await asyncio.sleep(0.15)
    finally:
        await sc.stop()

    min_rssi = ayarlar.al("min_rssi", -127)
    sadece_bilinen = bool(ayarlar.al("sadece_bilinen", False))
    cihazlar: list[Cihaz] = []
    gizli_sayisi = [0]
    for mac, k in gorulen.items():
        kayit = kayitlar.get(mac) or {}
        ad = k["ad"] or kayit.get("ad", "")
        vendor = uretici_coz(mac, k["adv"], kayit)
        c = Cihaz(
            mac=mac, ad=ad, rssi=k["rssi"], adv=k["adv"], dev=k["dev"],
            tip=tip_tahmin(mac, ad, k["adv"], kayit, vendor),
            vendor=vendor,
            takma=ayarlar.takma(mac),
            eslesmis=mac in kayitlar,
            gizli=ayarlar.gizli_mi(mac),
        )
        c.rssi_gecmis = k["gecmis"]
        if c.rssi is None:
            continue
        if c.rssi < min_rssi:
            continue
        if c.gizli:
            gizli_sayisi[0] += 1
            continue
        if sadece_bilinen and not (c.eslesmis or c.takma):
            continue
        cihazlar.append(c)

    cihazlar.sort(key=lambda x: x.rssi or -999, reverse=True)
    tara.son_gizli = gizli_sayisi[0]      # cagiran taraf "N cihaz gizli" diyebilsin

    # Son görülme kaydını HER taramada tazele. Önceden bu yalnızca "kim evde"
    # ekranında yazılıyordu; sonuç: bir cihazın "son görülme"si saatler
    # öncesinde kalıyor ve "az önce buradaydı" bilgisi kayboluyordu.
    try:
        simdi = time.time()
        durum = durum_yukle()
        for c in cihazlar:
            eski_k = durum.get(c.mac) or {}
            durum[c.mac] = {
                "ad": c.etiket, "rssi": c.rssi, "son": simdi,
                "ilk": eski_k.get("ilk", simdi), "tip": c.tip,
            }
        durum_kaydet(durum)
    except Exception:
        pass                              # kayıt başarısızsa tarama bozulmasın

    return cihazlar


def tara(sure: float | None = None, ayarlar: Ayarlar | None = None,
         ilerleme=None) -> list[Cihaz]:
    ayarlar = ayarlar or Ayarlar()
    if sure is None:
        sure = ayarlar.al("tarama_suresi", 20)
    try:
        return asyncio.run(tara_async(sure, ayarlar, ilerleme))
    except KeyboardInterrupt:
        return []


# ---------------------------------------------------------------------------
# Bağlantı: cihazı yeniden bul
# ---------------------------------------------------------------------------

async def bul_async(mac: str, timeout: float = 20.0, deneme: int = 3):
    from bleak import BleakScanner
    hedef = mac_norm(mac)
    for _ in range(deneme):
        d = await BleakScanner.find_device_by_filter(
            lambda dev, a: mac_norm(dev.address or "") == hedef, timeout=timeout)
        if d is not None:
            return d
    return None


def bul(mac: str, timeout: float = 20.0, deneme: int = 2):
    try:
        return asyncio.run(bul_async(mac, timeout, deneme))
    except KeyboardInterrupt:
        return None


async def pil_oku_async(mac: str, dev=None) -> int | None:
    """Pil seviyesi. Önce standart 0x2A19, sonra Xiaomi özel 0xEBE0CCC4."""
    from bleak import BleakClient
    ADAYLAR = (
        "00002a19-0000-1000-8000-00805f9b34fb",   # standart batarya
        "ebe0ccc4-7a0a-4b0c-8a1a-6ff2997da3a6",   # Xiaomi pil yüzdesi
    )
    if dev is None:
        dev = await bul_async(mac)
        if dev is None:
            return None
    try:
        async with BleakClient(dev, timeout=20) as cl:
            for u in ADAYLAR:
                try:
                    v = await cl.read_gatt_char(u)
                except Exception:
                    continue
                if v and 0 <= v[0] <= 100:
                    return int(v[0])
    except Exception:
        return None
    return None


def pil_oku(mac: str, dev=None) -> int | None:
    try:
        return asyncio.run(pil_oku_async(mac, dev))
    except KeyboardInterrupt:
        return None


async def ad_oku_async(mac: str, dev=None) -> str:
    """0x2A00 cihaz adı karakteristiği — reklamda isim yoksa."""
    from bleak import BleakClient
    UUID = "00002a00-0000-1000-8000-00805f9b34fb"
    if dev is None:
        dev = await bul_async(mac)
        if dev is None:
            return ""
    try:
        async with BleakClient(dev, timeout=20) as cl:
            v = await cl.read_gatt_char(UUID)
            return v.decode("utf-8", "replace").strip()
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Ağ: TV
# ---------------------------------------------------------------------------


def ad_oku(mac: str, dev=None) -> str:
    """Senkron sarmalayici — CLI/kron icin."""
    try:
        return asyncio.run(ad_oku_async(mac, dev))
    except RuntimeError:
        return ""

def tv_online(ip: str = None, port: int = None, timeout: float = 1.5,
              ayarlar: Ayarlar | None = None) -> bool:
    ayarlar = ayarlar or Ayarlar()
    ip = ip or ayarlar.al("tv_ip")
    port = port or ayarlar.al("tv_port", 8001)
    s = socket.socket()
    s.settimeout(timeout)
    try:
        return s.connect_ex((ip, port)) == 0
    except OSError:
        return False
    finally:
        s.close()


def wol(mac: str, ip: str | None = None, tekrar: int = 3) -> bool:
    """Wake-on-LAN magic packet. MAC her biçimde verilebilir."""
    m = mac_norm(mac)
    if not m:
        return False
    try:
        mac_b = bytes(int(x, 16) for x in m.split(":"))
    except ValueError:
        return False
    paket = b"\xff" * 6 + mac_b * 16
    hedefler = ["255.255.255.255"]
    if ip:
        hedefler.append(".".join(ip.split(".")[:3]) + ".255")
    ok = False
    for _ in range(tekrar):
        for h in hedefler:
            for port in (9, 7):
                try:
                    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    s.sendto(paket, (h, port))
                    s.close()
                    ok = True
                except OSError:
                    pass
        time.sleep(0.3)
    return ok


# ---------------------------------------------------------------------------
# Adaptör durumu (WinRT radyo API)
# ---------------------------------------------------------------------------

_RADYO_PS = r"""
[Windows.Devices.Radios.Radio,Windows.Devices.Radios,ContentType=WindowsRuntime] | Out-Null
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$m = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
$t = $m.MakeGenericMethod([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$task = $t.Invoke($null, @([Windows.Devices.Radios.Radio]::GetRadiosAsync()))
$task.Wait(7000) | Out-Null
$bt = $task.Result | Where-Object { $_.Kind -eq [Windows.Devices.Radios.RadioKind]::Bluetooth } | Select-Object -First 1
if ($bt) { "$($bt.State)|$($bt.Name)" } else { "YOK|-" }
"""

_PNP_PS = ("(Get-PnpDevice -Class Bluetooth -Status OK | "
           "Where-Object {$_.FriendlyName -like '*Bluetooth Adapter*'} | "
           "Select-Object -First 1).FriendlyName")

_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _powershell_yolu() -> str:
    """PATH kısıtlı olsa bile PowerShell'i bul (zamanlanmış görevlerde PATH dar olur)."""
    adaylar = [
        os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                     "System32", "WindowsPowerShell", "v1.0", "powershell.exe"),
        "powershell",
    ]
    for a in adaylar:
        if os.path.isabs(a):
            if os.path.isfile(a):
                return a
        else:
            return a
    return "powershell"


def _ps(betik: str, timeout: int = 20) -> str:
    try:
        r = subprocess.run([_powershell_yolu(), "-NoProfile", "-NonInteractive", "-Command", betik],
                           capture_output=True, text=True, timeout=timeout,
                           creationflags=_NO_WIN)
        return (r.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


_ADAPTOR_CACHE: dict = {"t": 0.0, "v": None}


def adaptor_durumu(taze: bool = False, ttl: float = 45.0) -> tuple[str, str]:
    """('On'|'Off'|'YOK'|'HATA', ad). PowerShell çağrısı pahalı — 45s önbellek."""
    if not taze and _ADAPTOR_CACHE["v"] and (time.time() - _ADAPTOR_CACHE["t"]) < ttl:
        return _ADAPTOR_CACHE["v"]
    v = _adaptor_durumu_ham()
    _ADAPTOR_CACHE["v"] = v
    _ADAPTOR_CACHE["t"] = time.time()
    return v


def _adaptor_durumu_ham() -> tuple[str, str]:
    out = _ps(_RADYO_PS, 25)
    for satir in reversed(out.splitlines()):
        if "|" in satir:
            st, _, nm = satir.partition("|")
            st = st.strip()
            nm = nm.strip()
            if nm.lower() in ("bluetooth", "", "-"):
                nm = _ps(_PNP_PS, 15) or nm
            return st, nm
    nm = _ps(_PNP_PS, 15)
    return ("On" if nm else "HATA"), nm or "-"


def adaptor_ac() -> bool:
    betik = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bt-on.ps1")
    if not os.path.exists(betik):
        return False
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive",
                            "-ExecutionPolicy", "Bypass", "-File", betik],
                           capture_output=True, text=True, timeout=45,
                           creationflags=_NO_WIN)
        out = (r.stdout or "").lower()
        return "acildi" in out or "zaten acik" in out
    except (OSError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------------------
# Varlık takibi (kim evde)
# ---------------------------------------------------------------------------

def durum_yukle() -> dict:
    try:
        with open(DURUM_YOLU, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def durum_kaydet(d: dict) -> bool:
    _dizin()
    try:
        with open(DURUM_YOLU, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        return True
    except OSError:
        return False



def son_gorulenler(maks_dk: float = 30.0) -> list[dict]:
    """Son `maks_dk` dakika içinde görülen AMA şu an yayın yapmayan cihazlar.

    Neden gerekli: BLE yayını gönüllüdür. Bir cihaz 30 saniyelik tek bir
    taramada paket göndermezse listeden tamamen düşer — kullanıcı "cihaz yok"
    sanır. Oysa adresi bilinen cihaza bağlanmak için yayın gerekmez; Windows
    doğrudan sayfa açar. Bu yüzden son görülenleri "bayat" olarak listeye
    geri koyuyoruz.
    """
    d = durum_yukle()
    simdi = time.time()
    cikti: list[dict] = []
    for mac, k in d.items():
        son = k.get("son")
        if not son:
            continue
        yas_dk = (simdi - float(son)) / 60.0
        if yas_dk > maks_dk:
            continue
        ad = (k.get("ad") or "").strip()
        tip = k.get("tip") or ""
        takma = ""
        try:
            takma = Ayarlar().takma_al(mac) or ""
        except Exception:
            takma = ""
        # 62 kayıtlı MAC'in çoğu rastgele telefon/beacon çöpü. Bayat listeye
        # yalnızca GERÇEKTEN tanıdığımız cihazlar girer: takma adı olan ya da
        # türü belirlenmiş olan. "0102000000" gibi anlamsız yerel adlar girmez.
        ANLAMLI = {"tv", "sensor", "scale", "audio", "wearable", "robot"}
        if not takma and tip not in ANLAMLI:
            continue
        cikti.append({"mac": mac, "ad": ad, "tip": tip, "takma": takma,
                      "rssi": k.get("rssi"), "yas_dk": yas_dk})
    cikti.sort(key=lambda x: x["yas_dk"])
    return cikti


def varlik_guncelle(cihazlar: list[Cihaz], ayarlar: Ayarlar) -> dict:
    """Mevcut taramayı durum dosyasıyla karşılaştır.

    Dönen: {"gelen": [...], "giden": [...], "kayip": [...], "bilinen": n}
    """
    esik = int(ayarlar.al("varlik_esigi_sn", 300))
    simdi = time.time()
    eski = durum_yukle()
    yeni: dict[str, dict] = {}
    for c in cihazlar:
        eski_kayit = eski.get(c.mac) or {}
        yeni[c.mac] = {
            "ad": c.etiket, "rssi": c.rssi,
            "son": simdi, "ilk": eski_kayit.get("ilk", simdi),
            "tip": c.tip,
        }
    # artık görünmeyenler: son görülme zamanını koru
    for mac, k in eski.items():
        if mac not in yeni and isinstance(k, dict):
            yeni[mac] = k

    gelen, giden, kayip = [], [], []
    for mac, k in yeni.items():
        once = mac in eski
        taze = (simdi - float(k.get("son", 0))) <= esik
        if not once and taze:
            gelen.append((mac, k.get("ad") or mac))
        elif once and not taze:
            giden.append((mac, k.get("ad") or mac))
    gorunen = {c.mac for c in cihazlar}
    for mac, k in yeni.items():
        if mac in gorunen:
            continue
        if (simdi - float(k.get("son", 0))) > esik:
            kayip.append((mac, k.get("ad") or mac))

    durum_kaydet(yeni)
    return {"gelen": gelen, "giden": sorted(set(giden)), "kayip": sorted(set(kayip)),
            "bilinen": len(yeni), "gorunen": len(cihazlar)}


# ---------------------------------------------------------------------------
# Dışa aktarma
# ---------------------------------------------------------------------------

def json_yaz(cihazlar: list[Cihaz], yol: str | None = None) -> str:
    d = {
        "zaman": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "adet": len(cihazlar),
        "cihazlar": [c.sozluk() for c in cihazlar],
    }
    metin = json.dumps(d, ensure_ascii=False, indent=2)
    if yol:
        _dizin()
        with open(yol, "w", encoding="utf-8") as f:
            f.write(metin)
    return metin


def _csv_guvenli(deger):
    """CSV formül enjeksiyonunu engelle.

    Cihaz adı/üreticisi BLE reklam paketinden gelir — yani KONTROL EDİLEMEZ
    dış girdi. Saldırgan `=cmd|'/c calc'!A1` adlı sahte bir cihaz yayınlarsa,
    CSV'yi Excel'de açan kişide formül çalışır. Baştaki =,+,-,@,TAB,CR
    karakterlerini tırnakla etkisizleştir.
    """
    if deger is None:
        return ""
    s = str(deger)
    if s[:1] in ("=", "+", "-", "@", "\t", "\r", "\n"):
        return "'" + s
    return s


def csv_yaz(cihazlar: list[Cihaz], yol: str) -> int:
    _dizin()
    alanlar = ["mac", "ad", "rssi", "rssi_ort", "mesafe", "tip", "vendor",
               "pil", "eslesmis", "son_gorulme"]
    with open(yol, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=alanlar, extrasaction="ignore")
        wr.writeheader()
        for c in cihazlar:
            row = c.sozluk()
            row["servisler"] = ",".join(row.get("servisler") or [])
            wr.writerow({k: _csv_guvenli(v) for k, v in row.items()})
    return len(cihazlar)


def gecmise_ekle(cihazlar: list[Cihaz]) -> None:
    """Uzun vadeli kayıt: gecmis.csv. Tekrar eden satır yazmaz."""
    _dizin()
    yeni = not os.path.exists(GECMIS_YOLU)
    zaman = datetime.now().isoformat(timespec="seconds")
    with open(GECMIS_YOLU, "a", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        if yeni:
            wr.writerow(["zaman", "mac", "ad", "rssi", "tip"])
        for c in cihazlar:
            wr.writerow([zaman, c.mac, c.etiket, c.rssi, c.tip])


# ---------------------------------------------------------------------------
# Sesli/ görsel yardımcılar (TUI dışında da kullanılabilir)
# ---------------------------------------------------------------------------

def ozet_satiri(cihazlar: list[Cihaz]) -> str:
    bilinen = sum(1 for c in cihazlar if c.eslesmis or c.takma)
    return (f"{len(cihazlar)} cihaz · {bilinen} tanıdık · "
            f"{len(cihazlar) - bilinen} yeni")
