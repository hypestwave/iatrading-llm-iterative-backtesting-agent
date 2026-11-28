@echo off
rem Ejecuta el agente en bucle continuo; si se cae, lo reinicia a los 10 s.
rem Usa el entorno Python 3.12 (C:\iatrading_venv) si existe; si no, el python del sistema.
rem Para detenerlo: cierra esta ventana o pulsa Ctrl+C dos veces.
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONWARNINGS=ignore
cd /d "%~dp0"
set PY=python
if exist "C:\iatrading_venv\Scripts\python.exe" set PY=C:\iatrading_venv\Scripts\python.exe
echo Usando: %PY%
:inicio
"%PY%" agente_iatrading.py
echo [%date% %time%] El agente se detuvo. Reiniciando en 10 s...
timeout /t 10 /nobreak >nul
goto inicio
