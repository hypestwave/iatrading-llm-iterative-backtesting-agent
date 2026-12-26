@echo off
chcp 65001 >nul
setlocal
set PYTHONUTF8=1
cd /d "%~dp0"
echo.
echo ============================================================
echo  IATRADING - Inicio y diagnostico de conectividad
echo  1. Prueba Internet y reconecta el perfil Wi-Fi guardado.
echo  2. Arranca Ollama y espera la API local.
echo  3. Abre el centro de operaciones.
echo  CPU por defecto: 4 hilos o el maximo disponible.
echo ============================================================
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0recuperar_wifi.ps1"
if errorlevel 1 echo AVISO: no se confirmo Internet; se intentara iniciar Ollama igualmente.

set OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe
if not exist "%OLLAMA_EXE%" set OLLAMA_EXE=ollama.exe
echo [Ollama] Comprobando el servicio local...
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$u='http://127.0.0.1:11434/api/tags'; try { Invoke-RestMethod -Uri $u -TimeoutSec 2 | Out-Null; exit 0 } catch { }; $exe=$env:OLLAMA_EXE; if ($exe -eq 'ollama.exe') { $cmd=Get-Command ollama.exe -ErrorAction SilentlyContinue; if ($cmd) { $exe=$cmd.Source } }; Start-Process -FilePath $exe -ArgumentList 'serve' -WindowStyle Hidden; for ($i=0; $i -lt 60; $i++) { Start-Sleep -Seconds 2; try { Invoke-RestMethod -Uri $u -TimeoutSec 2 | Out-Null; exit 0 } catch { } }; exit 1"
if errorlevel 1 (
  echo ERROR: Ollama no estuvo disponible tras 120 segundos.
  pause
  exit /b 1
)
echo [Ollama] API local disponible.
set PY=python
if exist "C:\iatrading_venv\Scripts\python.exe" set PY=C:\iatrading_venv\Scripts\python.exe
echo [IATRADING] Abriendo la interfaz...
"%PY%" "%~dp0iatrading_ui.py"
endlocal
