#!/usr/bin/env python3
"""BT Konsol — masaüstü arayüz köprüsü (pywebview).

Mimari
------
Mevcut çekirdek olduğu gibi kullanılır; bu dosya SADECE köprüdür:

    btcore.py    tarama, ayarlar, isim çözümleme, varlık, WOL
    btcrypto.py  şifreleme sondası, entropi, eşleştirme
    bttv.py      Samsung TV kumandası
    btui.py      ← bu dosya: JS <-> Python köprüsü
    ui/index.html arayüz

Kurallar
--------
- İş mantığı buraya YAZILMAZ. btcore/btcrypto/bttv neyi yapıyorsa o çağrılır.
  Arayüz katmanı çekirdeği taklit etmeye başlarsa iki ayrı doğru oluşur.
- Her metot JSON'a çevrilebilir sözlük döndürür; hata fırlatmaz, {"hata": ...}.
  Köprüden fırlayan istisna JS tarafında sessizce yutuluyor ve arayüz donuyor.
- Ağır işler (tarama, sonda, eşleştirme) ayrı iş parçacığında çalışır; yoksa
  WebView donar ve "yanıt vermiyor" penceresi çıkar.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import threading
import time
from datetime import datetime

# ---------------------------------------------------------------------------
# GİRDİ DOĞRULAMA
# JS tarafı güvenilmez kabul edilir: DevTools açıksa (F12) veya arayüz
# dosyası değiştirilmişse `pywebview.api.<metot>()` doğrudan çağrılabilir.
# Her değer Windows API'sine gitmeden önce burada süzülür.
# ---------------------------------------------------------------------------

_MAC_KALIBI = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")


class GirdiHatasi(ValueError):
    pass


def mac_dogrula(mac) -> str:
    """'AA:BB:CC:DD:EE:FF' biçimine zorla. Geçersizse GirdiHatasi."""
    if not isinstance(mac, str):
        raise GirdiHatasi("MAC metin olmalı")
    # strip() satır sonunu sessizce yutar — önce ham değerde kontrol et,
    # yoksa "AA:BB:CC:DD:EE:FF\n" gibi kirli girdi geçer.
    if mac != mac.strip():
        raise GirdiHatasi(f"MAC baş/son boşluk içeriyor: {mac!r}")
    m = mac.upper().replace("-", ":")
    if len(m) == 12 and ":" not in m:                 # AABBCCDDEEFF
        m = ":".join(m[i:i + 2] for i in range(0, 12, 2))
    if not _MAC_KALIBI.match(m):
        raise GirdiHatasi(f"geçersiz MAC: {mac!r}")
    return m


def sure_dogrula(deger, alt=3, ust=120, varsayilan=30) -> float:
    """Sayı dışı / NaN / sonsuz / aralık dışı süreleri reddet."""
    if deger is None or deger == "":
        return float(varsayilan)
    try:
        s = float(deger)
    except (TypeError, ValueError):
        raise GirdiHatasi(f"süre sayı olmalı, alınan: {deger!r}")
    if s != s or s in (float("inf"), float("-inf")):   # NaN / inf
        raise GirdiHatasi("süre geçersiz (NaN/sonsuz)")
    return float(max(alt, min(ust, s)))


def metin_dogrula(deger, azami=200, alan="metin") -> str:
    """Uzunluk ve tip sınırı — dosya adına/ayara yazılacak her metin için."""
    if deger is None:
        return ""
    if not isinstance(deger, str):
        raise GirdiHatasi(f"{alan} metin olmalı")
    t = deger.replace("\x00", "").strip()
    if len(t) > azami:
        raise GirdiHatasi(f"{alan} en fazla {azami} karakter olabilir")
    return t

# Arayüz klasörü bu dosyanın yanında
BURADA = os.path.dirname(os.path.abspath(__file__))
if BURADA not in sys.path:
    sys.path.insert(0, BURADA)


def _kaynak(rel: str) -> str:
    """Kaynağı bul: PyInstaller'da _MEIPASS, geliştirmede dosya yanı."""
    taban = getattr(sys, "_MEIPASS", BURADA)
    return os.path.join(taban, rel)

