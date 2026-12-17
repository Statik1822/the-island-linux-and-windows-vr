#!/usr/bin/env bash
# SpaceGame on Ubuntu (or any Linux / Mac). Run:  bash start.sh
cd "$(dirname "$0")"
mkdir -p certs tools models web

# ---- one-time setup (after this nothing comes from the internet while you play) ----
if ! command -v python3 >/dev/null; then
  echo "Installing Python..."; sudo apt-get update && sudo apt-get install -y python3
fi
if [ ! -f web/three.min.js ]; then
  echo "Getting three.js (the 3D engine)..."
  curl -sL -o web/three.min.js https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js
fi
if ! command -v mkcert >/dev/null && [ ! -x tools/mkcert ]; then
  echo "Getting mkcert (the security certificate headsets need)..."
  case "$(uname -m)" in aarch64|arm64) A=arm64 ;; *) A=amd64 ;; esac
  curl -sL -o tools/mkcert "https://github.com/FiloSottile/mkcert/releases/download/v1.4.4/mkcert-v1.4.4-linux-$A" && chmod +x tools/mkcert
fi
# USB sticks are mounted "no programs allowed": keep a runnable copy of mkcert in your home folder
MK=$(command -v mkcert || echo tools/mkcert)
if [ -f "$MK" ]; then mkdir -p "$HOME/.local/share/spacegame"; cp -f "$MK" "$HOME/.local/share/spacegame/mkcert" 2>/dev/null; chmod +x "$HOME/.local/share/spacegame/mkcert"
  export SPACEGAME_MKCERT="$HOME/.local/share/spacegame/mkcert"; fi
if ! python3 -c "import cv2" 2>/dev/null; then
  echo "Optional: for a keyboard webcam run  sudo apt-get install -y python3-opencv   (a phone camera app works without it)"
fi

# ---- the hack gun's AI: llama.cpp's llama-server + a .gguf in models/, if you have them ----
MODEL=$(ls models/*.gguf 2>/dev/null | head -1)
if command -v llama-server >/dev/null && [ -n "$MODEL" ]; then
  echo "Starting the AI ($MODEL)..."
  llama-server -m "$MODEL" --host 127.0.0.1 --port 8081 -c 2048 -t 4 >/dev/null 2>&1 &
  AI_PID=$!
  trap 'kill $AI_PID 2>/dev/null' EXIT
else
  echo "No local AI - the hack gun uses an API key from config.json if set, otherwise keywords."
fi

python3 server/hub.py
