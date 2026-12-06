#!/usr/bin/env python3
"""Xiaomi miIO kesif — token'siz ne ogrenilebilir.

1) UDP 54321 hello -> device_id, stamp, token alani
2) dogru stamp ile ikinci hello (handshake)
3) TCP 54321 denemesi (bazi cihazlar sadece TCP)
4) port taramasi
"""
import socket
import struct
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

IP = sys.argv[1] if len(sys.argv) > 1 else "255.255.255.255"
PORT = 54321


def hello_pkt(stamp=0xFFFFFFFF, did=0, ts=None):
    ts = ts or int(time.time())
    return struct.pack(">HH", 0x2131, 32) + struct.pack(">I", 0) + \
        struct.pack(">I", did) + struct.pack(">I", stamp) + b"\xff" * 16


def parse(d):
    if len(d) < 32:
        return None
    return {
        "magic": d[0:2].hex(),
        "length": struct.unpack(">H", d[2:4])[0],
        "unknown": d[4:8].hex(),
        "device_id": struct.unpack(">I", d[8:12])[0],
        "stamp": struct.unpack(">I", d[12:16])[0],
        "token": d[16:32].hex(),
        "payload": d[32:].hex(),
    }


def udp_hello(stamp=0xFFFFFFFF, did=0, timeout=3):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    s.sendto(hello_pkt(stamp, did), (IP, PORT))
    try:
        d, a = s.recvfrom(2048)
        return d
    except socket.timeout:
        return None
    finally:
        s.close()


def tcp_hello(stamp=0xFFFFFFFF, timeout=6):
    try:
        s = socket.create_connection((IP, PORT), timeout=timeout)
    except Exception as e:
        return None, type(e).__name__
    s.sendall(hello_pkt(stamp))
    s.settimeout(timeout)
    try:
        d = s.recv(2048)
    except socket.timeout:
        d = None
    s.close()
    return d, "ok"


def main():
    print(f"=== hedef {IP} ===\n")

    print("1) UDP hello (stamp=0xFFFFFFFF)")
    d = udp_hello()
    if not d:
        print("   yanit yok")
        return
    p = parse(d)
    for k, v in p.items():
        print(f"   {k:10s} = {v}")

    print("\n2) ikinci hello (cihazin verdigi stamp ile)")
    d2 = udp_hello(stamp=p["stamp"], did=p["device_id"])
    if d2:
        p2 = parse(d2)
        print(f"   yanit {len(d2)}B")
        for k, v in p2.items():
            print(f"   {k:10s} = {v}")
        if p2["token"] != "ff" * 16:
            print("   *** TOKEN ALANINDA VERI VAR ***")
        else:
            print("   token alani hala FF — cihaz token vermiyor (normal, bulut gerekir)")
    else:
        print("   yanit yok")

    print("\n3) TCP 54321")
    td, why = tcp_hello()
    if td:
        print(f"   TCP yanit {len(td)}B: {td[:48].hex()}")
        pt = parse(td)
        if pt:
            print(f"   device_id={pt['device_id']} stamp={pt['stamp']}")
    else:
        print(f"   TCP yok ({why}) — cihaz sadece UDP dinliyor olabilir veya uyuyor")

    print("\n4) UDP 54321 uzerinden sifreli RPC denemesi (token yok, beklenen: sessiz)")
    payload = b'{"id":1,"method":"miIO.info","params":[]}'
    pkt = struct.pack(">HH", 0x2131, 32 + len(payload)) + struct.pack(">I", 0) + \
        struct.pack(">I", p["device_id"]) + struct.pack(">I", p["stamp"]) + b"\x00" * 16 + payload
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(4)
    s.sendto(pkt, (IP, PORT))
    try:
        r, _ = s.recvfrom(2048)
        print(f"   yanit {len(r)}B: {r[:64].hex()}")
    except socket.timeout:
        print("   sessiz — sifreli paket reddedildi (token sart)")
    s.close()


if __name__ == "__main__":
    main()
