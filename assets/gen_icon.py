"""BT Konsol simgesi üretir — 16/32/48/64/128/256 çok boyutlu .ico.

Tasarım: koyu yuvarlak köşeli kare zemin + turuncu Bluetooth glifi.
16px'te glif kaybolmasın diye kalın stroke (oransal ölçeklenir).
"""
import os
import struct

from PIL import Image, ImageDraw

CIKTI = os.path.dirname(os.path.abspath(__file__))
os.makedirs(CIKTI, exist_ok=True)

BOYUTLAR = (16, 24, 32, 48, 64, 128, 256)
TURUNCU = (255, 107, 44, 255)
ZEMIN = (17, 20, 24, 255)


def ciz(boyut: int) -> Image.Image:
    """Tek boyut için simge çiz. Süper örnekleme ile kenarlar yumuşatılır."""
    S = boyut * 4                      # 4x çiz, sonra küçült
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    # --- zemin: yuvarlak köşeli kare ---
    r = int(S * 0.22)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=r, fill=ZEMIN)

    # --- Bluetooth glifi (dikey çizgi + iki üçgen kanat) ---
    kalin = max(2, int(S * 0.075))
    m = S * 0.24                       # kenar boşluğu
    orta_x = S / 2
    ust = m
    alt = S - m
    orta_y = S / 2
    sag = S - m

    # dikey gövde
    d.line([(orta_x, ust), (orta_x, alt)], fill=TURUNCU, width=kalin)
    # üst kanat: sol-üstten sağ-ortaya
    d.line([(m, S * 0.32), (sag, S * 0.68)], fill=TURUNCU, width=kalin)
    # alt kanat: sol-alttan sağ-ortaya
    d.line([(m, S * 0.68), (sag, S * 0.32)], fill=TURUNCU, width=kalin)
    # kanat uçlarını birleştir (glifin karakteristik "B" formu)
    d.line([(sag, S * 0.32), (orta_x, orta_y)], fill=TURUNCU, width=kalin)
    d.line([(sag, S * 0.68), (orta_x, orta_y)], fill=TURUNCU, width=kalin)

    # --- 16px özel: glif fazla ince kalıyorsa sadece "B" harfi ---
    im = im.resize((boyut, boyut), Image.LANCZOS)
    return im


def main() -> int:
    kareler = [ciz(b) for b in BOYUTLAR]

    # PNG'ler (arayüz/README için)
    for b, im in zip(BOYUTLAR, kareler):
        if b >= 32:
            im.save(os.path.join(CIKTI, f"bt-{b}.png"))

    # ICO — tek dosyada tüm boyutlar
    ico = os.path.join(CIKTI, "BTKonsol.ico")
    kareler[-1].save(ico, format="ICO",
                     sizes=[(b, b) for b in BOYUTLAR])

    # doğrulama
    with open(ico, "rb") as f:
        veri = f.read()
    rez, tip, adet = struct.unpack("<HHH", veri[:6])
    print(f"ICO yazildi: {ico}")
    print(f"  boyut: {len(veri)} bayt | rezerve={rez} tip={tip} goruntu={adet}")
    kontrol = Image.open(ico)
    print(f"  PIL okudu: {kontrol.size} {kontrol.mode}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
