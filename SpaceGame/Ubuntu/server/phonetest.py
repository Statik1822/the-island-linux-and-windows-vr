"""Grab one picture from the keyboard cam (phone or USB) and save what the game sees."""
import json, os, time, importlib.util, urllib.request
here = os.path.dirname(os.path.abspath(__file__)); root = os.path.dirname(here)
spec = importlib.util.spec_from_file_location("hub", os.path.join(here, "hub.py"))
hub = importlib.util.module_from_spec(spec); spec.loader.exec_module(hub)
cfg = json.load(open(os.path.join(root, "config.json"))).get("webcam", {})
url = (cfg.get("url") or "").rstrip("/")
print("Camera:", url or ("USB #%s" % cfg.get("index", 0)))
if url:   # straight fetch first, to see if the phone answers at all
    t = time.time()
    try:
        data = urllib.request.urlopen(url + "/shot.jpg", timeout=20).read()
        print("Phone answered: %d bytes in %.1fs" % (len(data), time.time() - t))
        open(os.path.join(root, "phone_raw.jpg"), "wb").write(data)
    except Exception as e:
        print("Phone did not answer after %.1fs: %r" % (time.time() - t, e))
w = hub.Webcam(cfg); w.users = 1; w.start()
t = time.time()
while time.time() - t < 25 and not (w.frame and (w.quad is not None or time.time() - t > 6)):
    time.sleep(.2)
print("Status:", w.status, "| tape found:", w.quad is not None)
if w.frame:
    open(os.path.join(root, "phone_gun.jpg"), "wb").write(w.frame)
    d = w.debug_jpg()
    if d: open(os.path.join(root, "phone_full.jpg"), "wb").write(d)
    print("Saved phone_full.jpg and phone_gun.jpg")
