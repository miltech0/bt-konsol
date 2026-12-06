"""BLE reklam payload cozumleyici — yakalanan gercek paketler uzerinde calisir."""
import struct
import binascii

def hexb(h):
    return bytes.fromhex(h.replace(" ", ""))

# ---------- Apple ----------
APPLE_TIP = {
    0x01: "iBeacon (eski)", 0x02: "iBeacon", 0x04: "AirPrint", 0x05: "AirDrop",
    0x06: "HomeKit", 0x07: "AirPods", 0x08: "Siri", 0x09: "AirPlay Hedef",
    0x0A: "AirPlay Kaynak", 0x0B: "Apple Watch", 0x0C: "Handoff", 0x0D: "Tethering Hedef",
    0x0E: "Tethering Kaynak", 0x0F: "Nearby Action", 0x10: "Nearby Info",
    0x11: "Apple Pencil", 0x12: "Find My", 0x16: "Nearby Info v2",
}

def apple(b):
    if not b:
        return ["Apple: bos"]
    t = b[0]
    ad = APPLE_TIP.get(t, f"Apple tip 0x{t:02X}")
    out = [f"tip: {ad}"]
    if t == 0x12:
        # Find My: b[1]=status, b[2]=hint/battery, son 2 bayt = public key kisaltmasi
        if len(b) >= 3:
            st = b[1]
            bat = b[2]
            out.append(f"durum=0x{st:02X}")
            if bat not in (0, 0xFF):
                out.append(f"pil sinyali={bat}")
        out.append(f"anahtar izi={b[-2:].hex()}")
        out.append("NOT: Find My agi — sahibi tarafindan izleniyor olabilir, kimlik sifreli")
    elif t in (0x0F, 0x10, 0x16):
        # Nearby: b[1]=status flags, b[2]=action, b[3]=auth tag
        if len(b) >= 2:
            fl = b[1]
            out.append(f"bayrak=0x{fl:02X} (hesap={bool(fl&0x40)}, wifi={bool(fl&0x20)})")
        if t == 0x0F and len(b) >= 3:
            out.append(f"eylem={b[2]}")
    elif t == 0x07:
        out.append("AirPods ailesi (kulaklik)")
    return out

# ---------- Samsung ----------
def samsung(b):
    out = []
    if len(b) < 2:
        return ["Samsung: cok kisa"]
    out.append(f"ham={b.hex()}")
    if b[0] == 0x42 and len(b) >= 4:
        out.append("tur: Samsung TV / SmartThings beacon")
        if len(b) >= 8:
            out.append(f"model={b[4:6].hex() if len(b)>=6 else '?'}")
            out.append("NOT: TV'nin BLE reklami — uzaktan kumanda/ikinci ekran icin")
    elif b[0] == 0x02:
        out.append("tur: Samsung telefon/tablet beacon")
    else:
        out.append(f"tur: bilinmeyen (ilk bayt 0x{b[0]:02X})")
    return out

# ---------- iBeacon ----------
def ibeacon(b):
    out = []
    if len(b) < 21:
        return [f"iBeacon: kisa ({len(b)} bayt)"]
    uuid = b[2:18].hex()
    major = struct.unpack(">H", b[18:20])[0]
    minor = struct.unpack(">H", b[20:22])[0] if len(b) >= 22 else None
    tx = struct.unpack("b", b[22:23])[0] if len(b) >= 23 else None
    out.append(f"UUID   = {uuid[:8]}-{uuid[8:12]}-{uuid[12:16]}-{uuid[16:20]}-{uuid[20:]}")
    out.append(f"major  = {major}")
    if minor is not None:
        out.append(f"minor  = {minor}")
    if tx is not None:
        out.append(f"tx guc = {tx} dBm")
    return out

# ---------- Xiaomi MiBeacon ----------
XIAOMI_PRODUCT = {
    0x055B: "LYWSD03MMC (isi/nem olcer)",
    0x3BD5: "Xiaomi Scale",
    0x0098: "MHO-C201", 0x0347: "MHO-C303", 0x01AA: "MHO-C401",
}

