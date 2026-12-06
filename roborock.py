#!/usr/bin/env python3
"""Roborock / miIO yerel protokol kesfi.

1) UDP 54321 broadcast ile miIO discovery (hello paketi)
2) 58867 portunda ham veri denemesi
3) BLE taramasinda Roborock izi
"""
import socket
import struct
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HELLO = bytes.fromhex("21310020" + "ff" * 28)  # magic + len + 28x ff
OUI_NAMES = {"24:9E:7D": "Roborock"}


def miio_discovery(timeout=6):
    print("=== 1) miIO UDP discovery (54321) ===")
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(2)
    for target in ["255.255.255.255", "255.255.255.255", "255.255.255.255"]:
        try:
            s.sendto(HELLO, (target, 54321))
        except Exception as e:
            print(f"  gonderilemedi {target}: {e}")
    t0 = time.time()
    seen = set()
    while time.time() - t0 < timeout:
        try:
            data, addr = s.recvfrom(1024)
        except socket.timeout:
            break
        except Exception as e:
            print("  recv hata:", e)
            break
        if addr[0] in seen:
            continue
        seen.add(addr[0])
        print(f"  YANIT {addr[0]}:{addr[1]}  {len(data)}B  {data[:32].hex()}")
        if len(data) >= 32:
            magic = data[0:2].hex()
            devid = struct.unpack(">I", data[8:12])[0]
            stamp = struct.unpack(">I", data[12:16])[0]
            print(f"     magic={magic}  device_id={devid}  stamp={stamp}")
            print(f"     token_alani={data[16:32].hex()}  (sifreli)")
    s.close()
    if not seen:
        print("  yanit yok — 54321 kapali veya broadcast engelli")


def port_probe(ip="255.255.255.255"):
    print(f"\n=== 2) {ip}:58867 ham deneme ===")
    for proto in ("tcp", "udp"):
        try:
            if proto == "tcp":
                s = socket.socket()
                s.settimeout(4)
                s.connect((ip, 58867))
                s.sendall(HELLO)
                try:
                    d = s.recv(1024)
                    print(f"  TCP yanit {len(d)}B: {d[:48].hex()}")
                except socket.timeout:
                    print("  TCP baglandi ama yanit yok (token bekliyor olabilir)")
                s.close()
            else:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.settimeout(4)
                s.sendto(HELLO, (ip, 58867))
                try:
                    d, a = s.recvfrom(1024)
                    print(f"  UDP yanit {len(d)}B: {d[:48].hex()}")
                except socket.timeout:
                    print("  UDP yanit yok")
                s.close()
        except Exception as e:
            print(f"  {proto} hata: {type(e).__name__}: {e}")


def http_probe(ip="255.255.255.255"):
    print(f"\n=== 3) HTTP denemesi ===")
    import urllib.request
    for path in ("/", "/api", "/miio"):
        try:
            r = urllib.request.Request(f"http://{ip}{path}", headers={"User-Agent": "x"})
            with urllib.request.urlopen(r, timeout=4) as resp:
                body = resp.read(400)
            print(f"  GET {path} -> {resp.status} {body[:200]!r}")
        except Exception as e:
            print(f"  GET {path} -> {type(e).__name__}: {str(e)[:80]}")


if __name__ == "__main__":
    miio_discovery()
    port_probe()
    http_probe()
