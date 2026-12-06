#!/usr/bin/env python3
"""Roborock el sikisma matrisi — hangi cerceveye cevap veriyor."""
import random
import socket
import struct
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

IP = sys.argv[1] if len(sys.argv) > 1 else "255.255.255.255"
PORT = 58867


def frame(version, proto, payload=b"", seq=1, nonce=20000, ts=None, prefix=True):
    ts = ts if ts is not None else int(time.time())
    body = (version + struct.pack(">I", seq) + struct.pack(">I", nonce)
            + struct.pack(">I", ts) + struct.pack(">H", proto))
    if payload:
        body += struct.pack(">H", len(payload)) + payload
    return (struct.pack(">I", len(body)) + body) if prefix else body


def probe(name, pkt, wait=12):
    try:
        s = socket.create_connection((IP, PORT), timeout=6)
    except Exception as e:
        print(f"  {name:38s} baglanti yok ({type(e).__name__})")
        return
    s.sendall(pkt)
    s.settimeout(wait)
    t0 = time.time()
    chunks = []
    try:
        while time.time() - t0 < wait:
            d = s.recv(4096)
            if not d:
                break
            chunks.append(d)
            if len(b"".join(chunks)) > 4:
                break
    except socket.timeout:
        pass
    except Exception as e:
        print(f"  {name:38s} hata {type(e).__name__}")
        s.close()
        return
    s.close()
    data = b"".join(chunks)
    if data:
        print(f"  {name:38s} >>> {len(data)}B  {data[:40].hex()}")
        return data
    print(f"  {name:38s} sessiz ({wait}s)")
    return None


print(f"hedef {IP}:{PORT}\n")
probe("L01 hello proto=0", frame(b"L01", 0))
probe("1.0 hello proto=0", frame(b"1.0", 0))
probe("L01 hello seq=0 ts=0", frame(b"L01", 0, seq=0, ts=0))
probe("L01 hello prefixesiz", frame(b"L01", 0, prefix=False))
probe("L01 ping proto=2", frame(b"L01", 2))
probe("L01 gen proto=4 bos", frame(b"L01", 4))
# L01 CONNECT tarzi: proto=4, payload = nonce(4)+keepalive(4)
probe("L01 CONNECT p=4 nonce+keepalive",
      frame(b"L01", 4, payload=struct.pack(">II", random.randint(10000, 32767), 10)))
# 1.0 tarzi: proto=4 bos govde
probe("1.0 gen proto=4 bos", frame(b"1.0", 4))
print("\nbitti")
