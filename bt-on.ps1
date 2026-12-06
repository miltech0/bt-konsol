Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($op, $type) {
    $task = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op))
    $task.Wait(8000) | Out-Null
    if ($task.IsCompleted) { $task.Result } else { $null }
}

[Windows.Devices.Radios.Radio,Windows.Devices.Radios,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioAccessStatus,Windows.Devices.Radios,ContentType=WindowsRuntime] | Out-Null

$op = [Windows.Devices.Radios.Radio]::GetRadiosAsync()
$radios = Await $op ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])

foreach ($r in $radios) {
    "RADYO: $($r.Name)  kind=$($r.Kind)  state=$($r.State)"
}

$bt = $radios | Where-Object { $_.Kind -eq [Windows.Devices.Radios.RadioKind]::Bluetooth } | Select-Object -First 1
if ($bt) {
    if ($bt.State -eq [Windows.Devices.Radios.RadioState]::Off) {
        "kapali -> aciliyor"
        $st = Await ($bt.SetStateAsync([Windows.Devices.Radios.RadioState]::On)) ([Windows.Devices.Radios.RadioAccessStatus])
        "SetState sonuc: $st"
        Start-Sleep -Seconds 3
        "yeni durum: $($bt.State)"
    } else {
        "zaten acik: $($bt.State)"
    }
} else {
    "Bluetooth radyosu bulunamadi"
}
