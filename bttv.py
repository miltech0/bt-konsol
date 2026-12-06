#!/usr/bin/env python3
"""bttv — Samsung TV kontrolü (8002 uzaktan kumanda kanalı + Wake-on-LAN).

Kanal: wss://<ip>:8002/api/v2/channels/samsung.remote.control
İlk bağlantıda TV ekranında "İzin ver" penceresi çıkar; onaylanınca token
döner ve token dosyaya yazılır. Sonraki bağlantılar sessizce açılır.

Token yoksa:  bttv.py pair
Kullan:       bttv.py ac | kapat | durum | tus KEY_VOLUP
"""
from __future__ import annotations

import base64
import json
import os
import socket
import ssl
import struct
import sys

# Cikti kodlamasi: Turkce Windows'ta varsayilan cp1254 olur ve blok/simge
# karakterleri UnicodeEncodeError verir. Her zaman UTF-8'e sabitle.
for _akis in (sys.stdout, sys.stderr):
    try:
        _akis.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
import time

import btcore

APP_NAME = "Hermes"
PORT = 8002

# Sık kullanılan tuş kodları (Samsung uzaktan kumanda API'si)
TUSLAR = {
    "guc": "KEY_POWER", "kapat": "KEY_POWER",
    "ses+": "KEY_VOLUP", "ses-": "KEY_VOLDOWN", "sessiz": "KEY_MUTE",
    "kanal+": "KEY_CHUP", "kanal-": "KEY_CHDOWN",
    "yukari": "KEY_UP", "asagi": "KEY_DOWN", "sol": "KEY_LEFT",
    "sag": "KEY_RIGHT", "ok": "KEY_ENTER", "geri": "KEY_RETURN",
    "menu": "KEY_MENU", "home": "KEY_HOME", "kaynak": "KEY_SOURCE",
    "oynat": "KEY_PLAY", "duraklat": "KEY_PAUSE", "dur": "KEY_STOP",
    "ileri": "KEY_FF", "geri_sar": "KEY_REWIND",
    "info": "KEY_INFO", "cikis": "KEY_EXIT", "guide": "KEY_GUIDE",
    "kirmizi": "KEY_RED", "yesil": "KEY_GREEN",
    "sari": "KEY_YELLOW", "mavi": "KEY_BLUE",
}

_TV = None


# ---------------------------------------------------------------------------
# WebSocket çerçeve yardımcıları (harici bağımlılık yok)
# ---------------------------------------------------------------------------

def _handshake(ip: str, port: int, path: str, timeout: float = 10.0):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    raw = socket.create_connection((ip, port), timeout=timeout)
    s = ctx.wrap_socket(raw, server_hostname=ip)
    key = base64.b64encode(os.urandom(16)).decode()
    req = (f"GET {path} HTTP/1.1\r\n"
           f"Host: {ip}:{port}\r\n"
           "Upgrade: websocket\r\n"
           "Connection: Upgrade\r\n"
           f"Sec-WebSocket-Key: {key}\r\n"
           "Sec-WebSocket-Version: 13\r\n\r\n")
    s.sendall(req.encode())
    resp = b""
    while b"\r\n\r\n" not in resp:
        parca = s.recv(4096)
        if not parca:
            break
        resp += parca
    bas, _, kalan = resp.partition(b"\r\n\r\n")
    return s, bas.decode("utf-8", "replace"), kalan


def _cerceve_oku(s, buf: bytes = b""):
    def ihtiyac(n):
        nonlocal buf
        while len(buf) < n:
            c = s.recv(8192)
            if not c:
                raise ConnectionError("bağlantı kapandı")
            buf += c

    ihtiyac(2)
    b1, b2 = buf[0], buf[1]
    opcode = b1 & 0x0F
    maskeli = bool(b2 & 0x80)
    uzunluk = b2 & 0x7F
    idx = 2
    if uzunluk == 126:
        ihtiyac(4)
        uzunluk = struct.unpack(">H", buf[2:4])[0]
        idx = 4
    elif uzunluk == 127:
        ihtiyac(10)
        uzunluk = struct.unpack(">Q", buf[2:10])[0]
        idx = 10
    mask = None
    if maskeli:
        ihtiyac(idx + 4)
        mask = buf[idx:idx + 4]
        idx += 4
    ihtiyac(idx + uzunluk)
    yuk = buf[idx:idx + uzunluk]
    buf = buf[idx + uzunluk:]
    if mask:
        yuk = bytes(c ^ mask[i % 4] for i, c in enumerate(yuk))
    return opcode, yuk.decode("utf-8", "replace"), buf


