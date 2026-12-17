#!/usr/bin/env bash
# Lets the Quest 2 reach this Ubuntu computer down a USB cable instead of Wi-Fi.
# One-time setup on the Quest: Developer Mode on (Meta Horizon phone app > Devices > Developer Mode),
# plug the cable in, and accept "Allow USB debugging" inside the headset.
cd "$(dirname "$0")"
if ! command -v adb >/dev/null; then
  echo "Installing adb (one time)..."; sudo apt-get update && sudo apt-get install -y adb
fi
adb devices
if adb reverse tcp:8443 tcp:8443; then
  echo; echo "Done. On the Quest 2, open the Browser and go to:  https://localhost:8443"
  echo "(Run start.sh too if it isn't already running.)"
else
  echo; echo "Couldn't reach the Quest. Check: cable in, Developer Mode on, 'Allow USB debugging' accepted in the headset."
fi
