#!/usr/bin/env python3
"""Roborock yerel protokol el sikismasi — TOKEN GEREKTIRMEZ.

HELLO paketi sifrelenmemis (payload bos). Boylece cihazin hangi protokolu
konustugunu ve canli olup olmadigini token olmadan ogrenebiliriz.
Ama HELLO sonrasi her komut AES ile sifreli -> localKey sart.
"""
import random
import socket
import struct
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

PORT = 58867
HELLO_REQ = 0
HELLO_RESP = 1
PING_REQ = 2
PING_RESP = 3
GEN_REQ = 4
GEN_RESP = 5
RPC_REQ = 101
RPC_RESP = 102


def build_hello(version: bytes, seq=1, nonce=None, ts=None):
    nonce = nonce if nonce is not None else random.randint(10000, 32767)
    ts = ts or int(time.time())
    body = (
        version
        + struct.pack(">I", seq)
        + struct.pack(">I", nonce)
        + struct.pack(">I", ts)
        + struct.pack(">H", HELLO_REQ)
    )
    return struct.pack(">I", len(body)) + body, nonce


def parse_frame(data: bytes):
    if len(data) < 17:
        return None
    ver = data[0:3]
    seq, rnd, ts, proto = struct.unpack(">II", data[3:11])[0], None, None, None
    rnd = struct.unpack(">I", data[7:11])[0]
    ts = struct.unpack(">I", data[11:15])[0]
    proto = struct.unpack(">H", data[15:17])[0]
    return {"version": ver, "seq": seq, "random": rnd, "timestamp": ts, "protocol": proto}


PROTO_NAMES = {0: "HELLO_REQ", 1: "HELLO_RESP", 2: "PING_REQ", 3: "PING_RESP",
               4: "GEN_REQ", 5: "GEN_RESP", 101: "RPC_REQ", 102: "RPC_RESP", 301: "MAP_RESP"}


def try_hello(ip, version=b"L01"):
    print(f"--- {version.decode()} hello -> {ip}:{PORT}")
    try:
        s = socket.create_connection((ip, PORT), timeout=6)
    except Exception as e:
        print(f"    baglanti yok: {type(e).__name__}")
        return None
    pkt, nonce = build_hello(version)
    print(f"    gonderilen: {pkt.hex()}  ({len(pkt)}B, nonce={nonce})")
    s.sendall(pkt)
    s.settimeout(7)
    try:
        raw = s.recv(4096)
    except socket.timeout:
        print("    YANIT YOK (7s) — cihaz hello'yu yuttu veya protokol farkli")
        s.close()
        return None
    except Exception as e:
        print(f"    okuma hatasi: {type(e).__name__}")
        s.close()
        return None
    print(f"    YANIT {len(raw)}B: {raw.hex()}")
    if len(raw) >= 4:
        ln = struct.unpack(">I", raw[0:4])[0]
        print(f"    uzunluk oneki: {ln}")
        body = raw[4:4 + ln] if ln else raw[4:]
    else:
        body = raw
    f = parse_frame(body)
    if f:
        print(f"    version={f['version']}  seq={f['seq']}  random={f['random']}  "
              f"ts={f['timestamp']}  protocol={f['protocol']} ({PROTO_NAMES.get(f['protocol'],'?')})")
        if f["protocol"] == HELLO_RESP:
            print(f"    *** HELLO_RESP alindi — ack_nonce = {f['random']} (LOKAL KEY OLMADAN) ***")
    s.close()
    return f


if __name__ == "__main__":
    ip = sys.argv[1] if len(sys.argv) > 1 else "255.255.255.255"
    print(f"Roborock yerel el sikismasi: {ip}\n")
    ok = try_hello(ip, b"L01")
    print()
    if not ok:
        try_hello(ip, b"1.0")
    print("\n=== not: HELLO disinda her sey AES ile sifreli (localKey gerekir) ===")
