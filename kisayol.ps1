$hedef = Join-Path $env:LOCALAPPDATA 'Programs\BTKonsol'
$exe = Join-Path $hedef 'BT Konsol.exe'

if (-not (Test-Path $exe)) { "HATA: exe yok -> $exe"; exit 1 }

$s = New-Object -ComObject WScript.Shell
$olusturulan = @()

# Masaüstü
$masaustu = [Environment]::GetFolderPath('Desktop')
$lnk = Join-Path $masaustu 'BT Konsol.lnk'
$l = $s.CreateShortcut($lnk)
$l.TargetPath = $exe
$l.WorkingDirectory = $hedef
$l.IconLocation = "$exe,0"
$l.Description = 'BT Konsol - Bluetooth tarayici ve yonetici'
$l.Save()
$olusturulan += $lnk

# Başlat menüsü
$baslat = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
$lnk2 = Join-Path $baslat 'BT Konsol.lnk'
$l2 = $s.CreateShortcut($lnk2)
$l2.TargetPath = $exe
$l2.WorkingDirectory = $hedef
$l2.IconLocation = "$exe,0"
$l2.Save()
$olusturulan += $lnk2

$olusturulan | ForEach-Object { "OK: $_" }