def xiaomi(b):
    out = []
    if len(b) < 5:
        return ["MiBeacon: kisa"]
    fctrl = struct.unpack("<H", b[0:2])[0]
    pid = struct.unpack("<H", b[2:4])[0]
    out.append(f"frame control = 0x{fctrl:04X}")
    encrypted = bool(fctrl & 0x0008)
    mac_incl = bool(fctrl & 0x0010)
    out.append(f"sifreli      = {'EVET' if encrypted else 'HAYIR'}")
    out.append(f"MAC dahil    = {'evet' if mac_incl else 'hayir'}")
    out.append(f"urun id      = 0x{pid:04X}  {XIAOMI_PRODUCT.get(pid,'')}")
    idx = 4
    if fctrl & 0x0020:
        idx += 1  # capability
    out.append(f"sayac        = {b[idx] if len(b)>idx else '?'}")
    if mac_incl and len(b) >= idx + 7:
        mac = b[idx+1:idx+7][::-1]
        out.append(f"MAC          = {':'.join(f'{x:02X}' for x in mac)}")
    return out

# ---------- yakalanan gercek paketler ----------
ORNEKLER = [
    ("11:22:33:44:55:01", "Xiaomi Scale S400", "sdata", "1059d53b16473dc6754dcc"),
    ("11:22:33:44:55:02", "Termometre (oda 1)", "sdata", "58585b055f3af86238c1a4ae6b9d76f9fa1400bfa2ec80"),
    ("11:22:33:44:55:03", "Termometre (oda 2)", "sdata", "58585b05c4d8559538c1a41d6388bf31df0b00d885fe61"),
    ("11:22:33:44:55:04", "Apple cihazi", "manuf", "12020001"),
    ("11:22:33:44:55:05", "Apple cihazi", "manuf", "12022400"),
    ("11:22:33:44:55:06", "AirPods?", "manuf", "071901242000f88f1100040db6828f1bfe218e19571670c0d549f7"),
    ("11:22:33:44:55:07", "iPhone/iPad", "manuf", "10053d1caa5a9f"),
    ("11:22:33:44:55:08", "Apple tip 0x16", "manuf", "1608003f5e73d20b3aa5"),
    ("11:22:33:44:55:09", "iBeacon", "manuf", "021574278bdab64445208f0c720eaf0599350100b559c5"),
    ("11:22:33:44:55:0A", "Samsung TV", "manuf", "c72d"),
    ("11:22:33:44:55:0B", "Samsung TV 2", "manuf", "420401206f18050002010000000000000000000000000000"),
    ("11:22:33:44:55:0C", "Samsung", "manuf", "42040180ac14bb6e312fe116bb6e312fe001000000000000"),
    ("68:FC:CA:00:00:01", "Samsung", "manuf", "021844a1d271c5d430b37aa6c43b704514f9a8e43118f0b8"),
    ("49:65:EC:00:00:02", "bilinmeyen (Xiaomi 13 Lite metni)", "sdata", "030001b946f760061b2f80144b032e5869616f6d69203133204c697465b1"),
]

for addr, ad, tur, h in ORNEKLER:
    b = hexb(h)
    print(f"\n{'='*68}\n{addr}  {ad}")
    print(f"  ham ({len(b)} bayt): {h}")
    if "595b" in h[:6].lower() or h[:4].lower() == "5858" or h[4:6].lower() == "5b05":
        satirlar = xiaomi(b)
    elif h[:2].lower() in ("02", "12", "16", "10", "07", "09", "0a", "0f", "11"):
        satirlar = apple(b)
    elif h[:2].lower() in ("42", "02") and addr.startswith(("CC:20", "FC:03", "14:BB", "68:FC")):
        satirlar = samsung(b)
    elif h.startswith("0215"):
        satirlar = ibeacon(b)
    else:
        satirlar = ["cozulemedi — bilinmeyen format"]
    for s in satirlar:
        print(f"   {s}")
