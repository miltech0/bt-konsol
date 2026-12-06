# BT Konsol

**Windows için konsoldan Bluetooth ve BLE kontrol merkezi.**
Adaptör durumu, cihaz tarama, RSSI ölçümü, GATT incelemesi, BLE reklam
paketi çözümleme, şifreleme katmanı analizi, Xiaomi/Miaomiaoce termometre
verisi okuma ve Samsung TV kumandası — tek menüde.

Python 3 ile yazıldı, `bleak` üzerinden Windows WinRT Bluetooth yığınını
kullanır. **Kurulum gerektirmez**, taşınabilir çalışır. Arayüz Türkçe.

- **Etkileşimli menü** — 40+ cihazı listeler, RSSI/üretici/isim ile etiketler
- **Komut satırı** — `btcli.cmd tara`, `--json` çıktısı, otomasyona uygun
- **BLE şifreleme analizi** — MiBeacon AES-CCM çözme, bonding/anahtar incelemesi
- **Gömülü isim veritabanı** — 1.1 MB OUI tablosu, internet gerektirmez
- **29 regresyon testi** — gerçek ayar dosyasına dokunmadan çalışır
- **Samsung TV kumandası** — 8002 kanalı + Wake-on-LAN

> Bu proje **geliştirici/meraklı** aracıdır. Kendi cihazlarını incelemek için
> yazıldı. Başkasının cihazına izinsiz erişim için kullanılmamalıdır.

## Dosyalar

| Dosya | İş |
|---|---|
| `btcore.py` | Çekirdek: tarama, cihaz modeli, isim çözümleme, WOL, ayarlar, dışa aktarma |
| `btmenu.py` | Etkileşimli menü (masaüstü kısayolu bunu açar) |
| `btcli.py` | Komut satırı — cron/otomasyon için |
| `btcrypto.py` | Şifreleme katmanı: sonda, bonding, MiBeacon AES-CCM |
| `bttv.py` | Samsung TV kumandası (8002 kanalı) + Wake-on-LAN |
| `kur.py` / `kur.cmd` | Yeni makineye kurulum (venv + bağımlılık + adaptör testi) |
| `paketle.py` | Başka makineye taşımak için zip üretir |

Venv: `.v/` — `bleak`, `cryptography` kurulu.

## Hızlı başlangıç

```
BT Konsol.cmd                 masaüstü kısayolu (menü)
btmenu.cmd                    menü
btcli.cmd tara                tek seferlik tarama
```

## Başka bilgisayarda çalıştırma

Taşınabilir. Kodda sabit kullanıcı yolu yok; durum `%LOCALAPPDATA%` altında,
yani her kullanıcı kendi ayarını tutar. Windows'a özgü olan tek şey WinRT/winreg
kullanımı — Linux'ta çalışmaz, Win 10/11'de çalışır.

**Gereksinimler:** Windows 10 (1809+) veya 11, Bluetooth 4.0+ adaptör,
Python 3.10+.

**Yeni makinede:**

```
1. Bu klasörü kopyala (veya bt-konsol.zip'i çıkar)
2. kur.cmd çift tıkla
3. btmenu.cmd
```

`kur.cmd` şunları yapar: Python sürümünü denetler, `.v` sanal ortamını kurar,
`bleak` + `cryptography` yükler (winrt paketleri bleak ile gelir), adaptörü
açıp gerçek bir BLE taramasıyla doğrular. Yönetici hakkı istemez.

`kur.cmd --kontrol` sadece denetler, hiçbir şey kurmaz.

**Zip üretmek için** (kendine veya başkasına göndermek için):

```
python paketle.py --yer C:\bt-konsol.zip
```

11 dosya, ~39 KB. `.v` pakete girmez — hedefte `kur.cmd` onu yeniden kurar
(sanal ortam mutlak yol ve Python sürümüne bağlıdır, kopyalanamaz).

**Taşınmayan şeyler:**

- Takma adlar, gizli cihaz listesi, TV token'ı (`%LOCALAPPDATA%\hermes\ble\`)
  makineye özeldir — yeni makinede yeniden verilir.
- Windows kayıt defterindeki cihaz isimleri o makinenin eşleşme geçmişidir.
  Yeni makinede hiçbir cihaz "tanıdık" görünmez, tarama hepsini "bilinmeyen"
  olarak listeler ta ki eşleşene kadar.
