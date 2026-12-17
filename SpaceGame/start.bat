@echo off
title SpaceGame
cd /d "%~dp0"
set PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe
if not exist "%PY%" set PY=py
for %%d in (certs tools models web) do if not exist %%d mkdir %%d

rem ---- one-time downloads (after this, nothing comes from the internet while you play) ----
if not exist web\three.min.js (
  echo Getting three.js ^(the 3D engine^)...
  curl.exe -sL -o web\three.min.js https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js
)
if not exist tools\mkcert.exe (
  echo Getting mkcert ^(the security certificate the Quest needs^)...
  curl.exe -sL -o tools\mkcert.exe https://github.com/FiloSottile/mkcert/releases/download/v1.4.4/mkcert-v1.4.4-windows-amd64.exe
)

rem ---- the hack gun's AI: llama.cpp + a small GGUF model, if you have them ----
set LLAMA=
for /r tools\llama %%f in (llama-server.exe) do if exist "%%f" set LLAMA=%%f
if not defined LLAMA (
  for %%z in ("%USERPROFILE%\Downloads\llama-*-bin-win-cpu-x64.zip" "%USERPROFILE%\Desktop\llama-*-bin-win-cpu-x64.zip") do if exist "%%~z" (
    echo Unpacking llama.cpp...
    if not exist tools\llama mkdir tools\llama
    tar -xf "%%~z" -C tools\llama
  )
  for /r tools\llama %%f in (llama-server.exe) do if exist "%%f" set LLAMA=%%f
)
set MODEL=
for %%m in (models\*.gguf) do set MODEL=%%m
if not defined MODEL if exist "%USERPROFILE%\Downloads\llama-3.2-1b-instruct-q4_k_m.gguf" (
  echo Copying the AI model into the game folder ^(about 800 MB, one time only^)...
  copy /y "%USERPROFILE%\Downloads\llama-3.2-1b-instruct-q4_k_m.gguf" models\ >nul
  set MODEL=models\llama-3.2-1b-instruct-q4_k_m.gguf
)
if defined LLAMA if defined MODEL (
  echo Starting the AI ^(%MODEL%^) in a small window...
  start "SpaceGame AI - leave open" /min "%LLAMA%" -m "%MODEL%" --host 127.0.0.1 --port 8081 -c 2048 -t 4
) else (
  echo No local AI found - the hack gun will use an API key from config.json if you set one, otherwise simple keywords.
)

"%PY%" server\hub.py
pause
