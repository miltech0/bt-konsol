#!/usr/bin/env python3
"""Samsung TV uzaktan kumanda kanali — yetki (pairing) testi.

8002 portunda wss:// ile WebSocket acar, TV'nin yanitini okur.
Token yoksa TV ekraninda "Izin ver" penceresi cikar ve
`ms.channel.unauthorized` doner. Onaylanirsa token gelir.
"""
import base64
import json
import os
import socket
import ssl
import struct
import sys
import time

IP = os.environ.get("TV_IP") or (sys.argv[1] if len(sys.argv) > 1 else "")
if not IP:
    print("kullanim: python tv_kumanda.py <tv-ip>   (veya TV_IP ortam degiskeni)")
    sys.exit(2)
PORT = 8002
APP_NAME = "Hermes"


def wait_online(ip, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = socket.socket()
        s.settimeout(2)
        if s.connect_ex((ip, PORT)) == 0:
            s.close()
            return True
        s.close()
        time.sleep(3)
    return False


def handshake(ip, port, path):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    raw = socket.create_connection((ip, port), timeout=10)
    s = ctx.wrap_socket(raw, server_hostname=ip)
    key = base64.b64encode(os.urandom(16)).decode()
    req = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {ip}:{port}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        "Sec-WebSocket-Version: 13\r\n\r\n"
    )
    s.sendall(req.encode())
    resp = b""
    while b"\r\n\r\n" not in resp:
        chunk = s.recv(4096)
        if not chunk:
            break
        resp += chunk
    head, _, rest = resp.partition(b"\r\n\r\n")
    return s, head.decode("utf-8", "replace"), rest


def read_frame(s, buf=b""):
    """Tek bir WebSocket metin cercevesi oku."""
    def need(n):
        nonlocal buf
        while len(buf) < n:
            c = s.recv(8192)
            if not c:
                raise ConnectionError("baglanti kapandi")
            buf += c

    need(2)
    b1, b2 = buf[0], buf[1]
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    ln = b2 & 0x7F
    idx = 2
    if ln == 126:
        need(4)
        ln = struct.unpack(">H", buf[2:4])[0]
        idx = 4
    elif ln == 127:
        need(10)
        ln = struct.unpack(">Q", buf[2:10])[0]
        idx = 10
    if masked:
        need(idx + 4)
        mask = buf[idx:idx + 4]
        idx += 4
    need(idx + ln)
    payload = buf[idx:idx + ln]
    buf = buf[idx + ln:]
    if masked:
        payload = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
    return opcode, payload.decode("utf-8", "replace"), buf


def send_text(s, text):
    data = text.encode()
    hdr = bytearray([0x81])
    ln = len(data)
    mask = os.urandom(4)
    if ln < 126:
        hdr.append(0x80 | ln)
    elif ln < 65536:
        hdr.append(0x80 | 126)
        hdr += struct.pack(">H", ln)
    else:
        hdr.append(0x80 | 127)
        hdr += struct.pack(">Q", ln)
    hdr += mask
    masked = bytes(c ^ mask[i % 4] for i, c in enumerate(data))
    s.sendall(bytes(hdr) + masked)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    print(f"TV bekleniyor ({PORT})...", flush=True)
    if not wait_online(IP):
        print("TV agda gorunmedi")
        return 1
    print("port acik, TLS el sikismasi...\n", flush=True)

    name = base64.b64encode(APP_NAME.encode()).decode()
    path = f"/api/v2/channels/samsung.remote.control?name={name}"

    try:
        s, head, rest = handshake(IP, PORT, path)
    except Exception as e:
        print(f"el sikisma hatasi: {type(e).__name__}: {e}")
        return 1

    print("HTTP yaniti:")
    for line in head.splitlines()[:6]:
        print("  " + line)
    print()

    if "101" not in head.split("\r\n")[0]:
        print("WebSocket yukseltmesi reddedildi")
        return 1

    print("=== TV'den gelen mesaj ===")
    s.settimeout(150)  # okuma dongusu icin gercek bekleme
    buf = rest
    deadline = time.time() + 130
    while time.time() < deadline:
        try:
            op, msg, buf = read_frame(s, buf)
        except Exception as e:
            print(f"(okuma bitti: {type(e).__name__})")
            break
        print(msg[:800])
        try:
            d = json.loads(msg)
            ev = d.get("event", "")
            if ev == "ms.channel.connect":
                tok = (d.get("data") or {}).get("token")
                if tok:
                    print(f"\n*** TOKEN ALINDI: {tok} ***")
                    with open(os.path.expandvars(r"%LOCALAPPDATA%\hermes\telemetry\tv-token.txt"), "w") as f:
                        f.write(tok)
                    print("kaydedildi: telemetry\\tv-token.txt")
                else:
                    print("\n*** baglanti kuruldu ama token YOK (TV 'izin ver' bekliyor olabilir) ***")
                break
            if ev == "ms.channel.unauthorized":
                print("\n*** YETKISIZ: TV ekranindaki 'Izin ver' penceresini onaylaman gerek ***")
                break
        except json.JSONDecodeError:
            pass
    s.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
