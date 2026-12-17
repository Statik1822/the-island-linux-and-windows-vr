@echo off
cd /d "%~dp0"
"%LOCALAPPDATA%\Programs\Python\Python312\python.exe" server\phonetest.py > phonetest.txt 2>&1
type phonetest.txt
timeout /t 4 >nul
