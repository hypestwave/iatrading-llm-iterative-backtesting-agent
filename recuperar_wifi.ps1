$ErrorActionPreference = 'SilentlyContinue'
$delaySeconds = 15
$failuresBeforeRestart = 3
$restartLimit = 10
$restartWindowSeconds = 600
$restartFile = Join-Path $PSScriptRoot 'memoria\reinicios_conectividad.json'

function Test-Internet {
    foreach ($target in @(@('1.1.1.1', 443), @('8.8.8.8', 443))) {
        $client = [System.Net.Sockets.TcpClient]::new()
        try {
            $task = $client.ConnectAsync($target[0], [int]$target[1])
            if ($task.Wait(3000) -and $client.Connected) { return $true }
        } catch { }
        finally { $client.Dispose() }
    }
    return $false
}

function Connect-SavedWifi {
    $text = (& netsh.exe wlan show interfaces 2>&1 | Out-String)
    $interfaces = [regex]::Matches($text, '(?im)^\s*(?:Name|Nombre)\s*:\s*(.+?)\s*$') |
        ForEach-Object { $_.Groups[1].Value.Trim() } | Select-Object -Unique
    $profilesText = (& netsh.exe wlan show profiles 2>&1 | Out-String)
    $profiles = [regex]::Matches($profilesText, '(?im)^\s*(?:All User Profile|Perfil de todos los usuarios|Perfil de usuario actual)\s*:\s*(.+?)\s*$') |
        ForEach-Object { $_.Groups[1].Value.Trim() } | Select-Object -Unique
    if (-not $profiles) { Write-Host '[Wi-Fi] No hay perfiles guardados visibles para esta cuenta.'; return $false }
    if (-not $interfaces) { $interfaces = @('') }
    foreach ($interface in $interfaces) {
        if ($interface) {
            Write-Host "[Wi-Fi] Reiniciando enlace del adaptador '$interface'."
            & netsh.exe wlan disconnect "interface=$interface" 2>&1 | ForEach-Object { Write-Host $_ }
            Start-Sleep -Seconds 2
        }
        foreach ($profile in $profiles) {
            Write-Host "[Wi-Fi] Intentando perfil guardado '$profile' en '$interface'."
            if ($interface) { & netsh.exe wlan connect "name=$profile" "interface=$interface" 2>&1 | ForEach-Object { Write-Host $_ } }
            else { & netsh.exe wlan connect "name=$profile" 2>&1 | ForEach-Object { Write-Host $_ } }
            Start-Sleep -Seconds 4
            if (Test-Internet) { return $true }
        }
    }
    return $false
}

function Get-RestartHistory {
    try {
        $now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
        return @((Get-Content -LiteralPath $restartFile -Raw | ConvertFrom-Json) |
            Where-Object { [long]$_ -gt ($now - $restartWindowSeconds) })
    } catch { return @() }
}

function Invoke-CancellableRestart {
    $history = @(Get-RestartHistory)
    if ($history.Count -ge $restartLimit) {
        Write-Host "[RECUPERACION] Tope de $restartLimit reinicios en 10 minutos alcanzado. Se mantiene el bloqueo y se continúa intentando Wi-Fi."
        return
    }
    $history += [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    New-Item -ItemType Directory -Force -Path (Split-Path $restartFile) | Out-Null
    $history | ConvertTo-Json | Set-Content -LiteralPath $restartFile -Encoding UTF8
    Write-Host '[RECUPERACION] Reinicio en 30 segundos. Pulsa ESC en cualquier momento para cancelarlo.'
    & shutdown.exe /r /t 30 /c 'IATRADING espera conectividad a Internet; reinicio de recuperacion.' | Out-Null
    for ($remaining = 30; $remaining -gt 0; $remaining--) {
        Write-Host "[RECUPERACION] Reinicio en $remaining s. Para cancelar ejecuta 'shutdown /a'."
        Start-Sleep -Seconds 1
    }
}

$failures = 0
while ($true) {
    Write-Host '[Internet] Verificando conectividad externa...'
    if (Test-Internet) {
        Write-Host '[Internet] Conectividad confirmada. Se permite continuar el inicio.'
        exit 0
    }
    $failures++
    Write-Host "[Internet] Sin salida externa ($failures/$failuresBeforeRestart). Se buscarán redes guardadas y se solicitará reconexión."
    [void](Connect-SavedWifi)
    if (Test-Internet) { continue }
    if ($failures -ge $failuresBeforeRestart) {
        Invoke-CancellableRestart
        $failures = 0
    }
    Write-Host "[Internet] IATRADING permanece bloqueado. Nuevo intento en $delaySeconds segundos."
    Start-Sleep -Seconds $delaySeconds
}