- TV ayarları bu evin IP/MAC'i ile gelir. Başka ağda:
  `btcli.cmd ayar tv_ip 192.168.1.x` ve `btcli.cmd ayar tv_wifi_mac AA:BB:...`

## Menü

```
[1] Cihaz tara           canlı sayaç, süre ayardan
[2] Cihaz seç            numara gir → cihaz menüsü
[3] Adaptör durumu / aç  WinRT radyo API (yönetici gerekmez)
[4] Kim evde             varlık değişimi (gelen / giden)
[5] Kırılabilirlik       AES-128 entropi raporu + gerçek yollar
[6] Ayarlar              süre, filtre, gizli, takma adlar
[7] Kayıtlı cihazlar     Windows BTHPORT kayıtları
```

Tarama tablosu: sıra · **CİHAZ** · MAC · sinyal barı · dBm · mesafe · tür.
`*` işareti cihazın eşleşmiş veya takma adlı olduğunu gösterir.

Cihaz menüsü türe göre şekillenir:

- **TV** → TV işlemleri (aç / kapat / ses / tuş / kumanda eşleştirme), ping
- **Termometre** → sıcaklık-nem-pil, MiBeacon çözümleme
- **Hepsi** → pil, şifreleme sondası, eşleştirme, GATT dökümü, ad okuma,
  sinyal izleme, takma ad, gizle, MAC kopyala

## Komut satırı

```
btcli.cmd tara                        tablo
btcli.cmd tara --json                 JSON (pipe için)
btcli.cmd tara --json C:\x.json       dosyaya
btcli.cmd tara --csv C:\x.csv         CSV
btcli.cmd tara --sure 10 --min-rssi -75 --bilinen
btcli.cmd tara --takma --pil          eksik isimleri ve pili tamamla
```

```
btcli.cmd izle --sure 15              bir tur, sadece değişimi bas
btcli.cmd izle --dongu 120            sürekli izleme
```

`izle` soğuk başlangıçta susar (herkes "yeni" olmasın diye). Durum dosyası
`%LOCALAPPDATA%\hermes\ble\durum.json`. Eşik `varlik_esigi_sn` (varsayılan 300).

```
btcli.cmd cihazlar                    Windows kayıtları + anahtar durumu
btcli.cmd adlandir <MAC> "Salon"      takma ad (boş = sil)
btcli.cmd gizle <MAC> [--geri-al]     listeden gizle
btcli.cmd pil <MAC>                   pil yüzdesi
btcli.cmd sinyal <MAC> --sure 15      RSSI sparkline
btcli.cmd adaptor [--ac]              durum / aç
btcli.cmd ayar                        tüm ayarlar
btcli.cmd ayar tarama_suresi 25       tek ayar
btcli.cmd tv [ac|kapat|tus KEY_VOLUP] TV
```

## Ayarlar

`%LOCALAPPDATA%\hermes\ble\ayarlar.json` — bozuk dosya sessizce varsayılana döner.

| Anahtar | Varsayılan | Anlam |
|---|---|---|
| `tarama_suresi` | 20 | saniye |
| `min_rssi` | -127 | altındaki cihazlar gizlenir |
| `sadece_bilinen` | false | yalnızca eşleşmiş/takma adlı |
| `gizli` | [] | hiç gösterilmeyecek MAC'ler |
| `takma_adlar` | {} | MAC → ad |
| `tv_ip` / `tv_port` | 192.168.1.20 / 8001 | TV |
| `tv_wifi_mac` | 11:22:33:44:55:0B | WOL hedefi (BLE MAC + 1) |
| `varlik_esigi_sn` | 300 | "artık yok" eşiği |
| `sinyal_izleme_suresi` | 30 | canlı izleme süresi (sn) |
| `gecmis_yaz` | false | her taramayı `gecmis.csv`'ye ekle |

## İsim çözümleme

"bilinmeyen" sorununun üç katmanı:

1. **Reklam adı** — cihaz yayınlıyorsa doğrudan alınır.
2. **Windows kayıt defteri** — `BTHPORT\Parameters\Devices\<mac>` altındaki
   `Name`, `COD` (Class of Device), `ManufacturerId`. Yönetici gerekmez.
   Bu sayede Xiaomi tartı ve Marshall kulaklık isimleriyle göründü.
3. **GATT 0x2A00** — reklamda ad yoksa bağlanıp sorulur (`--takma` / menüde
   "Cihaz adını oku"), istenirse takma ad olarak kaydedilir.

