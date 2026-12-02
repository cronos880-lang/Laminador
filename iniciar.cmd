@echo off
cd /d "%~dp0"
rem Python 3.12 si existe; si no, el Python 3 mas reciente.
py -3.12 -c "import tkinter" >nul 2>&1
if not errorlevel 1 (
    py -3.12 -m k1c
) else (
    py -3 -m k1c
)
if errorlevel 1 pause
