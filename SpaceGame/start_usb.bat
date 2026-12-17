@echo off
title SpaceGame - USB cable link
cd /d "%~dp0"
rem Lets the Quest reach this laptop down a USB cable instead of Wi-Fi.
rem One-time setup on the Quest: turn on Developer Mode (Meta Horizon app on your phone > Devices > Developer Mode),
rem plug the cable in, and accept "Allow USB debugging" inside the headset.
if not exist tools mkdir tools
if not exist tools\platform-tools\adb.exe (
  echo Getting Android platform-tools ^(adb^) from Google - one time only...
  curl.exe -sL -o tools\platform-tools.zip https://dl.google.com/android/repository/platform-tools-latest-windows.zip
  tar -xf tools\platform-tools.zip -C tools
  del tools\platform-tools.zip
)
tools\platform-tools\adb.exe devices
tools\platform-tools\adb.exe reverse tcp:8443 tcp:8443
if errorlevel 1 (
  echo.
  echo Couldn't reach the Quest. Check: cable plugged in, Developer Mode on, and "Allow USB debugging" accepted in the headset.
) else (
  echo.
  echo Done. On the Quest, open the Browser and go to:  https://localhost:8443
  echo ^(Run start.bat too if it isn't already running.^)
)
pause
