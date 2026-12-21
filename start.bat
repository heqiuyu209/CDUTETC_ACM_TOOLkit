@echo off
cd /d "%~dp0"
python -B console.py %*
if errorlevel 1 pause
