#!/usr/bin/env python3
"""Roborock Qrevo — token GEREKTIRMEYEN durum kontrolu.

L01 PING cercevesi sifresiz. Cihazin agda canli olup olmadigini ve
yanit suresini olcer. Durum/kontrol icin localKey (token) sart.
"""
import os
import socket
import struct
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HOST = os.environ.get("ROBOROCK_HOST", "255.255.255.255")
PORT = 58867


def l01_ping(host=HOST, port=PORT, timeout=6):
    body = (b"L01" + struct.pack(">I", 1) + struct.pack(">I", 20000)
            + struct.pack(">I", int(time.time())) + struct.pack(">H", 2))
    pkt = struct.pack(">I", len(body)) + body
    t0 = time.time()
    try:
        s = socket.create_connection((host, port), timeout=timeout)
        s.sendall(pkt)
        s.settimeout(timeout)
        data = s.recv(1024)
        s.close()
    except Exception as e:
        return {"online": False, "error": type(e).__name__}
    ms = (time.time() - t0) * 1000
    if len(data) >= 17:
        body = data[4:4 + struct.unpack(">I", data[0:4])[0]]
        proto = struct.unpack(">H", body[15:17])[0]
        if proto == 3:
            return {"online": True, "rtt_ms": round(ms, 1), "protocol": body[0:3].decode("ascii", "replace")}
    return {"online": False, "error": "beklenmeyen yanit"}


if __name__ == "__main__":
    r = l01_ping()
    if r["online"]:
        print(f"Roborock CANLI · {r['rtt_ms']} ms · protokol {r['protocol']}")
    else:
        print(f"Roborock KAPALI/UYKUDA · {r.get('error')}")
    sys.exit(0 if r["online"] else 1)
