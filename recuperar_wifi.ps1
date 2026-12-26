$ErrorActionPreference = 'SilentlyContinue'
$attempts = 3
$delaySeconds = 15

function Test-Internet {
    foreach ($target in @(@('1.1.1.1', 443), @('8.8.8.8', 443))) {
        $client = [System.Net.Sockets.TcpClient]::new()
        try {
            $task = $client.ConnectAsync($target[0], [int]$target[1])
            if ($task.Wait(2500) -and $client.Connected) { return $true }
        } catch { }
        finally { $client.Dispose() }
    }
    return $false
}

for ($attempt = 1; $attempt -le $attempts; $attempt++) {
    Write-Host "[Wi-Fi] Intento ${attempt}/${attempts}: comprobando salida a Internet..."
    if (Test-Internet) {
        Write-Host '[Wi-Fi] Internet disponible.'
        exit 0
    }

    $text = (& netsh.exe wlan show interfaces 2>&1 | Out-String)
    $interface = [regex]::Match($text, '(?im)^\s*(?:Name|Nombre)\s*:\s*(.+?)\s*$').Groups[1].Value.Trim()
    $profile = [regex]::Match($text, '(?im)^\s*Perfil\s*:\s*(.+?)\s*$').Groups[1].Value.Trim()
    if ($interface -and $profile) {
        Write-Host "[Wi-Fi] Solicitando reconexion al perfil '$profile' en '$interface'."
        & netsh.exe wlan connect "name=$profile" "interface=$interface" 2>&1 | ForEach-Object { Write-Host $_ }
        Start-Sleep -Seconds 3
        if (Test-Internet) {
            Write-Host '[Wi-Fi] Internet restablecido.'
            exit 0
        }
    } else {
        Write-Host '[Wi-Fi] Windows no reporta interfaz/perfil WLAN conectado.'
    }

    if ($attempt -lt $attempts) {
        Write-Host "[Wi-Fi] Siguiente intento en $delaySeconds segundos."
        Start-Sleep -Seconds $delaySeconds
    }
}

Write-Host '[Wi-Fi] Internet no disponible tras tres intentos.'
exit 1
