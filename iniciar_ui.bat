@echo off
chcp 65001 >nul
setlocal
set PYTHONUTF8=1
cd /d "%~dp0"
echo.
echo ============================================================
echo  IATRADING - Inicio automatico y recuperacion
echo  Fase 1/3: comprobando Internet y perfil Wi-Fi guardado.
echo  Fase 2/3: iniciando Ollama y esperando su API local.
echo  Fase 3/3: abriendo el centro de operaciones.
echo  Inferencia: 4 hilos CPU o el maximo disponible.
echo ============================================================
echo.
set WIFI_OK=0
for /L %%I in (1,1,3) do (
  echo [Wi-Fi] Intento %%I de 3: prueba de Internet y reconexion si hace falta...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $r=Invoke-WebRequest -UseBasicParsing -Uri 'http://www.msftconnecttest.com/connecttest.txt' -TimeoutSec 5; if ($r.Content.Trim() -eq 'Microsoft Connect Test') { exit 0 } } catch {}; $x=netsh wlan show interfaces; $m=$x | Select-String 'Name|Nombre' | Select-Object -First 1; $p=$x | Select-String 'Perfil' | Select-Object -First 1; if ($m -and $p -and $m.ToString() -match ':\\s*(.+)$') { $iface=$Matches[1].Trim(); if ($p.ToString() -match ':\\s*(.+)$') { netsh wlan connect name=$($Matches[1].Trim()) interface=$iface 2>&1 | Out-Null } }; exit 1"
  if not errorlevel 1 set WIFI_OK=1
  if "%%I"=="3" goto WIFI_DONE
  timeout /t 15 /nobreak >nul
)
:WIFI_DONE
if "%WIFI_OK%"=="1" echo [Wi-Fi] Internet disponible.
if "%WIFI_OK%"=="0" echo AVISO: Internet no disponible tras 3 intentos. IATRADING iniciara sin conexion externa.
set OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe
if not exist "%OLLAMA_EXE%" set OLLAMA_EXE=ollama.exe
powershell -NoProfile -ExecutionPolicy Bypass -Command "$u='http://127.0.0.1:11434/api/tags'; try { Invoke-RestMethod -Uri $u -TimeoutSec 2 | Out-Null; exit 0 } catch { }; $exe=$env:OLLAMA_EXE; if ($exe -eq 'ollama.exe') { $cmd=Get-Command ollama.exe -ErrorAction SilentlyContinue; if ($cmd) { $exe=$cmd.Source } }; Start-Process -FilePath $exe -ArgumentList 'serve' -WindowStyle Hidden; for ($i=0; $i -lt 60; $i++) { Start-Sleep -Seconds 2; try { Invoke-RestMethod -Uri $u -TimeoutSec 2 | Out-Null; exit 0 } catch { } }; exit 1"
if errorlevel 1 (
  echo ERROR: Ollama no estuvo disponible tras 120 segundos. Revisa el servicio y vuelve a iniciar.
  pause
  exit /b 1
)
echo [Ollama] Servicio local disponible.
set PY=python
if exist "C:\iatrading_venv\Scripts\python.exe" set PY=C:\iatrading_venv\Scripts\python.exe
"%PY%" "%~dp0iatrading_ui.py"
endlocal
