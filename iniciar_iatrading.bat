@echo off
rem Ejecuta una sesión del agente; los errores y pausas se muestran para revisión.
rem Usa el entorno Python 3.12 (C:\iatrading_venv) si existe; si no, el python del sistema.
rem Para detenerlo: pulsa Ctrl+C. Para supervisión usa iniciar_ui.bat.
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONWARNINGS=ignore
cd /d "%~dp0"
set PY=python
if exist "C:\iatrading_venv\Scripts\python.exe" set PY=C:\iatrading_venv\Scripts\python.exe
echo Usando: %PY%
"%PY%" agente_iatrading.py
if errorlevel 1 echo El agente finalizó con error; revisa el mensaje anterior y el último informe.