def _cerceve_yaz(s, metin: str):
    veri = metin.encode()
    bas = bytearray([0x81])
    n = len(veri)
    if n < 126:
        bas.append(0x80 | n)
    elif n < 65536:
        bas.append(0x80 | 126)
        bas += struct.pack(">H", n)
    else:
        bas.append(0x80 | 127)
        bas += struct.pack(">Q", n)
    mask = os.urandom(4)
    bas += mask
    s.sendall(bytes(bas) + bytes(c ^ mask[i % 4] for i, c in enumerate(veri)))


# ---------------------------------------------------------------------------
# Token yönetimi
# ---------------------------------------------------------------------------

def token_oku() -> str:
    try:
        with open(btcore.TOKEN_YOLU, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def token_yaz(tok: str) -> None:
    os.makedirs(os.path.dirname(btcore.TOKEN_YOLU), exist_ok=True)
    with open(btcore.TOKEN_YOLU, "w", encoding="utf-8") as f:
        f.write(tok.strip())


class TvHatasi(Exception):
    pass


# ---------------------------------------------------------------------------
# Bağlantı
# ---------------------------------------------------------------------------

class Tv:
    def __init__(self, ip: str = None, ad: str = APP_NAME, sessiz: bool = False):
        self.ayar = btcore.Ayarlar()
        self.ip = ip or self.ayar.al("tv_ip")
        self.ad = ad
        self.sessiz = sessiz
        self.s = None
        self.buf = b""
        self.token = token_oku()

    def yaz(self, *a):
        if not self.sessiz:
            print(*a, flush=True)

    # --- ham bağlantı -------------------------------------------------------

    def _yol(self) -> str:
        ad = base64.b64encode(self.ad.encode()).decode()
        y = f"/api/v2/channels/samsung.remote.control?name={ad}"
        if self.token:
            y += f"&token={self.token}"
        return y

    def baglan(self, bekleme: float = 6.0) -> bool:
        try:
            self.s, bas, self.buf = _handshake(self.ip, PORT, self._yol())
        except OSError as e:
            raise TvHatasi(f"TV'ye ulaşılamadı ({self.ip}:{PORT}) — {e}")
        if "101" not in bas.split("\r\n")[0]:
            raise TvHatasi(f"WebSocket reddedildi: {bas.split(chr(13))[0]}")

        self.s.settimeout(bekleme)
        bitis = time.time() + bekleme
        while time.time() < bitis:
            try:
                _op, mesaj, self.buf = _cerceve_oku(self.s, self.buf)
            except (socket.timeout, ConnectionError):
                break
            try:
                d = json.loads(mesaj)
            except json.JSONDecodeError:
                continue
            ev = d.get("event", "")
            if ev == "ms.channel.connect":
                veri = d.get("data") or {}
                if veri.get("token"):
                    if veri["token"] != self.token:
                        token_yaz(veri["token"])
                        self.token = veri["token"]
                        self.yaz("  token kaydedildi")
                return True
            if ev == "ms.channel.unauthorized":
                raise TvHatasi("yetkisiz — TV ekranındaki 'İzin ver' penceresini onayla, "
                               "sonra tekrar dene")
        self.s.settimeout(None)
        return True          # mesaj gelmese de kanal açık olabilir

    def kapat(self):
        if self.s:
            try:
                self.s.close()
            except OSError:
                pass
            self.s = None

    # --- komut --------------------------------------------------------------

    def tus(self, kod: str, tekrar: int = 1) -> bool:
        if self.s is None:
            self.baglan()
        komut = {
            "method": "ms.remote.control",
            "params": {
                "Cmd": "Click",
                "DataOfCmd": kod,
                "Option": "false",
                "TypeOfRemote": "SendRemoteKey",
            },
        }
        try:
            for _ in range(max(1, tekrar)):
                _cerceve_yaz(self.s, json.dumps(komut))
                time.sleep(0.12)
            return True
        except OSError as e:
            raise TvHatasi(f"komut gönderilemedi: {e}")

    def metin(self, yazi: str) -> bool:
        """Metin gönder (arama alanına yazmak için)."""
        if self.s is None:
            self.baglan()
        b64 = base64.b64encode(yazi.encode()).decode()
        komut = {
            "method": "ms.remote.control",
            "params": {"Cmd": b64, "DataOfCmd": "base64",
                       "TypeOfRemote": "SendInputString"},
        }
        _cerceve_yaz(self.s, json.dumps(komut))
        time.sleep(0.2)
        return True


# ---------------------------------------------------------------------------
# Yüksek seviye
# ---------------------------------------------------------------------------

def ac(ayar: btcore.Ayarlar | None = None, sessiz=False, bekle=30) -> bool:
    """WOL + açılış doğrulaması. TV WiFi MAC'i zorunlu."""
    ayar = ayar or btcore.Ayarlar()
    ip = ayar.al("tv_ip")
    mac = ayar.al("tv_wifi_mac") or ""
    if not mac:
        # BLE MAC'in son baytı +1 → WiFi MAC (Samsung TV'de gözlenen desen)
        ble = ayar.al("tv_ble_mac") or ""
        p = ble.split(":")
        p[-1] = f"{(int(p[-1], 16) + 1) & 0xFF:02X}"
        mac = ":".join(p)
    if btcore.tv_online(ip, ayarlar=ayar):
        if not sessiz:
            print(f"  TV zaten açık ({ip})")
        return True
    if not btcore.wol(mac, ip):
        if not sessiz:
            print("  WOL paketi gönderilemedi")
        return False
    if not sessiz:
        print(f"  magic packet → {mac}  ({bekle}s bekleniyor)")
    for i in range(bekle):
        time.sleep(1)
        if btcore.tv_online(ip, ayarlar=ayar):
            if not sessiz:
                print(f"  ✓ TV açıldı ({i+1}s)")
            return True
    if not sessiz:
        print("  yanıt yok — TV fişte mi / Ethernet bağlı mı?")
    return False


def kapat(sessiz=False) -> bool:
    t = Tv(sessiz=sessiz)
    try:
        t.baglan()
        t.tus("KEY_POWER")
        t.kapat()
        if not sessiz:
            print("  güç komutu gönderildi")
        return True
    except TvHatasi as e:
        t.kapat()
        if not sessiz:
            print(f"  {e}")
        return False


def tus_gonder(ad: str, tekrar: int = 1, sessiz=False) -> bool:
    kod = TUSLAR.get(ad.lower())
    if kod is None:
        kod = ad if ad.upper().startswith("KEY_") else None
    if kod is None:
        if not sessiz:
            print(f"  bilinmeyen tuş: {ad}")
            print(f"  geçerli: {', '.join(sorted(TUSLAR))}")
        return False
    t = Tv(sessiz=sessiz)
    try:
        t.baglan()
        t.tus(kod, tekrar)
        t.kapat()
        if not sessiz:
            print(f"  {ad} → {kod} ×{tekrar}")
        return True
    except TvHatasi as e:
        t.kapat()
        if not sessiz:
            print(f"  {e}")
        return False


def durum(ayar: btcore.Ayarlar | None = None) -> dict:
    ayar = ayar or btcore.Ayarlar()
    ip = ayar.al("tv_ip")
    on = btcore.tv_online(ip, ayarlar=ayar)
    return {"ip": ip, "acik": on, "token": bool(token_oku())}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
        # ---
    cmd = argv[0].lower()

    if cmd == "durum":
        d = durum()
        print(f"  IP    : {d['ip']}")
        print(f"  Durum : {'açık' if d['acik'] else 'kapalı/uykuda'}")
        print(f"  Token : {'var' if d['token'] else 'yok — önce: bttv.py pair'}")
        return 0

    if cmd == "ac":
        return 0 if ac() else 1

    if cmd == "kapat":
        return 0 if kapat() else 1

    if cmd == "pair":
        t = Tv()
        try:
            t.baglan(bekleme=60)
            print("  ✓ bağlantı kuruldu, token hazır")
            t.kapat()
            return 0
        except TvHatasi as e:
            print(f"  {e}")
            t.kapat()
            return 1

    if cmd in ("tus", "tuş"):
        if len(argv) < 2:
            print("  kullanım: bttv.py tus KEY_VOLUP [tekrar]")
            return 2
        tekrar = int(argv[2]) if len(argv) > 2 and argv[2].isdigit() else 1
        return 0 if tus_gonder(argv[1], tekrar) else 1

    if cmd == "tuslar":
        for k, v in sorted(TUSLAR.items()):
            print(f"  {k:<10} {v}")
        return 0

    if cmd == "metin":
        t = Tv()
        try:
            t.baglan()
            t.metin(" ".join(argv[1:]))
            t.kapat()
            print("  gönderildi")
            return 0
        except TvHatasi as e:
            print(f"  {e}")
            t.kapat()
            return 1

    print(f"  bilinmeyen komut: {cmd}")
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
