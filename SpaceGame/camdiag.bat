@echo off
title SpaceGame - camera check
cd /d "%~dp0"
echo Checking cameras, one moment...
(
echo === Cameras and imaging devices ===
powershell -NoProfile -Command "Get-PnpDevice -PresentOnly | Where-Object { $_.Class -in @('Camera','Image') -or $_.FriendlyName -match 'cam|logi|video|C9[0-9][0-9]|C[0-9]{3}' } | Format-List FriendlyName,Class,Status,Problem,InstanceId"
echo === Driver files present ===
if exist %SystemRoot%\System32\drivers\usbvideo.sys (echo usbvideo.sys present) else (echo usbvideo.sys MISSING)
if exist %SystemRoot%\System32\DriverStore\FileRepository\usbvideo.inf_* (echo usbvideo driver package present) else (echo usbvideo driver package MISSING)
dir /b %SystemRoot%\INF\usbvideo.inf 2^>nul
echo === Problem devices ===
powershell -NoProfile -Command "Get-PnpDevice -PresentOnly | Where-Object { $_.Status -ne 'OK' } | Format-List FriendlyName,Class,Status,Problem,InstanceId"
echo === OpenCV camera test ===
"%LOCALAPPDATA%\Programs\Python\Python312\python.exe" server\camtest.py
) > camdiag.txt 2>&1
echo Done.
timeout /t 2 >nul