Kalan "bilinmeyen"ler gerçekten ad yayınlamayan rastgele BLE cihazları
(telefonların rastgele MAC'leri, çevre sensörleri).

## TV notu

TV'yi açan şey Bluetooth **değil**. BLE taraması TV'yi bulur ve kimliğini
doğrular; güç sinyali Wake-on-LAN ile gider:

- WiFi MAC = BLE MAC + 1 → `11:22:33:44:55:0B`
- UDP 9 ve 7, broadcast
- açılış ~5 saniye, sonra `192.168.1.20:8001` bağlantısıyla doğrulanır

Kumanda kanalı `wss://192.168.1.20:8002/api/v2/channels/samsung.remote.control`.
İlk bağlantıda TV ekranında **"İzin ver"** penceresi çıkar; onaylanınca token
döner ve `%LOCALAPPDATA%\hermes\ble\tv-token.txt`'ye yazılır.

WebSocket istemcisi sıfırdan yazıldı (harici bağımlılık yok). Yerel echo
sunucusuyla test edildi: çerçeve sarması, 126/127 uzunluk biçimleri, token
çıkarma. TV'nin kendisiyle eşleştirme yapılmadı — ekranda izin penceresi
açacağı için kullanıcı onayı bekliyor.

## Şifreleme katmanı

```
.v\Scripts\python.exe btcrypto.py --selftest
.v\Scripts\python.exe btcrypto.py --sonda <MAC>
.v\Scripts\python.exe btcrypto.py --entropi
.v\Scripts\python.exe btcrypto.py --yollar
.v\Scripts\python.exe btcrypto.py --anahtarlar
```

- `--selftest` yapay vektörle AES-CCM hattını uçtan uca doğrular
- `--sonda <MAC>` her karakteristiği okumayı dener, ATT hata kodundan
  koruma seviyesini çıkarır (`0x05` kimlik, `0x0F` şifreleme, hata yok = açık)
- `--entropi` AES-128 kaba kuvvet süresini hesaplar
- `--yollar` gerçekten işe yarayan 5 yolu listeler
- `--anahtarlar` LE anahtarı olan cihazlar (SYSTEM yetkisi ister)

Ölçülen: LYWSD03MMC stok firmware `2.1.1_0159`, 38 karakteristik,
24'ü düz metin, **0 korumalı**. `ebe0ccc1` = `0b0939430a` → 23.15 °C, %57 nem.

MiBeacon reklamı (`58585b05...`) şifreli ve çözülmesi bind key ister, ama
GATT zaten düz metin verdiği için gerekmiyor.

## Bilinen sınırlar

- `BleakScanner` yalnızca BLE görür. Klasik Bluetooth cihazlar (Marshall
  kulaklık gibi) taramada çıkmaz — sadece kayıt defterinde görünür.
- Xiaomi termometreler sürekli bağlantı kabul etmez; ~10 sn'lik reklam
  penceresinde yakalanmalı. Bağlantı 2 kez denenir, sonra "düğmesine bas" der.
- Tartı gibi cihazlar yalnızca kullanılırken bağlanır — pil okuma çoğu zaman
  boş döner, bu bir hata değil.
- Mesafe hesabı duvar/gövde engelini bilmez, kaba tahmindir.
- Eşleştirme cihaz durumunu değiştirir; çalışan bir toplayıcı varsa
  (`ortam.py`) önce onu durdur.
- `adaptor_durumu()` PowerShell çağırır (~1.5 sn). Sonuç 45 saniye önbelleğe
  alınır; adaptör değişikliği 45 sn gecikmeyle görünür (`taze=True` zorlar).
- Sensörler aralıklı yayın yapar; LYWSD03MMC bazen 20 saniyede tek paket
  göndermez. Canlı izleme bu yüzden 30 sn varsayılanla çalışır ve beklerken
  geçen süreyi gösterir. Hiç yakalanmazsa "bu sürede yayın yakalanmadı" der —
  bu bir arıza değil, uyku döngüsü. Süreyi `sinyal_izleme_suresi` ile artır.

## Dayanıklılık notları

Araç, tek bir hatanın menüyü kapatmaması için tasarlandı:

- Cihaz işlemlerinde beklenmedik hata menüye döner (`işlem başarısız: ...`),
  program kapanmaz.
- `stdin` kapanırsa (pipe, zamanlanmış görev, terminal kapanması) menüler
  sonsuz dönmek yerine temiz çıkar. Önceden bu bir CPU yakan döngüydü.
- Çıktı kodlaması UTF-8'e sabitlenir. Türkçe Windows'ta varsayılan `cp1254`
  olduğu için blok/simge karakterleri `UnicodeEncodeError` veriyordu; artık
  her makinede aynı.
- `.cmd` sarmalayıcıları `PYTHONPATH`/`PYTHONHOME` değişkenlerini temizler.
  Başka bir uygulamanın (IDE, ajan ortamı) `PYTHONPATH`'i yabancı
  `site-packages` sızdırıp `winrt` sürümlerini karıştırabiliyor; bu, BLE
  bağlantısını `load_projection` hatasıyla sessizce öldürüyordu.
- PowerShell tam yoluyla çağrılır; dar `PATH`'li zamanlanmış görevlerde de
  adaptör durumu okunur.

## Örnek: varlık izleme

Zamanlanmış görev veya cron ile:

```
btcli.cmd izle --sure 20 --dongu 300
```

Sadece değişim olduğunda satır basar; sessiz kaldığı sürece bildirim üretmez.

## Test (kendi ayarlarına dokunmaz)

```
python test.py            hepsi (ağ testleri dahil, ~95 sn)
python test.py --hizli    ağ gerektirenleri atla (~10 sn)
python test.py --liste    test adlarını yaz
```

`test.py` ayarları `%TEMP%\bt-konsol-test` altına yönlendirir
(`HERMES_BLE_DIR`) ve bitince siler. Sonunda **gerçek `ayarlar.json`'ın
değişip değişmediğini kontrol eder** — değiştiyse uyarır.

Bu koruma sonradan eklendi. Sebebi gerçek bir olay: elle yazılmış bir menü
testi her cihaza "listeden gizle" ve "takma ad ver" seçeneklerini uyguladı,
sonuçta TV dahil 7 cihaz ayar dosyasında `gizli` listesine düştü ve tarama
onları sessizce atladı. Kullanıcı "TV listede çıkmıyor" dedi, sorun taramada
değil ayar dosyasındaydı.

Kendi denemelerini de izole et:

```
set HERMES_BLE_DIR=%TEMP%\bt-deneme
python btmenu.py
```

## Gizli cihaz uyarısı

Listeden gizlenen cihazlar taramada görünmez, ama artık sessiz de kalmaz:
özet satırının altında "N cihaz listeden gizli" yazar.

## Cihaz seçimi

`1` (Cihaz tara) → tarama biter → **tek ekranda** tüm cihazlar listelenir,
en yakın en üstte. Numara gir, işlem menüsü açılır.

```
  15 cihaz · en yakın en üstte
   #  CİHAZ                dBm  YAKINLIK   MAC                TÜR
   1* Salon           -50  <0.5 m     11:22:33:44:55:03  Sıcaklık/nem
   2* Xiaomi tartı    -52  <0.5 m     11:22:33:44:55:01  Tartı
   4* Salon TV         -54  ~56 cm     11:22:33:44:55:0A  Televizyon
   9  bilinmeyen           -78  zayıf      D6:C8:5A:00:00:04  —
  15  Samsung              -86  çok zayıf  11:22:33:44:55:0C  —
```

- `*` = tanıdık (Windows'ta eşleşmiş veya takma adı var)
- Sıralama sinyal gücüne göre: en yakın en üstte
- `r` yeniden tara · `0` ana menü
- Liste her çizimde ekran temizlenir, üst satırlar kaymaz

`YAKINLIK` sütunu iç mekânda kabadır: `-78 dBm` altında metre yerine
`zayıf` / `çok zayıf` yazar (duvar 10 dB'ye kadar yutuyor).

### Bayat cihazlar

BLE yayını gönüllüdür; bir cihaz 30 saniyelik taramada paket göndermezse
listedan düşer. Son 60 dakikada görülen tanıdık cihazlar listenin sonuna
eklenir ve seçilebilir — adresi bilinen cihaza bağlanmak için yayın gerekmez.

## Cihaz isimleri: gömülü veritabanı

Taramada adını yayınlamayan cihazlar eskiden `bilinmeyen` görünüyordu. Artık
üç kaynak birleşiyor:

| Kaynak | Ne verir | Kayıt |
|---|---|---|
| IEEE MA-L/MA-M/MA-S | MAC öneki → kuruluş adı | 54.402 |
| Bluetooth SIG Company ID | reklam paketindeki şirket kimliği → marka | 4.065 |
| Bluetooth SIG Service UUID | servis → ad ("Xiaomi", "Weight Scale") | 802 |

Veritabanı `veri/` klasöründe **pakete dahil** (zip 560 KB). İlk kurulumda
internet gerekmez.

```
1* Xiaomi tartı   -52  Tartı          11:22:33:44:55:01
2  Apple …235F         -48  Apple cihazı   11:22:33:44:55:0D
3* Salon TV        -54  Televizyon     11:22:33:44:55:0A
9  Samsung …3279       -82  —              68:FC:CA:00:00:01
```

### Neden hâlâ "Apple …235F" gibi isimler var

Telefonlar ve modern kulaklıklar **MAC'lerini rastgeleleştirir** (gizlilik
özelliği). Böyle bir adresin IEEE kaydı yoktur. Bu cihazlar için marka, reklam
paketindeki Bluetooth SIG şirket kimliğinden bulunur — ama model adı hiçbir
veritabanında yoktur, çünkü cihaz onu yayınlamıyor.

Cihaza bir kez takma ad ver, bir daha aramazsın:

```
btcli.py adlandir 11:22:33:44:55:0D "Ahmet'in telefonu"
```

### Veritabanını güncelle

```
python veritabani.py --guncelle      # indir + derle (~15 sn, 1.2 MB)
python veritabani.py --durum         # kaç kayıt var
python veritabani.py --ara CC:20:AC  # tek MAC sorgula
```

Menüden: **Ayarlar → [7] Cihaz veritabanı** → durum / güncelle / MAC sorgula.

IEEE veritabanı ayda bir güncellenir; 6 ayda bir tazelemek yeterli.

### Üretici ≠ marka

IEEE kaydı çoğu zaman **yonga üreticisini** verir, markayı değil:

```
A4:C1:38 → Telink Semiconductor   (ama bu MAC'i Xiaomi sensörleri kullanır)
CC:4D:75 → Xiaomi Software        (doğrudan marka)
```

Bu yüzden küratörlü kısa liste (`btcore._OUI`) IEEE'den **önce** denenir —
senin evindeki Xiaomi sensörleri "Telink" değil "Xiaomi" görünsün diye.

### Rastgele MAC

Yerel biti set olan adresler (`x2:`, `xA:`, `x6:`, `xE:` ile başlayan ikinci
nibble) rastgele MAC'tir; OUI araması yanlış marka gösterebileceği için
atlanır. Listede `rastgele MAC` yazar.

---

## Yasal uyarı

Bu araç **kendi cihazlarınızı incelemek** için yazılmıştır. Başkasına ait
cihazlara, ağlara veya hesaplara izinsiz erişim için kullanılması suçtur
(TCK 243-245 ve ilgili mevzuat) ve bu projenin amacı dışındadır.

BLE şifreleme çözme katmanı (MiBeacon AES-CCM) yalnızca **sahibi olduğunuz
veya açıkça izin verilen** cihazlarda çalıştırılmalıdır. Cihaz kimliği,
anahtar ve token çıktıları kişisel veri sayılır; paylaşmayın.

Bu yazılım hiçbir üreticiyle bağlantılı değildir ve onlar tarafından
onaylanmamıştır. Xiaomi, Roborock, Samsung ve diğer markalar ilgili
şirketlerin tescilli markalarıdır; burada yalnızca desteklenen cihazları
belirtmek için kullanılmıştır (nominatif kullanım).

Yazılım "olduğu gibi" sunulur. Donanım, yazılım veya veri kaybından doğacak
sonuçlardan yazar sorumlu tutulamaz. Kendi riskinizle kullanın.

---

## Katkı

Çatal açıp geliştirmek serbesttir.

```bash
git clone https://github.com/miltech0/bt-konsol.git
cd bt-konsol
python -m venv .v && .v\Scripts\pip install -r requirements.txt
python test.py --hizli     # 29 test geçmeli
python btmenu.py           # menü
```

Katkı kabul koşulları: `python test.py` yeşil olmalı; kişisel veri
(cihaz token'ı, gerçek MAC, ev ağı IP'si) içeren test/örnek commit'lenmemeli.
