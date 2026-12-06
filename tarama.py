#!/usr/bin/env python3
"""Genis BLE taramasi: 45 saniye, tum cihazlar + etiketleme + RSSI.

Cikti: MAC | RSSI | ad | uretici (OUI) | servis UUID'leri | uretici verisi
"""
import asyncio
import sys
from bleak import BleakScanner

# Kendi cihazlarınızı buraya ekleyin: MAC → etiket
KNOWN = {
    # "11:22:33:44:55:01": "Xiaomi LYWSD03MMC → Salon",
    # "11:22:33:44:55:02": "Xiaomi Tartı S400",
}

OUI = {
    "A4:C1:38": "Xiaomi", "CC:20:AC": "Samsung", "FC:03:9F": "Samsung",
    "00:1A:7D": "Telit", "F4:5E:AB": "Huawei", "44:5D:5E": "Huawei",
    "D8:3A:DD": "Raspberry Pi", "B8:27:EB": "Raspberry Pi",
    "58:2D:34": "Qingping", "E0:4F:43": "Ecofour", "48:87:2D": "Xiaomi",
    "7C:9E:BD": "Espressif", "24:0A:C4": "Espressif", "AC:67:B2": "Espressif",
    "D4:F5:47": "Google", "F8:8F:CA": "Google", "3C:28:6D": "Google",
    "00:1E:C2": "Apple", "F0:18:98": "Apple", "AC:BC:32": "Apple",
    "58:7F:57": "Apple", "6C:19:C0": "Apple", "DC:2C:6E": "Apple",
    "00:62:6E": "Xiaomi", "64:B4:73": "Xiaomi", "78:11:DC": "Xiaomi",
    "F8:E6:1A": "Samsung", "38:01:95": "Samsung", "84:38:38": "Samsung",
    "44:07:0B": "Google", "94:EB:2C": "Google", "F4:F5:D8": "Google",
}

SVC = {
    "0000180f": "batarya", "00001809": "sicaklik", "0000181a": "ortam",
    "0000181c": "kullanici", "0000180d": "kalp", "00001812": "HID",
    "0000180a": "cihaz bilgisi", "0000fe95": "Xiaomi Mijia", "0000fe9f": "Google",
    "0000fd6f": "Exposure Notification", "0000fef5": "Apple", "0000feaa": "Eddystone",
    "0000181d": "tarti", "0000181b": "vucut kompozisyon", "0000fe59": "Nordic DFU",
    "0000febe": "Tile", "0000fd5a": "Samsung", "0000fd69": "Samsung",
    "0000ffb7": "Xiaomi", "0000fee0": "Xiaomi", "0000fe26": "Amazon",
    "0000fff0": "ozel", "0000fff1": "ozel", "0000ffd0": "ozel",
}

found = {}


def cb(dev, adv):
    found[dev.address.upper()] = (dev, adv)


def oui_of(mac):
    return OUI.get(mac[:8].upper(), "")


def svc_names(adv):
    out = []
    for u in (adv.service_uuids or []):
        k = u.lower().replace("-0000-1000-8000-00805f9b34fb", "")
        out.append(SVC.get(k[:8], k[:8]))
    return out


async def main(secs=45):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    print(f"BLE taramasi basliyor — {secs} saniye...", flush=True)
    sc = BleakScanner(detection_callback=cb)
    await sc.start()
    for i in range(secs):
        await asyncio.sleep(1)
        if (i + 1) % 15 == 0:
            print(f"  {i+1}s: {len(found)} cihaz", flush=True)
    await sc.stop()

    rows = []
    for mac, (dev, adv) in found.items():
        name = dev.name or adv.local_name or ""
        rows.append((adv.rssi if adv.rssi is not None else -999, mac, name, adv))

    rows.sort(reverse=True)
    print(f"\n{'MAC':<20} {'RSSI':>5} {'AD':<26} {'URETICI':<12} SERVIS / VERI")
    print("-" * 108)
    for rssi, mac, name, adv in rows:
        tag = KNOWN.get(mac, "")
        nm = (tag or name or "-")[:25]
        s = ",".join(svc_names(adv)) or "-"
        mv = ""
        if adv.manufacturer_data:
            for cid, data in adv.manufacturer_data.items():
                mv += f"[{cid:04x}:{data.hex()[:24]}]"
        print(f"{mac:<20} {rssi:>5} {nm:<26} {oui_of(mac):<12} {s} {mv}")

    print(f"\nTOPLAM: {len(rows)} cihaz")
    yeni = [m for _, m, _, _ in rows if m not in KNOWN]
    print(f"BILINEN: {len(rows)-len(yeni)} | YENI/BILINMEYEN: {len(yeni)}")

    # servis UUID'sine gore ilginc olanlar
    print("\n--- dikkat cekenler ---")
    for rssi, mac, name, adv in rows:
        svcs = " ".join(u.lower() for u in (adv.service_uuids or []))
        flags = []
        if "181a" in svcs or "1809" in svcs:
            flags.append("ortam/sicaklik sensoru")
        if "181d" in svcs or "181b" in svcs:
            flags.append("tarti/vucut")
        if "fe95" in svcs or "ffb7" in svcs:
            flags.append("Xiaomi ekosistemi")
        if "fd6f" in svcs:
            flags.append("temas izleme (COVID)")
        if "fe9f" in svcs:
            flags.append("Google Find My")
        if "feaa" in svcs:
            flags.append("Eddystone beacon")
        if "febe" in svcs:
            flags.append("Tile takip")
        if "1812" in svcs:
            flags.append("HID (klavye/fare)")
        if adv.manufacturer_data:
            for cid in adv.manufacturer_data:
                if cid == 0x004C:
                    flags.append("Apple surekli yayin")
                elif cid == 0x0075:
                    flags.append("Samsung")
                elif cid == 0x0157:
                    flags.append("Xiaomi")
                elif cid == 0x0006:
                    flags.append("Microsoft")
        if flags:
            print(f"  {mac}  rssi {rssi:>4}  {(KNOWN.get(mac) or name or '-')[:24]:<24} → {', '.join(dict.fromkeys(flags))}")


if __name__ == "__main__":
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 45
    asyncio.run(main(secs))
