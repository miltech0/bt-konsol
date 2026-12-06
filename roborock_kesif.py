#!/usr/bin/env python3
"""Cihaz kimligi: SSDP, mDNS, miIO handshake denemeleri."""
import socket
import struct
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HELLO = bytes.fromhex("21310020" + "ff" * 28)


def miio_to(ip, port=54321, timeout=3):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(HELLO, (ip, port))
        d, a = s.recvfrom(1024)
        devid = struct.unpack(">I", d[8:12])[0]
        stamp = struct.unpack(">I", d[12:16])[0]
        print(f"  {ip}:{port} -> device_id={devid}  stamp={stamp}  token={d[16:32].hex()}")
        return devid
    except socket.timeout:
        print(f"  {ip}:{port} -> yanit yok")
    except Exception as e:
        print(f"  {ip}:{port} -> {type(e).__name__}: {e}")
    finally:
        s.close()
    return None


def miio_handshake(ip, devid, stamp, timeout=4):
    """Ikinci adim: bilinen stamp ile hello gonder, cihaz token'i dondurur."""
    pkt = struct.pack(">HHIII", 0x2131, 32, 0, devid, stamp) + b"\xff" * 16
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(pkt, (ip, 54321))
        d, a = s.recvfrom(1024)
        print(f"  handshake yaniti {len(d)}B: {d.hex()}")
        tok = d[16:32]
        if tok != b"\xff" * 16:
            print(f"  *** TOKEN: {tok.hex()} ***")
        return tok
    except socket.timeout:
        print("  handshake yanit yok")
    except Exception as e:
        print(f"  handshake hata: {type(e).__name__}: {e}")
    finally:
        s.close()
    return None


def ssdp(timeout=4):
    print("=== SSDP (UPnP) ===")
    msg = (
        "M-SEARCH * HTTP/1.1\r\n"
        "HOST: 239.255.255.250:1900\r\n"
        'MAN: "ssdp:discover"\r\n'
        "MX: 2\r\n"
        "ST: ssdp:all\r\n\r\n"
    )
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.settimeout(1.5)
    s.sendto(msg.encode(), ("239.255.255.250", 1900))
    t0 = time.time()
    seen = {}
    while time.time() - t0 < timeout:
        try:
            d, a = s.recvfrom(2048)
        except socket.timeout:
            continue
        txt = d.decode("utf-8", "replace")
        server = ""
        for line in txt.splitlines():
            if line.lower().startswith("server:"):
                server = line[7:].strip()
        if a[0] not in seen:
            seen[a[0]] = server
            print(f"  {a[0]:<16} {server[:70]}")
    s.close()
    if not seen:
        print("  yanit yok")


def mdns(timeout=4):
    print("\n=== mDNS (_miio._udp / _http._tcp) ===")
    # basit mDNS sorgusu: PTR _http._tcp.local
    def q(name, qtype=12):
        hdr = struct.pack(">HHHHHH", 0, 0, 1, 0, 0, 0)
        out = b""
        for part in name.split("."):
            if part:
                out += bytes([len(part)]) + part.encode()
        out += b"\x00" + struct.pack(">HH", qtype, 1)
        return hdr + out

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.settimeout(1.5)
    for nm in ("_miio._udp.local", "_http._tcp.local"):
        try:
            s.sendto(q(nm), ("224.0.0.251", 5353))
        except Exception:
            pass
    t0 = time.time()
    found = set()
    while time.time() - t0 < timeout:
        try:
            d, a = s.recvfrom(4096)
        except socket.timeout:
            continue
        # kaba metin taramasi
        txt = "".join(chr(c) if 32 <= c < 127 else "." for c in d)
        for kw in ("roborock", "xiaomi", "miio", "vacuum", "rockrobo"):
            if kw in txt.lower():
                found.add((a[0], kw, txt[:120]))
    s.close()
    if found:
        for ip, kw, snip in found:
            print(f"  {ip} [{kw}] {snip}")
    else:
        print("  Roborock/Xiaomi izi yok")


if __name__ == "__main__":
    print("=== miIO dogrudan sorgu ===")
    r72 = miio_to("255.255.255.255")
    r134 = miio_to("255.255.255.255")
    if r134:
        d = miio_to("255.255.255.255")
        print("\n=== handshake (.134) ===")
        miio_handshake("255.255.255.255", 1052029779, 680686)
    print()
    ssdp()
    mdns()
