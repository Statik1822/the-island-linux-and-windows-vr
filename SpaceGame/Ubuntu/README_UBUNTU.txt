SPACEGAME - UBUNTU COMPUTER  (Quest 2 plays here, the Quest 3S plays on the Windows laptop)
=====================================================================================

1. Copy this whole "Ubuntu" folder onto the Ubuntu computer (a USB stick is fine).
2. Open a terminal in the folder and run:      bash start.sh
   First time only it fetches the certificate tool. It then shows this computer's address,
   e.g.  https://192.168.4.57:8443
3. Quest 2: open the Browser and go to that address ("not private" -> Advanced -> Proceed),
   then press "Enter VR".  Cable instead of Wi-Fi: run  bash start_usb.sh  and use https://localhost:8443

PAIRED WITH WINDOWS
- config.json already points at the Windows laptop (peers: wss://192.168.4.111:8443).
  Start the Windows laptop first (start.bat), then this. You'll see "Linked to ..." here and HAL says
  "Linked with the 192.168.4.111 laptop" on both headsets.
- Same world: doors, hacks, guns, HAL messages and players are shared both ways.
- Spawn points: Windows players appear at spawn A by the rover, Ubuntu players at spawn B, 22 m away
  across the clearing, facing them.
- If the laptop's address ever changes, edit "peers" in config.json.

KEYBOARD AND CAMERA
- Typing for the Quest 2's hack gun / HAL: open  https://localhost:8443/keys  on THIS computer.
  (The Windows keyboard types for the Quest 3S.)
- Both computers share the phone camera (IP Webcam at 192.168.4.25:8080) for now.

OPTIONAL
- USB webcam on this computer:   sudo apt-get install -y python3-opencv
- Local AI: install llama.cpp's llama-server and put a .gguf model in models/
