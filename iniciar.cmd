@echo off
cd /d "%~dp0"
py -3.12 -m k1c
if errorlevel 1 pause