import btcore          # noqa: E402
import btcrypto        # noqa: E402

AYAR = btcore.Ayarlar()


def _calistir(coro):
    """Yeni bir olay döngüsünde coroutine çalıştır (pywebview iş parçacığında)."""
    try:
        return asyncio.run(coro)
    except RuntimeError:
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()


def _hata(e: Exception) -> dict:
    return {"hata": f"{type(e).__name__}: {e}"}


class Kopru:
    """JS tarafından `window.pywebview.api.<metot>(...)` ile çağrılır."""

    def __init__(self):
        # İlerleme günlüğü: JS `ilerleme()` ile sorgular.
        # pywebview'da Python'dan JS'e olay itmek pencere başına ayrı bir kanal
        # gerektiriyor; tek yönlü kuyruk + JS polling hem basit hem güvenilir.
        # (evaluate_js'i iş parçacığından çağırmak WebView2'de kilitleniyor.)
        self._kayit: list[dict] = []
        self._kilit = threading.Lock()

    # ------------------------------------------------------------ ilerleme

    def _yaz(self, mesaj: str, tur: str = "bilgi", yuzde: int | None = None):
        with self._kilit:
            self._kayit.append({
                "t": time.time(),
                "mesaj": mesaj,
                "tur": tur,          # bilgi | is | ok | uyari | hata
                "yuzde": yuzde,
            })
            if len(self._kayit) > 200:      # sınırsız büyümesin
                del self._kayit[:100]

    def ilerleme(self, son_indeks: int = 0) -> dict:
        """JS her ~350 ms'de çağırır. Yeni satırları ve o an çalışan işi döner."""
        with self._kilit:
            yeni = self._kayit[son_indeks:]
            return {
                "satirlar": yeni,
                "indeks": len(self._kayit),
                "mesgul": bool(getattr(self, "_mesgul", False)),
            }

    def temizle(self) -> dict:
        with self._kilit:
            self._kayit.clear()
        return {"basarili": True}

    # ---------------------------------------------------------------- durum

    def baslangic(self) -> dict:
        """Arayüz açılışında tek çağrı: adaptör, ayarlar, tanıdık cihazlar."""
        try:
            durum, ad = btcore.adaptor_durumu(taze=True)
        except Exception as e:
            durum, ad = "bilinmiyor", str(e)
        try:
            son = btcore.son_gorulenler(maks_dk=120)
        except Exception:
            son = []
        return {
            "adaptor": {"durum": durum, "ad": ad},
            "ayarlar": AYAR.veri if hasattr(AYAR, "veri") else {},
            "son_gorulenler": son,
            "surum": "2.0",
            "python": sys.version.split()[0],
        }

    def adaptor(self, taze: bool = False) -> dict:
        try:
            durum, ad = btcore.adaptor_durumu(taze=bool(taze))
            return {"durum": durum, "ad": ad}
        except Exception as e:
            return _hata(e)

    def adaptor_ac(self) -> dict:
        try:
            return {"basarili": bool(btcore.adaptor_ac())}
        except Exception as e:
            return _hata(e)

    # ---------------------------------------------------------------- tarama

    def tara(self, sure: int | None = None) -> dict:
        """Tek tarama. Cihazlar sozluk listesi olarak doner."""
        self._mesgul = True
        try:
            sure = sure_dogrula(sure, 3, 120,
                                float(AYAR.al("tarama_suresi") or 30))
            self._yaz(f"{sure:.0f} sn boyunca Bluetooth reklam paketleri dinleniyor…",
                      "is", 0)
            self._yaz("Adaptör hazır, tarama başladı", "bilgi", 10)
            cihazlar = btcore.tara(sure=sure, ayarlar=AYAR)
            self._yaz(f"{len(cihazlar)} cihaz yakalandı", "ok", 80)
            try:
                btcore.varlik_guncelle(cihazlar, AYAR)
            except Exception as e:
                self._yaz(f"Varlık geçmişi yazılamadı: {e}", "uyari", 90)
            self._yaz("Liste hazır", "ok", 100)
            return {
                "sure": sure,
                "cihazlar": [c.sozluk() | {"gizli": c.gizli, "bayat": c.bayat}
                             for c in cihazlar],
                "ozet": btcore.ozet_satiri(cihazlar),
                "zaman": datetime.now().strftime("%H:%M:%S"),
            }
        except Exception as e:
            self._yaz(f"Tarama başarısız: {type(e).__name__}: {e}", "hata", None)
            return _hata(e)
        finally:
            self._mesgul = False

    def son_gorulenler(self, dakika: int = 120) -> list:
        try:
            return btcore.son_gorulenler(maks_dk=float(dakika))
        except Exception as e:
            return [{"hata": str(e)}]

    def cihaz_bul(self, mac: str) -> dict:
        """Tek cihazın şu anki durumu (bağlanmadan)."""
        try:
            c = btcore.bul(mac, timeout=15.0, deneme=2)
            if not c:
                return {"bulundu": False}
            return {"bulundu": True, "cihaz": c.sozluk()}
        except Exception as e:
            return _hata(e)

    def pil(self, mac: str) -> dict:
        self._mesgul = True
        try:
            mac = mac_dogrula(mac)
            self._yaz(f"{mac} bağlanıyor (pil servisi 0x180F)…", "is", 20)
            v = btcore.pil_oku(mac)
            if v is None:
                self._yaz("Pil okunamadı — cihaz uyuyor ya da pil servisi sunmuyor", "uyari", 100)
            else:
                self._yaz(f"Pil: %{v}", "ok", 100)
            return {"pil": v}
        except Exception as e:
            self._yaz(f"Pil okuma hatası: {type(e).__name__}: {e}", "hata", None)
            return _hata(e)
        finally:
            self._mesgul = False

    def ad_oku(self, mac: str) -> dict:
        self._mesgul = True
        try:
            mac = mac_dogrula(mac)
            self._yaz(f"{mac} adı sorgulanıyor (GATT 0x2A00)…", "is", 40)
            ad = btcore.ad_oku(mac)
            self._yaz(f"Bildirilen ad: {ad or '(boş)'}", "ok", 100)
            return {"ad": ad}
        except Exception as e:
            self._yaz(f"Ad okuma hatası: {type(e).__name__}: {e}", "hata", None)
            return _hata(e)
        finally:
            self._mesgul = False

    def sinyal_izle(self, mac: str, sure: int = 20) -> dict:
        """RSSI örnekleri — arayüzde sparkline çizilir.

        find_device_by_address KULLANILMAZ: Apple/Android cihazlar MAC
        rastgeleleştirdiği için sabit adresle bulunamıyor ve sessizce sıfır
        örnek dönüyordu. Bunun yerine BleakScanner'ın advertisement callback'i
        ile tüm paketler dinlenir, hedef MAC'e ait olanlar toplanır.
        """
        self._mesgul = True
        try:
            sure = int(sure_dogrula(sure, 3, 120, 20))
            hedef = mac_dogrula(mac)
            self._yaz(f"{hedef} {sure} sn boyunca izleniyor…", "is", 15)
            self._yaz("Cihazlar MAC rastgeleleştirdiği için reklam paketleri dinleniyor", "bilgi", 30)
            async def topla():
                from bleak import BleakScanner
                ornekler, ad = [], None
                callback_hata = []

                def gorundu(cihaz, adv):
                    nonlocal ad, callback_hata
                    try:
                        if (cihaz.address or "").upper().replace("-", ":") != hedef:
                            return
                        # rssi BLEDevice'te DEĞİL, advertisement_data içinde
                        rssi = getattr(adv, "rssi", None)
                        if rssi is None:
                            rssi = getattr(cihaz, "rssi", None)
                        adi = getattr(adv, "local_name", None) or getattr(cihaz, "name", None)
                        if adi:
                            ad = adi
                        if rssi is not None:
                            ornekler.append({"t": round(time.time(), 2), "rssi": int(rssi)})
                    except Exception as e:      # callback hatası taramayı öldürmesin
                        callback_hata.append(f"{type(e).__name__}: {e}")

                async with BleakScanner(detection_callback=gorundu):
                    await asyncio.sleep(sure)

                return ornekler, ad, callback_hata

            ornekler, ad, chata = _calistir(topla())
            if not ornekler:
                self._yaz("Hiç reklam paketi yakalanamadı — cihaz uyuyor olabilir", "uyari", 100)
            else:
                iyi = max(o["rssi"] for o in ornekler)
                kotu = min(o["rssi"] for o in ornekler)
                self._yaz(f"{len(ornekler)} örnek toplandı ({iyi}…{kotu} dBm)", "ok", 100)
            return {"ornekler": ornekler, "ad": ad,
                    "en_iyi": max((o["rssi"] for o in ornekler), default=None),
                    "en_kotu": min((o["rssi"] for o in ornekler), default=None),
                    "sayi": len(ornekler),
                    "uyari": chata[:3] if chata else None}
        except Exception as e:
            self._yaz(f"Sinyal izleme hatası: {type(e).__name__}: {e}", "hata", None)
            return _hata(e)
        finally:
            self._mesgul = False

    # ---------------------------------------------------------------- ayarlar

    def ayarlar(self) -> dict:
        try:
            d = dict(AYAR.veri) if hasattr(AYAR, "veri") else {}
            return {"ayarlar": d}
        except Exception as e:
            return _hata(e)

    # JS'ten yalnızca bu anahtarlar yazılabilir. Beyaz liste olmadan
    # `pywebview.api.ayar_yaz('herhangi', ...)` ayar dosyasına sınırsız
    # anahtar ekleyebiliyordu (şişirme / bozma).
    _YAZILABILIR_AYARLAR = frozenset({
        "tarama_suresi", "gizli_goster", "tv_ip", "tv_port",
        "tv_mac", "ses_esigi", "otomatik_varlik",
    })

    def ayar_yaz(self, anahtar: str, deger) -> dict:
        try:
            if not isinstance(anahtar, str) or anahtar not in self._YAZILABILIR_AYARLAR:
                raise GirdiHatasi(f"yazılamaz ayar anahtarı: {anahtar!r}")
            if isinstance(deger, str):
                deger = metin_dogrula(deger, 64, anahtar)
            AYAR.yukle()
            return {"basarili": True, "ayarlar": dict(AYAR.veri)}
        except Exception as e:
            return _hata(e)

    def takma_ad(self, mac: str, ad: str) -> dict:
        try:
            mac = mac_dogrula(mac)
            ad = metin_dogrula(ad, 60, "takma ad")
            AYAR.takma_ayarla(mac, ad)
            AYAR.yukle()
            return {"basarili": True, "takma_adlar": dict(AYAR.al("takma_adlar") or {})}
        except Exception as e:
            return _hata(e)

    def gizle(self, mac: str, geri_al: bool = False) -> dict:
        try:
            mac = mac_dogrula(mac)
            AYAR.gizle(mac, not bool(geri_al))
            AYAR.yukle()
            return {"basarili": True, "gizli": list(AYAR.al("gizli") or [])}
        except Exception as e:
            return _hata(e)

    # ---------------------------------------------------------------- şifreleme

    def kirilabilirlik(self) -> dict:
        try:
            return {
                "entropi": btcrypto.entropi_raporu(),
                "yollar": btcrypto.yollar_raporu(),
                "anahtarlar": btcrypto.bagli_anahtarlar(),
            }
        except Exception as e:
            return _hata(e)

    def sonda(self, mac: str) -> dict:
        self._mesgul = True
        try:
            mac = mac_dogrula(mac)
            self._yaz(f"{mac} bağlanıyor…", "is", 10)
            self._yaz("Servisler ve karakteristikler sayılıyor…", "bilgi", 30)
            sonuc = _calistir(btcrypto.sonda(mac))
            self._yaz(f"{len(sonuc)} karakteristik denetlendi", "ok", 85)
            o = btcrypto.ozet(sonuc)
            acik = sum(1 for k in sonuc if not k.get("koruma") or k.get("koruma") == "yok")
            self._yaz(f"{acik} tanesi korumasız okunabildi", "uyari" if acik else "ok", 100)
            return {"karakteristikler": sonuc, "ozet": o}
        except Exception as e:
            self._yaz(f"Sonda başarısız: {type(e).__name__}: {e}", "hata", None)
            return _hata(e)
        finally:
            self._mesgul = False

    def eslestir(self, mac: str) -> dict:
        self._mesgul = True
        try:
            mac = mac_dogrula(mac)
            self._yaz(f"{mac} için eşleştirme başlatılıyor…", "is", 20)
            self._yaz("Windows eşleştirme penceresi açılıyorsa onaylaman gerekebilir", "uyari", 50)
            ok = bool(_calistir(btcrypto.eslestir(mac)))
            self._yaz("Eşleştirme tamam" if ok else "Eşleştirme yapılamadı", "ok" if ok else "hata", 100)
            return {"basarili": ok}
        except Exception as e:
            self._yaz(f"Eşleştirme hatası: {type(e).__name__}: {e}", "hata", None)
            return _hata(e)
        finally:
            self._mesgul = False

    # ---------------------------------------------------------------- Windows

    def teshis(self) -> dict:
        """Uygulamanın kendi sağlığını denetle. Bozuk olan varsa söyle."""
        bulgular = []

        def ekle(ad, durum, mesaj, cozum=""):
            bulgular.append({"ad": ad, "durum": durum,   # ok | uyari | hata
                             "mesaj": mesaj, "cozum": cozum})

        # 1) adaptör
        try:
            durum, ad = btcore.adaptor_durumu(taze=True)
            if str(durum).lower() in ("on", "açık", "acik"):
                ekle("Bluetooth adaptörü", "ok", f"Açık — {ad}")
            else:
                ekle("Bluetooth adaptörü", "hata", f"Kapalı ({durum})",
                     "Windows Ayarlar → Bluetooth ve cihazlar → Bluetooth'u aç")
        except Exception as e:
            ekle("Bluetooth adaptörü", "hata", f"Okunamadı: {e}",
                 "Sürücüyü veya Windows Bluetooth servisini kontrol et")

        # 2) isim veritabanı
        try:
            yol = os.path.join(btcore.VERI_DIR, "oui.tsv")
            if os.path.exists(yol):
                n = sum(1 for _ in open(yol, encoding="utf-8", errors="ignore"))
                ekle("İsim veritabanı", "ok", f"{n} kayıt yüklü")
            else:
                ekle("İsim veritabanı", "uyari",
                     f"Bulunamadı: {yol}",
                     "Cihazlar MAC üreticisiz görünecek; program çalışır ama isimler eksik")
        except Exception as e:
            ekle("İsim veritabanı", "uyari", f"Okunamadı: {e}")

        # 3) veri klasörü yazılabilir mi
        try:
            klasor = btcore.BLE_DIR
            os.makedirs(klasor, exist_ok=True)
            deneme = os.path.join(klasor, ".yazma-testi")
            with open(deneme, "w", encoding="utf-8") as f:
                f.write("x")
            os.remove(deneme)
            ekle("Veri klasörü", "ok", klasor)
        except Exception as e:
            ekle("Veri klasörü", "hata", f"Yazılamıyor: {e}",
                 "Ayarlar ve takma adlar kaydedilemez")

        # 4) ayar dosyası bozuk mu
        try:
            import json as _j
            p = os.path.join(btcore.BLE_DIR, "ayarlar.json")
            if os.path.exists(p):
                _j.load(open(p, encoding="utf-8"))
                ekle("Ayar dosyası", "ok", "Geçerli JSON")
            else:
                ekle("Ayar dosyası", "bilgi", "Henüz yok — ilk ayarda oluşacak")
        except Exception as e:
            ekle("Ayar dosyası", "hata", f"Bozuk: {e}",
                 "Dosyayı sil; program varsayılanlarla yeniden oluşturur")

        # 5) tarama gerçekten çalışıyor mu (3 sn kısa test)
        try:
            test = btcore.tara(sure=3, ayarlar=AYAR)
            if test:
                ekle("Tarama testi", "ok", f"3 sn'de {len(test)} cihaz görüldü")
            else:
                ekle("Tarama testi", "uyari", "3 sn'de cihaz görülmedi",
                     "Ortamda BLE cihazı olmayabilir; ya da adaptör tarama yapamıyor")
        except Exception as e:
            ekle("Tarama testi", "hata", f"Tarama çöktü: {e}",
                 "Adaptörü kapatıp aç; sürücü sorunu olabilir")

        # 6) WebView2
        try:
            import importlib.metadata as _md
            import webview  # noqa: F401
            try:
                sv = _md.version("pywebview")
            except Exception:
                sv = "?"
            ekle("Arayüz motoru", "ok", f"pywebview {sv} + WebView2")
        except Exception as e:
            ekle("Arayüz motoru", "hata", f"Yüklenemedi: {e}")

        # 7) paket bütünlüğü — exe olarak çalışırken dosyalar yerinde mi
        try:
            if getattr(sys, "frozen", False):
                eksik = [a for a in ("ui/index.html", "veri/oui.tsv")
                         if not os.path.exists(os.path.join(_kaynak(a).replace("/", os.sep)))]
                if eksik:
                    ekle("Paket bütünlüğü", "hata", f"Eksik dosya: {', '.join(eksik)}",
                         "Kurulum bozulmuş — programı yeniden kur")
                else:
                    ekle("Paket bütünlüğü", "ok", "Arayüz ve veri dosyaları yerinde")
            else:
                ekle("Paket bütünlüğü", "bilgi", "Kaynak koddan çalışıyor (exe değil)")
        except Exception as e:
            ekle("Paket bütünlüğü", "uyari", f"Denetlenemedi: {e}")

        # 8) yönetici izni — bazı işlemler (adaptör açma) yükseltme ister
        try:
            import ctypes
            yonetici = bool(ctypes.windll.shell32.IsUserAnAdmin())
            if yonetici:
                ekle("İzin düzeyi", "ok", "Yönetici olarak çalışıyor")
            else:
                ekle("İzin düzeyi", "bilgi", "Normal kullanıcı",
                     "Bluetooth'u programdan açmak için yönetici gerekebilir")
        except Exception as e:
            ekle("İzin düzeyi", "uyari", f"Okunamadı: {e}")

        # 9) TV yapılandırması
        try:
            ip = AYAR.al("tv_ip")
            if ip:
                import socket
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(1.5)
                try:
                    s.connect((ip, int(AYAR.al("tv_port") or 8001)))
                    ekle("TV bağlantısı", "ok", f"{ip}:8001 açık")
                except Exception:
                    ekle("TV bağlantısı", "bilgi",
                         f"{ip}:8001 yanıt vermiyor",
                         "TV kapalı olabilir; açmak için Wake-on-LAN denenir")
                finally:
                    s.close()
            else:
                ekle("TV bağlantısı", "bilgi", "Tanımlı değil")
        except Exception as e:
            ekle("TV bağlantısı", "uyari", str(e))

        hata = sum(1 for b in bulgular if b["durum"] == "hata")
        uyari = sum(1 for b in bulgular if b["durum"] == "uyari")
        return {"bulgular": bulgular, "hata": hata, "uyari": uyari,
                "saglikli": hata == 0}

    def kayitli_cihazlar(self) -> dict:
        try:
            kayitlar = btcore.bthport_kayitlari()
            anahtarlar = btcore.bagli_anahtarlar()
            out = []
            for mac, k in kayitlar.items():
                out.append({
                    "mac": mac,
                    "ad": k.get("Name") or k.get("name") or "",
                    "cod": k.get("COD"),
                    "uretici": k.get("ManufacturerId"),
                    "anahtar": mac in anahtarlar,
                })
            out.sort(key=lambda x: (x["ad"] or "zzz").lower())
            return {"kayitlar": out, "anahtar_sayisi": len(anahtarlar)}
        except Exception as e:
            return _hata(e)

    # ---------------------------------------------------------------- TV

    def tv_durum(self) -> dict:
        try:
            import bttv
            return bttv.durum(AYAR)
        except Exception as e:
            return _hata(e)

    def tv_ac(self) -> dict:
        try:
            import bttv
            return {"basarili": bool(bttv.ac(AYAR, sessiz=True, bekle=25))}
        except Exception as e:
            return _hata(e)

    def tv_kapat(self) -> dict:
        try:
            import bttv
            return {"basarili": bool(bttv.kapat(sessiz=True))}
        except Exception as e:
            return _hata(e)

    def tv_tus(self, tus: str, tekrar: int = 1) -> dict:
        try:
            import bttv
            return {"basarili": bool(bttv.tus_gonder(tus, tekrar=int(tekrar), sessiz=True))}
        except Exception as e:
            return _hata(e)

    # ---------------------------------------------------------------- varlık

    def kim_evde(self, dakika: int = 30) -> dict:
        try:
            g = btcore.son_gorulenler(maks_dk=float(dakika))
            return {"cihazlar": g, "sayi": len(g)}
        except Exception as e:
            return _hata(e)

    def gecmis(self, mac: str | None = None, gun: int = 7) -> dict:
        """Cihazın geçmiş görülmeleri — 'ne zaman evdeydi' sorusu için."""
        try:
            from datetime import timedelta
            mac = mac_dogrula(mac) if mac else None
            yol = os.path.join(btcore.BLE_DIR, "gecmis.csv")
            if not os.path.exists(yol):
                return {"kayitlar": [], "toplam": 0,
                        "not": "Henüz geçmiş dosyası yok"}
            sinir = datetime.now() - timedelta(days=max(1, min(int(gun), 365)))
            kayitlar = []
            import csv as _csv
            with open(yol, encoding="utf-8", errors="replace") as f:
                for satir in _csv.DictReader(f):
                    if mac and (satir.get("mac") or "").upper() != mac:
                        continue
                    try:
                        z = datetime.fromisoformat(satir.get("zaman") or "")
                    except ValueError:
                        continue
                    if z < sinir:
                        continue
                    kayitlar.append({"zaman": satir.get("zaman"),
                                     "mac": satir.get("mac"),
                                     "ad": satir.get("ad"),
                                     "rssi": satir.get("rssi"),
                                     "tip": satir.get("tip")})
            return {"kayitlar": kayitlar[-500:], "toplam": len(kayitlar),
                    "gun": gun}
        except Exception as e:
            return _hata(e)

    def cihaz_profili(self, mac: str) -> dict:
        """Tek cihaz için birleşik rapor: kimlik, geçmiş, pil, servisler."""
        self._mesgul = True
        try:
            mac = mac_dogrula(mac)
            self._yaz(f"{mac} profili hazırlanıyor…", "is", 20)
            profil = {"mac": mac, "takma_ad": (AYAR.al("takma_adlar") or {}).get(mac),
                      "gizli": mac in (AYAR.al("gizli") or [])}
            profil["uretici"] = btcore.oui_of(mac)
            profil["rastgele_mac"] = btcore.rastgele_mac_mi(mac)
            profil["oui_kaynak"] = btcore.oui_kaynak(mac)

            g = self.gecmis(mac, 30)
            kayitlar = g.get("kayitlar") or []
            profil["gecmis_sayi"] = len(kayitlar)
            if kayitlar:
                profil["ilk_gorulme"] = kayitlar[0].get("zaman")
                profil["son_gorulme"] = kayitlar[-1].get("zaman")
                rssiler = [int(k["rssi"]) for k in kayitlar
                           if (k.get("rssi") or "").lstrip("-").isdigit()]
                if rssiler:
                    profil["rssi_ort"] = round(sum(rssiler) / len(rssiler), 1)
                    profil["rssi_en_iyi"] = max(rssiler)
            self._yaz(f"{len(kayitlar)} geçmiş kaydı bulundu", "ok", 70)
            return {"profil": profil}
        except Exception as e:
            self._yaz(f"Profil hatası: {type(e).__name__}: {e}", "hata", None)
            return _hata(e)
        finally:
            self._mesgul = False

    def toplu_pil(self, maclar: list) -> dict:
        """Birden çok cihazın pilini sırayla oku.

        Tek tek denemek yerine burada toplanıyor: her bağlantı 1-3 sn sürüyor,
        arayüzde 10 cihaz için 10 ayrı tıklama gerekiyordu.
        """
        self._mesgul = True
        sonuc = {}
        try:
            if not isinstance(maclar, list):
                raise GirdiHatasi("MAC listesi bekleniyor")
            maclar = [mac_dogrula(m) for m in maclar[:15]]     # üst sınır
            for i, m in enumerate(maclar, 1):
                self._yaz(f"({i}/{len(maclar)}) {m} pil okunuyor…", "is",
                          int(100 * i / len(maclar)))
                try:
                    sonuc[m] = btcore.pil_oku(m)
                except Exception as e:
                    sonuc[m] = None
                    self._yaz(f"{m}: {type(e).__name__}: {e}", "uyari", None)
            bulunan = sum(1 for v in sonuc.values() if v is not None)
            self._yaz(f"{bulunan}/{len(maclar)} cihazdan pil okundu", "ok", 100)
            return {"piller": sonuc, "bulunan": bulunan, "denenen": len(maclar)}
        except Exception as e:
            self._yaz(f"Toplu pil hatası: {type(e).__name__}: {e}", "hata", None)
            return _hata(e)
        finally:
            self._mesgul = False

    # ---------------------------------------------------------------- dışa aktar

    def disa_aktar(self, bicim: str = "json", yol: str | None = None) -> dict:
        """Tarama sonucunu dosyaya yaz. Yol ve biçim doğrulanır."""
        self._mesgul = True
        try:
            if bicim not in ("json", "csv"):
                raise GirdiHatasi(f"desteklenmeyen biçim: {bicim!r}")
            self._yaz(f"Dışa aktarma başladı ({bicim.upper()})", "is", 10)
            sure = sure_dogrula(AYAR.al("tarama_suresi"), 3, 120, 20)
            cihazlar = btcore.tara(sure=sure, ayarlar=AYAR)
            self._yaz(f"{len(cihazlar)} cihaz toplandı, dosya yazılıyor…", "bilgi", 70)

            if yol:
                # Kullanıcı yol verdiyse uzantıyı ve klasörü biz belirleriz:
                # dışarıdan gelen ad ile rastgele yere yazılmasını engeller.
                klasor = os.path.dirname(os.path.abspath(yol)) or os.getcwd()
                ad = os.path.basename(yol)
                ad = re.sub(r"[^A-Za-z0-9._-]", "_", ad)[:80]
                if not ad.lower().endswith("." + bicim):
                    ad = f"{ad or 'bt-tarama'}.{bicim}"
                yol = os.path.join(klasor, ad)
            else:
                import tempfile
                yol = os.path.join(tempfile.gettempdir(),
                                   f"bt-tarama-{datetime.now():%Y%m%d-%H%M%S}.{bicim}")

            if bicim == "csv":
                n = btcore.csv_yaz(cihazlar, yol)
            else:
                btcore.json_yaz(cihazlar, yol)
                n = len(cihazlar)
            self._yaz(f"Yazıldı: {yol} ({n} kayıt)", "ok", 100)
            return {"basarili": True, "yol": yol, "kayit": n}
        except Exception as e:
            self._yaz(f"Dışa aktarma hatası: {type(e).__name__}: {e}", "hata", None)
            return _hata(e)
        finally:
            self._mesgul = False


def main() -> int:
    try:
        import webview
    except ImportError:
        print("pywebview kurulu değil. Kur: .v\\Scripts\\python.exe -m pip install pywebview",
              file=sys.stderr)
        return 1

    dizin = _kaynak("ui")
    indeks = os.path.join(dizin, "index.html")
    if not os.path.exists(indeks):
        print(f"arayüz bulunamadı: {indeks}", file=sys.stderr)
        return 1

    kopru = Kopru()
    pencere = webview.create_window(
        "BT Konsol",
        url=indeks,
        js_api=kopru,
        width=1240, height=820,
        min_size=(880, 600),
        background_color="#0b0d10",
        text_select=True,
    )

    def _baslat(w):
        # Arayüz hazır olduğunda ilk taramayı arka planda tetikle
        try:
            w.evaluate_js("window.__btHazir && window.__btHazir()")
        except Exception:
            pass

    webview.start(_baslat, pencere, debug=bool(os.environ.get("BT_DEBUG")),
                  gui="edgechromium")
    return 0


if __name__ == "__main__":
    sys.exit(main())
