@echo off
title SpaceGame - finding webcams
cd /d "%~dp0"
"%LOCALAPPDATA%\Programs\Python\Python312\python.exe" server\camtest.py
timeout /t 4 >nul
