@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
set PY=python
if exist "C:\iatrading_venv\Scripts\python.exe" set PY=C:\iatrading_venv\Scripts\python.exe
"%PY%" "%~dp0iatrading_ui.py"
if errorlevel 1 pause
