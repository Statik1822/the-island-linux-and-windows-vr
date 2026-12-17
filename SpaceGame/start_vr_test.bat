@echo off
title SpaceGame - VR test server
cd /d "%~dp0"
set PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe
if not exist "%PY%" set PY=py
if not exist certs mkdir certs
if not exist tools mkdir tools

rem ---- one-time downloads (after this, nothing comes from the internet) ----
if not exist web\three.min.js (
  echo Getting three.js ^(the 3D engine^)...
  curl.exe -sL -o web\three.min.js https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js
)
if not exist tools\mkcert.exe (
  echo Getting mkcert ^(makes the security certificate the Quest needs^)...
  curl.exe -sL -o tools\mkcert.exe https://github.com/FiloSottile/mkcert/releases/download/v1.4.4/mkcert-v1.4.4-windows-amd64.exe
)

"%PY%" server\serve.py
pause
