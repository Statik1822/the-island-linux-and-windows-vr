SPACEGAME
=========

START:  double-click start.bat   (keep the black window open while you play)

  On the Quest (same Wi-Fi), open the Browser and type the address the window shows,
  e.g. https://192.168.4.111:8443   First time: "not private" -> Advanced -> Proceed. Then Enter VR.

  USB cable instead of Wi-Fi: run start_usb.bat as well, then use https://localhost:8443 on the Quest.
  (Needs Developer Mode on the Quest - start_usb.bat explains.)

  The laptop keyboard page: open https://localhost:8443/keys on the laptop. Whatever you type there
  appears on your hack gun's screen in VR. Enter fires the hack.

VR CONTROLS
  Left stick: walk          Right stick: turn (climb/descend when flying)
  B: the menu - point with your right hand, pull the trigger to choose
  X: rover in/out, or sit/stand at the ship's controls
  Y: auto-drive into ship / go to the bridge / take off / land
  Click right stick: recentre your seat
  Hack gun (from the menu): left hand. Point at a door, fuel cell, the reactor, the rover or the poo bag,
     type on the laptop keyboard page, press Enter (or pull the left trigger).

PC CONTROLS
  WASD + mouse.  H: hack gun (aim with the circle, type, Enter).  E: press the vent button in training.

MUTINY TRAINING
  Menu -> Mutiny training. Collect Pippin's 8 floating space poos, hack the bag into a material,
  then vent Captain Kayla and Pippin out of the airlock. Your new ship forms from the explosion.

YOUR SHIP (built from your Blender frame)
  Drop a .glb or .obj skeleton into ships\drop_here and restart start.bat. The hub imports it, checks its
  size class and limits, and grows walls, windows, cargo hatches, a ramp, a deck, engines, pipes, a reactor
  and a cockpit canopy onto the frame. It lands near the rover. Walk up the ramp to board it.
  Name parts like the Wedge does: hull_frame, deck_and_cargo, cockpit_tower, engine_mounts, landing_gear,
  ramp_hinge, plus mount points: mount_engine_L/R/top, mount_ramp_hinge, mount_pilot_seat, mount_cargo_door_L/R.
  Everything on it can be hacked: "repair this window", "make this window into a wall", "smash it",
  "reinforce it with titanium", "cut the pipe", "overload the pipe", "raise and lock the ramp", "lock the hatch".
  config.json "ship": which approved ship is yours; "ship_scale": how big (3 = the Wedge is 23.6 m).

SETTINGS (config.json - open with Notepad)
  "api_key": an Anthropic API key, for a cleverer hack gun than the small local model.
  "peers":   other laptops on the LAN to link with, e.g. ["wss://192.168.1.21:8443/ws"].
             Every laptop lists the others; their players then share one world.
  "webcam":  "index": 0 is the first webcam; set "enabled": false to turn it off.

FILES
  world_state.json - the saved world (hacked doors, cells...). Delete it to reset the world.
