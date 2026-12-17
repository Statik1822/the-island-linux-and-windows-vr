"""SpaceGame hub - the laptop side.

  * sends the game to every headset on the Wi-Fi (or USB cable) over HTTPS
  * multiplayer: everyone's position, hands and actions, shared over WebSockets
  * links to other laptops on the LAN (config.json "peers") so their players share one world
  * remembers the world: hacked objects and anything moved are saved to world_state.json
  * the hack gun: typed command -> AI (local GGUF, API key, or keywords) -> checked property changes
  * streams the webcam above your keyboard to the gun's screen (/cam.mjpg)
  * a keyboard page (/keys) so you can type on the laptop while wearing the headset

Pure Python standard library (OpenCV only for the webcam, if installed). Run by start.bat.
"""
import asyncio
import hashlib
import itertools
import json
import mimetypes
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for _s in (sys.stdout, sys.stderr):                       # Windows consoles choke on emoji in player names
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass
import ai          # noqa: E402
import hack        # noqa: E402
import updater     # noqa: E402
mimetypes.add_type("application/javascript", ".js")   # Windows can map .js to text/plain, which stops the demo cache working
mimetypes.add_type("application/json", ".json")
import importer    # noqa: E402
import wsproto     # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
CERTS = os.path.join(ROOT, "certs")
CONFIG = os.path.join(ROOT, "config.json")
STATE = os.path.join(ROOT, "world_state.json")
MKCERT = os.path.join(ROOT, "tools", "mkcert.exe" if os.name == "nt" else "mkcert")
if os.environ.get("SPACEGAME_MKCERT"):             # start.sh keeps a runnable copy in your home folder (USB sticks can't run programs)
    MKCERT = os.environ["SPACEGAME_MKCERT"]
if not os.path.exists(MKCERT):                     # Ubuntu / Mac: an installed mkcert works too
    import shutil
    MKCERT = shutil.which("mkcert") or MKCERT
SHIPS_IN = os.path.join(ROOT, "ships", "drop_here")
SHIPS_OK = os.path.join(ROOT, "ships", "approved")

DEFAULT_CONFIG = {
    "port": 8443,
    "hub_name": socket.gethostname(),
    "peers": [],
    "ai": {"mode": "auto", "local_url": "http://127.0.0.1:8081", "api": "anthropic", "api_key": "", "model": "", "base_url": ""},
    "webcam": {"enabled": True, "url": "", "index": 0, "rotate": 0, "crop": "green", "width": 320, "height": 240, "fps": 8},
    "ship": "",
    "ship_scale": 3.0,
}

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("model/gltf-binary", ".glb")
mimetypes.add_type("application/json", ".json")
SHIPS = []
SCHEME = "https"


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if os.path.exists(CONFIG):
        try:
            user = json.load(open(CONFIG, encoding="utf-8"))
            for k, v in user.items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
        except ValueError as e:
            print(f"  config.json has a mistake in it ({e}) - using defaults")
    else:
        json.dump(cfg, open(CONFIG, "w", encoding="utf-8"), indent=2)
    return cfg


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def make_cert(ip):
    cert, key, ipf = os.path.join(CERTS, "cert.pem"), os.path.join(CERTS, "key.pem"), os.path.join(CERTS, "ip.txt")
    os.makedirs(CERTS, exist_ok=True)
    old = open(ipf).read().strip() if os.path.exists(ipf) else ""
    if old == ip and os.path.exists(cert) and os.path.exists(key):
        return cert, key
    if os.path.exists(MKCERT):
        print(f"  Making a certificate for {ip}...")
        try:
            r = subprocess.run([MKCERT, "-cert-file", cert, "-key-file", key, "localhost", "127.0.0.1", ip],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
            if r.returncode == 0:
                open(ipf, "w").write(ip)
        except OSError as e:
            print(f"  Couldn't run mkcert ({e.strerror}). If the game is on a USB stick, copy the folder to your home folder.")
    return (cert, key) if os.path.exists(cert) else (None, None)


# ---------------------------------------------------------------- the shared world
class World:
    def __init__(self, cfg):
        self.cfg = cfg
        self.name = cfg.get("hub_name") or socket.gethostname()
        self.players = {}            # pid -> {"ws", "name", "pose", "energy", "t"}
        self.keys = {}               # keyboard-page sockets
        self.peers = {}              # url -> ws
        self.remote = {}             # remote pid -> {"name", "pose", "hub"}
        self.owners = {}             # names of who plays on this laptop (newest last): the films here are theirs
        self.tv_peers = {}           # hub name -> {"http", "list", "players", "seen"}: films the other laptops host
        self.objects = {}            # object id -> {"type", "props", "v"}  (v: version, highest wins across laptops)
        self.dirty = False
        self.ids = itertools.count(1)
        if os.path.exists(STATE):
            try:
                self.objects = json.load(open(STATE, encoding="utf-8")).get("objects", {})
                print(f"  Loaded the saved world: {len(self.objects)} changed objects.")
            except ValueError:
                pass

    def save(self):
        if self.dirty:
            tmp = STATE + ".tmp"
            json.dump({"objects": self.objects, "saved": time.time()}, open(tmp, "w", encoding="utf-8"))
            os.replace(tmp, STATE)
            self.dirty = False

    def obj(self, oid, otype):
        o = self.objects.get(oid)
        if not o:
            o = self.objects[oid] = {"type": otype, "props": hack.defaults(otype), "v": 0}
        return o

    async def to_players(self, msg, skip=None):
        data = json.dumps(msg, separators=(",", ":"))
        await asyncio.gather(*(p["ws"].send(data) for pid, p in list(self.players.items()) if pid != skip), return_exceptions=True)

    async def to_peers(self, msg, skip=None):
        msg = {**msg, "hub": msg.get("hub", self.name)}
        data = json.dumps(msg, separators=(",", ":"))
        await asyncio.gather(*(ws.send(data) for url, ws in list(self.peers.items()) if ws is not skip and not ws.closed), return_exceptions=True)

    def welcome(self, pid):
        others = [{"pid": q, "name": p["name"], "pose": p.get("pose")} for q, p in self.players.items() if q != pid]
        others += [{"pid": q, "name": r["name"], "pose": r.get("pose")} for q, r in self.remote.items()]
        return {"t": "welcome", "pid": pid, "hub": self.name, "players": others,
                "objects": self.objects, "ai": ai.which(self.cfg["ai"]),
                "webcam": WEBCAM.ok, "energy": hack.MAX_ENERGY, "spawn": self.cfg.get("spawn", "A"),
                "avatar": self.cfg.get("avatar") or ("m" if os.name == "nt" else "f")}

    # ---- messages from local headsets
    async def player_msg(self, pid, m):
        p = self.players.get(pid)
        if not p:
            return
        t = m.get("t")
        if t == "pose":
            p["pose"] = m.get("p")
            out = {"t": "pose", "pid": pid, "p": p["pose"]}
            await self.to_players(out, skip=pid)
            await self.to_peers({**out, "pid": f"{self.name}:{pid}", "name": p["name"]})
        elif t == "name":
            p["name"] = str(m.get("name", "Player"))[:20]
            self.owners[p["name"]] = time.time()
            await self.to_players({"t": "name", "pid": pid, "name": p["name"]}, skip=pid)
        elif t == "obj":                                 # a door opened, a poo collected, a cell exploded...
            await self.set_obj(m.get("id"), m.get("type"), m.get("props", {}), by=pid)
        elif t == "hack":
            asyncio.create_task(self.do_hack(pid, m))
        elif t == "chat":                                # HAL messages: to everyone, to nearby ships, or to one friend by name
            out = {"t": "chat", "pid": pid, "from": p["name"], "to": str(m.get("to") or "all")[:20],
                   "text": str(m.get("text", ""))[:240], "at": m.get("at")}
            await self.to_players(out, skip=pid)
            await self.to_peers({**out, "pid": f"{self.name}:{pid}"})
        elif t == "fx":                                  # one-off effects everyone should see (explosions)
            out = {"t": "fx", "pid": pid, "fx": m.get("fx")}
            await self.to_players(out, skip=pid)
            await self.to_peers(out)

    async def set_obj(self, oid, otype, props, by=None, version=None, from_peer=None):
        if not oid or not otype:
            return
        o = self.obj(oid, otype)
        if version is not None and version <= o["v"]:
            return                                       # we already have something newer
        o["props"].update(props)
        o["v"] = version if version is not None else o["v"] + 1
        self.dirty = True
        msg = {"t": "obj", "id": oid, "type": otype, "props": o["props"], "v": o["v"], "by": by}
        await self.to_players(msg)
        if by in self.players:                           # other laptops know our players as "<hub>:<pid>"
            msg = {**msg, "by": f"{self.name}:{by}"}
        await self.to_peers(msg, skip=from_peer)

    async def do_hack(self, pid, m):
        p = self.players.get(pid)
        oid, otype, text = m.get("id"), m.get("type"), str(m.get("text", ""))[:200]
        if not p or otype not in hack.SCHEMA:
            return
        o = self.obj(oid, otype)
        reply = {"t": "hackResult", "id": oid, "ok": False}
        if o["props"].get("hackproof"):
            reply["say"] = "ACCESS DENIED - firewalled."
            return await p["ws"].send(reply)
        await p["ws"].send({"t": "hacking", "id": oid, "ai": ai.which(self.cfg["ai"])})
        changes, say, used = None, "", "keywords"
        if ai.which(self.cfg["ai"]) != "off":
            try:
                system, user = hack.prompt_for(otype, o["props"], text)
                raw = await asyncio.to_thread(ai.ask, self.cfg["ai"], system, user)
                changes, say = hack.parse_ai(raw)
                used = ai.which(self.cfg["ai"])
            except Exception as e:                       # AI busy or not running: fall back to keywords
                print(f"  AI didn't answer ({e.__class__.__name__}) - using keywords")
        if not changes:
            changes, say = hack.keyword(otype, text), ""
        changes, cost = hack.clean(otype, changes)
        regen = (time.time() - p["t"]) * hack.REGEN_PER_S
        p["energy"], p["t"] = min(hack.MAX_ENERGY, p["energy"] + regen), time.time()
        if not changes:
            reply["say"] = say or "Hack failed - try other words."
        elif cost > p["energy"]:
            reply["say"] = f"Not enough hack energy ({int(p['energy'])}/{cost})."
        else:
            p["energy"] -= cost
            await self.set_obj(oid, otype, changes, by=pid)
            reply.update(ok=True, changes=changes, say=say or hack.describe_result(otype, changes), cost=cost)
        reply["energy"], reply["via"] = round(p["energy"]), used
        await p["ws"].send(reply)

    # ---- keyboard page: typing goes to a chosen player's gun
    async def keys_msg(self, m):
        to = m.get("to")
        target = self.players.get(to) or (next(iter(self.players.values())) if self.players else None)
        if target:
            await target["ws"].send({"t": "typing", "text": str(m.get("text", ""))[:200], "enter": bool(m.get("enter"))})

    async def keys_roster(self):
        roster = {"t": "roster", "players": [{"pid": q, "name": p["name"]} for q, p in self.players.items()]}
        await asyncio.gather(*(w.send(roster) for w in list(self.keys.values())), return_exceptions=True)

    # ---- other laptops
    async def peer_msg(self, m, ws):
        t = m.get("t")
        if t == "pose":
            r = self.remote.setdefault(m["pid"], {"name": "Player", "hub": m.get("hub")})
            r["pose"] = m.get("p")
            if m.get("name"):
                r["name"] = m["name"]
            await self.to_players(m)
        elif t == "name":
            self.remote.setdefault(m["pid"], {"hub": m.get("hub")})["name"] = m.get("name")
            await self.to_players(m)
        elif t == "leave":
            self.remote.pop(m.get("pid"), None)
            await self.to_players(m)
        elif t == "obj":
            await self.set_obj(m.get("id"), m.get("type"), m.get("props", {}), by=m.get("by"), version=m.get("v", 0), from_peer=ws)
        elif t in ("fx", "chat"):
            await self.to_players(m)
        elif t == "tv":                                  # another laptop's film shelf
            hub = str(m.get("hub") or "")[:40]
            if hub and hub != self.name and isinstance(m.get("list"), list):
                self.tv_peers[hub] = {"http": m.get("http"), "list": m["list"][:200], "players": m.get("players", []), "seen": time.time()}
        elif t == "sync":                                # a laptop just joined: share what's changed in the world
            for oid, o in m.get("objects", {}).items():
                await self.set_obj(oid, o["type"], o["props"], version=o.get("v", 0), from_peer=ws)

    def owner_names(self):
        now = [p["name"] for p in self.players.values() if not p["name"].startswith("Player ")]
        return now or [n for n, _ in sorted(self.owners.items(), key=lambda kv: -kv[1]) if not n.startswith("Player ")][:2]

    def tv_msg(self):
        return {"t": "tv", "hub": self.name, "http": f"{SCHEME}://{lan_ip()}:{self.cfg.get('port', 8443)}", "list": tv_list(),
                "players": self.owner_names()}

    async def tv_share(self):                            # tell the other laptops what films this one hosts, now and then
        while True:
            await asyncio.sleep(45)
            try:
                await self.to_peers(self.tv_msg())
            except Exception:
                pass

    async def link_peers(self):
        while True:
            for url in self.cfg.get("peers", []):
                ws = self.peers.get(url)
                if ws and not ws.closed:
                    continue
                try:
                    ws = await wsproto.connect(url)
                    await ws.send({"t": "hello", "kind": "peer", "hub": self.name})
                    await ws.send({"t": "sync", "objects": self.objects, "hub": self.name})
                    await ws.send(self.tv_msg())
                    self.peers[url] = ws
                    print(f"  Linked to {url}")
                    await self.to_players({"t": "chat", "from": "HAL", "to": "all", "text": f"Linked with the {url.split('//')[-1].split(':')[0]} laptop."})
                    asyncio.create_task(self.read_peer(ws))
                except Exception:
                    pass
            await asyncio.sleep(5)

    async def read_peer(self, ws):
        while True:
            msg = await ws.recv()
            if msg is None:
                break
            try:
                await self.peer_msg(json.loads(msg), ws)
            except (ValueError, KeyError):
                pass


# ---------------------------------------------------------------- webcam (optional)
class Webcam:
    """Keyboard cam. Either a USB camera (OpenCV, "index") or a phone running an
    IP-webcam app ("url", e.g. http://192.168.4.50:8080) - the phone needs nothing
    but the stdlib: we just fetch its /shot.jpg a few times a second."""
    def __init__(self, cfg):
        self.cfg, self.frame, self.ok, self.users = cfg, None, False, 0
        self.url = (cfg.get("url") or "").strip().rstrip("/")
        self.cv2 = None
        try:
            import cv2
            self.cv2 = cv2
        except ImportError:
            pass
        self.ok = bool(cfg.get("enabled", True)) and bool(self.url or self.cv2)
        self.thread = None
        self.status = "idle"
        self.quad = None
        self.raw = None

    def start(self):
        if self.ok and not self.thread:
            self.thread = threading.Thread(target=self.run_url if self.url else self.run, daemon=True)
            self.thread.start()

    # ---- green-tape crop: find the tape on the keyboard, straighten and crop to it
    def find_tape(self, img):
        cv2 = self.cv2
        import numpy as np
        h, w = img.shape[:2]
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        lo, hi = self.cfg.get("tape_hsv", [[35, 60, 50], [90, 255, 255]])
        mask = cv2.inRange(hsv, np.array(lo, np.uint8), np.array(hi, np.uint8))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        cs = [c for c in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[-2]
              if cv2.contourArea(c) > h * w * .0004]
        if not cs:
            return None
        big = max(cv2.contourArea(c) for c in cs)
        cs = [c for c in cs if cv2.contourArea(c) > big * .15]   # drop small stray green bits
        hull = cv2.convexHull(np.vstack(cs))
        if cv2.contourArea(hull) < h * w * .05:           # a stray bit of green, not the keyboard
            return None
        quad = cv2.approxPolyDP(hull, .02 * cv2.arcLength(hull, True), True).reshape(-1, 2)
        if len(quad) != 4:
            quad = cv2.boxPoints(cv2.minAreaRect(hull))
        q = np.array(quad, np.float32)                     # order: top-left, top-right, bottom-right, bottom-left
        ssum, diff = q.sum(1), np.diff(q, axis=1).ravel()
        q = np.array([q[ssum.argmin()], q[diff.argmin()], q[ssum.argmax()], q[diff.argmax()]], np.float32)
        if self.cfg.get("tape_inside", True):              # pull in a little so the tape itself is trimmed off
            c = q.mean(0)
            q = c + (q - c) * .93
        return q

    def process(self, img):
        cv2 = self.cv2
        import numpy as np
        if self.cfg.get("rotate"):
            img = cv2.rotate(img, {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180,
                                   270: cv2.ROTATE_90_COUNTERCLOCKWISE}.get(int(self.cfg["rotate"]), cv2.ROTATE_180))
        self.raw = img
        W, H = self.cfg.get("width", 320), self.cfg.get("height", 240)
        if self.cfg.get("crop", "green") == "green":
            now = time.time()
            if now - getattr(self, "tape_t", 0) > (1 if self.quad is None else 5):
                self.tape_t = now
                q = self.find_tape(img)
                if q is not None:
                    self.quad = q if self.quad is None else self.quad * .5 + q * .5
                    if not getattr(self, "tape_said", False):
                        print("  Keyboard cam: found the green tape - cropping to the keyboard")
                        self.tape_said = True
            if self.quad is not None:
                W, H = self.cfg.get("crop_width", 320), self.cfg.get("crop_height", 150)
                M = cv2.getPerspectiveTransform(self.quad, np.float32([[0, 0], [W, 0], [W, H], [0, H]]))
                return cv2.imencode(".jpg", cv2.warpPerspective(img, M, (W, H)), [cv2.IMWRITE_JPEG_QUALITY, 65])[1].tobytes()
        img = cv2.resize(img, (W, H))
        return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 60])[1].tobytes()

    def debug_jpg(self):
        """Full camera view with the detected keyboard outline - /cam_debug.jpg"""
        cv2 = self.cv2
        if not cv2 or getattr(self, "raw", None) is None:
            return None
        import numpy as np
        img = self.raw.copy()
        if self.quad is not None:
            cv2.polylines(img, [self.quad.astype(np.int32)], True, (0, 0, 255), 3)
        return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])[1].tobytes()

    def shrink(self, jpg):
        cv2 = self.cv2
        if not cv2:
            return jpg
        try:
            import numpy as np
            img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
            return jpg if img is None else self.process(img)
        except Exception as e:
            print("  Keyboard cam: image error", e)
            return jpg

    def run_url(self):
        import urllib.request
        shot = self.url if self.url.endswith(".jpg") else self.url + "/shot.jpg"
        warned = False
        while True:
            if self.users <= 0:
                time.sleep(.3)
                continue
            try:
                with urllib.request.urlopen(shot, timeout=10) as r:
                    data = r.read()
                if data[:2] == b"\xff\xd8":
                    self.frame = self.shrink(data)
                    self.status = "ok"
                    warned = False
            except Exception as e:
                self.status = f"phone camera not reachable ({e.__class__.__name__})"
                if not warned:
                    print(f"  Keyboard cam: can't reach {shot} - is the phone app running and on the same Wi-Fi?")
                    warned = True
                time.sleep(2)
            time.sleep(1 / max(1, self.cfg.get("fps", 8)))

    def run(self):
        cv2 = self.cv2
        cap = None
        while True:
            if self.users <= 0:                           # nobody watching: let the camera rest
                if cap is not None:
                    cap.release()
                    cap = None
                time.sleep(.3)
                continue
            if cap is None:
                cap = cv2.VideoCapture(int(self.cfg.get("index", 0)), cv2.CAP_DSHOW if os.name == "nt" else 0)
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.cfg.get("width", 320))
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.cfg.get("height", 240))
            ok, img = cap.read()
            if ok:
                try:
                    self.frame = self.process(img)
                except Exception as e:
                    print('  Keyboard cam: image error', e)
            else:
                time.sleep(.5)
            time.sleep(1 / max(1, self.cfg.get("fps", 8)))


# ---------------------------------------------------------------- HTTP + WebSocket front door
async def handle(reader, writer):
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 15)
    except Exception:
        writer.close()
        return
    lines = head.decode("latin-1").split("\r\n")
    try:
        method, target, _ = lines[0].split(" ", 2)
    except ValueError:
        writer.close()
        return
    hdr = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            hdr[k.strip().lower()] = v.strip()
    path = urllib.parse.unquote(urllib.parse.urlparse(target).path)

    if path == "/ws" and hdr.get("upgrade", "").lower() == "websocket":
        key = hdr.get("sec-websocket-key", "")
        writer.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Accept: {wsproto.accept_key(key)}\r\n\r\n").encode())
        await writer.drain()
        await websocket(wsproto.WS(reader, writer))
        return
    if path == "/cam.mjpg":
        return await mjpeg(writer)
    if path == "/cam_rotate":                            # turn the keyboard cam by 90 or 180 degrees, saved to config.json
        q = urllib.parse.parse_qs(urllib.parse.urlparse(target).query)
        by = int((q.get("by") or ["90"])[0]) % 360
        WEBCAM.cfg["rotate"] = (int(WEBCAM.cfg.get("rotate") or 0) + by) % 360
        WEBCAM.quad, WEBCAM.tape_said = None, False      # find the tape again in the turned picture
        try:
            user = json.load(open(CONFIG, encoding="utf-8")) if os.path.exists(CONFIG) else {}
            user.setdefault("webcam", {})["rotate"] = WEBCAM.cfg["rotate"]
            json.dump(user, open(CONFIG, "w", encoding="utf-8"), indent=2)
        except Exception as e:
            print("  Couldn't save the camera turn:", e)
        print(f"  Keyboard cam turned to {WEBCAM.cfg['rotate']} degrees")
        return await reply(writer, 200, json.dumps({"rotate": WEBCAM.cfg["rotate"]}).encode(), "application/json")
    if path in ("/cam_debug.jpg", "/cam.jpg"):           # one still: full view with the keyboard outline, or the cropped gun view
        if not WEBCAM.ok:
            return await reply(writer, 404, b"No webcam", "text/plain")
        WEBCAM.users += 1
        WEBCAM.start()
        try:
            for _ in range(40):
                if WEBCAM.frame and (path == "/cam.jpg" or WEBCAM.raw is not None):
                    break
                await asyncio.sleep(.1)
            await asyncio.sleep(.6)
            img = WEBCAM.frame if path == "/cam.jpg" else WEBCAM.debug_jpg()
        finally:
            WEBCAM.users -= 1
        if not img:
            return await reply(writer, 503, ("No picture yet: " + WEBCAM.status).encode(), "text/plain")
        return await reply(writer, 200, img, "image/jpeg")
    if path == "/status":
        body = json.dumps({"hub": WORLD.name, "players": len(WORLD.players), "remote": len(WORLD.remote),
                           "peers": [u for u, w in WORLD.peers.items() if not w.closed], "ai": ai.which(WORLD.cfg["ai"]),
                           "webcam": WEBCAM.ok, "objects": len(WORLD.objects)}).encode()
        return await reply(writer, 200, body, "application/json")
    if path == "/update/manifest":                       # other laptops ask: which game files do you have?
        body = json.dumps(await asyncio.to_thread(updater.manifest, ROOT)).encode()
        return await reply(writer, 200, body, "application/json")
    if path == "/update/file":
        rel = urllib.parse.parse_qs(urllib.parse.urlparse(target).query).get("p", [""])[0]
        full = updater.file_for(ROOT, rel)
        if not full:
            return await reply(writer, 404, b"Not shared", "text/plain")
        with open(full, "rb") as f:
            body = f.read()
        return await reply(writer, 200, body, "application/octet-stream")
    if path == "/update/status":                         # the loader shows this while this laptop is updating
        body = json.dumps({**updater.STATUS, "version": VERSION["v"], "hub": WORLD.name,
                           "main": not WORLD.cfg.get("peers")}).encode()
        return await reply(writer, 200, body, "application/json")
    if path == "/try_hack":                              # the loader's hack trainer: keywords only, nothing changes in the world
        q = urllib.parse.parse_qs(urllib.parse.urlparse(target).query)
        otype, text = (q.get("type") or [""])[0], (q.get("text") or [""])[0][:200]
        if otype not in hack.SCHEMA:
            return await reply(writer, 404, b"{}", "application/json")
        ch, cost = hack.clean(otype, hack.keyword(otype, text))
        body = json.dumps({"changes": ch, "cost": cost, "say": hack.describe_result(otype, ch) if ch else ""}).encode()
        return await reply(writer, 200, body, "application/json")
    if path in ("/", "") and os.path.isfile(os.path.join(WEB, "loader.html")):
        path = "/loader.html"                            # the hangar screen: news and hacks while the game loads
    if path in ("/", "", "/play"):
        path = "/index.html"
    if path == "/index.html":                           # the game page, with your approved ships slotted in
        try:
            page = open(os.path.join(WEB, "index.html"), encoding="utf-8").read()
            a = page.index('<script type="application/json" id="ships">') + len('<script type="application/json" id="ships">')
            b = page.index("</script>", a)
            body = (page[:a] + json.dumps(SHIPS, separators=(",", ":")) + page[b:]).encode("utf-8")
            tag = '"' + hashlib.md5(body).hexdigest() + '"'
            if hdr.get("if-none-match") == tag:
                return await reply(writer, 304, b"", "text/html", etag=tag)
            return await reply(writer, 200, body if method != "HEAD" else b"", "text/html; charset=utf-8", length=len(body), etag=tag)
        except (OSError, ValueError):
            pass
    if path == "/tv/list":                                # Wedge TV: the films saved on THIS laptop in web/tv (each laptop has its own)
        return await reply(writer, 200, json.dumps(tv_all()).encode(), "application/json")
    if path.startswith("/tv/peer/"):
        return await tv_peer(writer, method, hdr, path[9:])
    if path.startswith("/tv/"):
        return await tv_file(writer, method, hdr, path[4:])
    if path == "/keys":
        path = "/keys.html"
    full = os.path.normpath(os.path.join(WEB, path.lstrip("/")))
    if not full.startswith(WEB) or not os.path.isfile(full):
        return await reply(writer, 404, b"Not found", "text/plain")
    ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
    st = os.stat(full)
    tag = f'"{int(st.st_mtime)}-{st.st_size}"'
    if hdr.get("if-none-match") == tag:
        return await reply(writer, 304, b"", ctype, etag=tag)
    with open(full, "rb") as f:
        body = f.read()
    await reply(writer, 200, body if method != "HEAD" else b"", ctype, length=len(body), etag=tag)


TV = os.path.join(WEB, "tv")
TV_EXT = (".mp4", ".webm", ".m4v", ".mov", ".mkv", ".ogv")


def tv_list():
    """Every video in web/tv, with a title, a poster (a .jpg/.png with the same name) and the blurb from catalog.json if there is one."""
    os.makedirs(TV, exist_ok=True)
    try:
        cat = {c["file"]: c for c in json.load(open(os.path.join(TV, "catalog.json"), encoding="utf-8"))}
    except (OSError, ValueError, KeyError, TypeError):
        cat = {}
    names = set(os.listdir(TV))
    out = []
    for f in sorted(names, key=str.lower):
        stem, ext = os.path.splitext(f)
        if ext.lower() not in TV_EXT:
            continue
        c = cat.get(f, {})
        poster = next((stem + e for e in (".jpg", ".jpeg", ".png", ".webp") if stem + e in names), None)
        title = c.get("title") or stem.replace("_", " ").replace("-", " ").strip().title()
        out.append({"file": f, "title": title, "blurb": c.get("blurb", ""), "mins": c.get("mins"), "genre": c.get("genre", ""),
                    "poster": poster, "added": int(os.path.getmtime(os.path.join(TV, f)))})
    return out


def tv_all():
    """This laptop's films plus the ones the linked laptops host (streamed through this laptop, so the headset trusts it)."""
    mine = [{**f, "host": WORLD.name, "players": WORLD.owner_names(), "mine": True} for f in tv_list()]
    have = {f["file"] for f in mine}
    out = list(mine)
    for hub, h in list(WORLD.tv_peers.items()):
        if time.time() - h["seen"] > 150:                # that laptop has gone quiet
            continue
        for f in h["list"]:
            if f.get("file") in have:
                continue
            q = urllib.parse.quote(hub, safe="")
            out.append({**f, "file": f"peer/{q}/{f['file']}", "poster": f"peer/{q}/{f['poster']}" if f.get("poster") else None,
                        "host": hub, "players": h.get("players", []), "mine": False})
    return out


async def tv_peer(writer, method, hdr, rest):
    """Fetch a film or thumbnail from the laptop that hosts it and pass it straight through, byte ranges and all."""
    hub, _, name = rest.partition("/")
    h = WORLD.tv_peers.get(hub)
    if not h or not h.get("http") or not name:
        return await reply(writer, 404, b"That laptop isn't linked right now", "text/plain")
    u = urllib.parse.urlparse(h["http"])
    ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE   # our own LAN laptops, self-made certificates
    try:
        r, w = await asyncio.wait_for(asyncio.open_connection(u.hostname, u.port or 443, ssl=ctx if u.scheme == "https" else None), 6)
    except Exception:
        return await reply(writer, 404, b"Could not reach that laptop", "text/plain")
    req = f"{method} /tv/{urllib.parse.quote(name)} HTTP/1.1\r\nHost: {u.netloc}\r\nConnection: close\r\n"
    if hdr.get("range"):
        req += f"Range: {hdr['range']}\r\n"
    w.write((req + "\r\n").encode())
    try:
        await w.drain()
        while True:
            chunk = await r.read(1 << 16)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except (ConnectionError, OSError, asyncio.IncompleteReadError):
        pass
    finally:
        w.close()
        writer.close()


async def tv_file(writer, method, hdr, name):
    """Stream a film in pieces (headsets ask for byte ranges as they play), never loading the whole file."""
    full = os.path.normpath(os.path.join(TV, name))
    if not full.startswith(TV + os.sep) or not os.path.isfile(full):
        return await reply(writer, 404, b"Not found", "text/plain")
    size = os.path.getsize(full)
    ctype = mimetypes.guess_type(full)[0] or ("video/mp4" if full.lower().endswith((".mp4", ".m4v")) else "application/octet-stream")
    start, end, code = 0, size - 1, 200
    rng = hdr.get("range", "")
    if rng.startswith("bytes="):
        try:
            a, b = rng[6:].split(",")[0].split("-")
            if a:
                start = int(a)
                end = min(int(b), size - 1) if b else size - 1
            else:
                start = max(0, size - int(b))
            code = 206
        except ValueError:
            pass
    if start > end:
        writer.write(f"HTTP/1.1 416 Range Not Satisfiable\r\nContent-Range: bytes */{size}\r\nConnection: close\r\n\r\n".encode())
        await writer.drain(); writer.close(); return
    n = end - start + 1
    head = (f"HTTP/1.1 {code} {'Partial Content' if code == 206 else 'OK'}\r\nContent-Type: {ctype}\r\nContent-Length: {n}\r\n"
            f"Accept-Ranges: bytes\r\n" + (f"Content-Range: bytes {start}-{end}/{size}\r\n" if code == 206 else "") + "Cache-Control: no-cache\r\nConnection: close\r\n\r\n")
    writer.write(head.encode())
    try:
        if method != "HEAD":
            with open(full, "rb") as f:
                f.seek(start)
                while n > 0:
                    chunk = f.read(min(n, 1 << 20))
                    if not chunk:
                        break
                    writer.write(chunk); n -= len(chunk)
                    await writer.drain()
        else:
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        writer.close()


async def reply(writer, code, body, ctype, length=None, etag=None):
    status = {200: "OK", 304: "Not Modified", 404: "Not Found"}.get(code, "OK")
    cache = f"Cache-Control: no-cache\r\nETag: {etag}\r\n" if etag else "Cache-Control: no-store\r\n"
    writer.write((f"HTTP/1.1 {code} {status}\r\nContent-Type: {ctype}\r\nContent-Length: {length if length is not None else len(body)}\r\n"
                  f"{cache}Connection: close\r\n\r\n").encode() + body)
    try:
        await writer.drain()
    finally:
        writer.close()


async def mjpeg(writer):
    if not WEBCAM.ok:
        return await reply(writer, 404, b"No webcam", "text/plain")
    WEBCAM.users += 1
    WEBCAM.start()
    writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: multipart/x-mixed-replace; boundary=frame\r\nCache-Control: no-store\r\n\r\n")
    last = None
    try:
        while True:
            f = WEBCAM.frame
            if f is not None and f is not last:
                last = f
                writer.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(f)).encode() + b"\r\n\r\n" + f + b"\r\n")
                await writer.drain()
            await asyncio.sleep(1 / max(1, WEBCAM.cfg.get("fps", 8)))
    except (ConnectionError, OSError):
        pass
    finally:
        WEBCAM.users -= 1
        writer.close()


async def websocket(ws):
    first = await ws.recv()
    try:
        hello = json.loads(first or "{}")
    except ValueError:
        return await ws.close()
    kind = hello.get("kind", "player")
    if kind == "peer":
        print(f"  Laptop {hello.get('hub')} linked in")
        WORLD.peers[f"in:{id(ws)}"] = ws
        await ws.send({"t": "sync", "objects": WORLD.objects, "hub": WORLD.name})   # share what's already changed here
        await ws.send(WORLD.tv_msg())
        await WORLD.read_peer(ws)
        WORLD.peers.pop(f"in:{id(ws)}", None)
        return
    if kind == "keys":
        kid = next(WORLD.ids)
        WORLD.keys[kid] = ws
        await WORLD.keys_roster()
        while (msg := await ws.recv()) is not None:
            try:
                await WORLD.keys_msg(json.loads(msg))
            except ValueError:
                pass
        WORLD.keys.pop(kid, None)
        return
    pid = f"p{next(WORLD.ids)}"
    name = str(hello.get("name") or f"Player {pid[1:]}")[:20]
    WORLD.players[pid] = {"ws": ws, "name": name, "pose": None, "energy": hack.MAX_ENERGY, "t": time.time()}
    WORLD.owners[name] = time.time()
    print(f"  {name} joined ({len(WORLD.players)} here)")
    await ws.send(WORLD.welcome(pid))
    await WORLD.to_players({"t": "join", "pid": pid, "name": name}, skip=pid)
    await WORLD.to_peers({"t": "name", "pid": f"{WORLD.name}:{pid}", "name": name})
    await WORLD.keys_roster()
    try:
        while (msg := await ws.recv()) is not None:
            try:
                await WORLD.player_msg(pid, json.loads(msg))
            except (ValueError, KeyError, TypeError):
                pass
    finally:
        WORLD.players.pop(pid, None)
        print(f"  {name} left")
        await WORLD.to_players({"t": "leave", "pid": pid})
        await WORLD.to_peers({"t": "leave", "pid": f"{WORLD.name}:{pid}"})
        await WORLD.keys_roster()


def load_ships(cfg):
    """Import any new Blender ships dropped into ships/drop_here, then load every approved ship (yours first)."""
    os.makedirs(SHIPS_IN, exist_ok=True)
    os.makedirs(SHIPS_OK, exist_ok=True)
    for f in sorted(os.listdir(SHIPS_IN)):
        if not f.lower().endswith((".glb", ".obj")):
            continue
        out = os.path.join(SHIPS_OK, os.path.splitext(f)[0] + ".json")
        src = os.path.join(SHIPS_IN, f)
        if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(src):
            continue
        try:
            spec = importer.import_ship(src, float(cfg.get("ship_scale", 3.0)))
            spec["name"] = os.path.splitext(f)[0]
            json.dump(spec, open(out, "w"), separators=(",", ":"))
            print(f"  Imported ship {f}: {spec['class']}, {spec['length_m']} m, limits {'OK' if spec['limits_ok'] else 'EXCEEDED'}")
        except Exception as e:
            print(f"  Couldn't import {f}: {e}")
    ships = []
    for f in sorted(os.listdir(SHIPS_OK)):
        if f.endswith(".json"):
            try:
                ships.append(json.load(open(os.path.join(SHIPS_OK, f), encoding="utf-8")))
            except ValueError:
                pass
    want = cfg.get("ship") or ""
    ships.sort(key=lambda s: (s.get("name") != want, s.get("name", "")))
    return ships


VERSION = {"v": ""}


async def updates():
    """Main laptop: tell headsets when its game files change. Linked laptops: copy any new files from the main one."""
    VERSION["v"] = (await asyncio.to_thread(updater.manifest, ROOT))["version"]
    print(f"  Game version {VERSION['v']}")
    n = 0
    while True:
        await asyncio.sleep(15)
        n += 1
        peers = WORLD.cfg.get("peers", [])
        if peers and WORLD.cfg.get("auto_update", True) and (n == 1 or n % 8 == 0):        # soon after starting, then every 2 minutes
            changed = await asyncio.to_thread(updater.pull, ROOT, peers[0])
            if changed and any(c.startswith("server/") for c in changed):
                print("  Server code updated - restarting in 3 seconds...")
                await WORLD.to_players({"t": "update", "restart": True, "files": changed})
                await asyncio.sleep(3)
                WORLD.save()
                os.execv(sys.executable, [sys.executable] + sys.argv)
        v = (await asyncio.to_thread(updater.manifest, ROOT))["version"]
        if v != VERSION["v"]:
            print(f"  Game updated: version {VERSION['v']} -> {v}")
            VERSION["v"] = v
            await WORLD.to_players({"t": "update", "version": v})


async def saver():
    while True:
        await asyncio.sleep(10)
        WORLD.save()


async def main():
    global WORLD, WEBCAM
    def quiet(loop, ctx):                                  # headsets dropping off Wi-Fi: Windows reports it loudly, it's harmless
        if isinstance(ctx.get("exception"), (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        loop.default_exception_handler(ctx)
    asyncio.get_running_loop().set_exception_handler(quiet)
    cfg = load_config()
    WORLD, WEBCAM = World(cfg), Webcam(cfg.get("webcam", {}))
    global SHIPS
    SHIPS = load_ships(cfg)
    if SHIPS:
        print(f"  Your ship: {SHIPS[0].get('name')} ({len(SHIPS)} approved)")
    ip = lan_ip()
    cert, key = make_cert(ip)
    ctx = None
    if cert:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
    port = int(cfg.get("port", 8443))
    try:
        server = await asyncio.start_server(handle, "0.0.0.0", port, ssl=ctx, limit=2 ** 20)
    except OSError:
        print(f"\n  Port {port} is busy - SpaceGame is probably already running in another window.\n  Close that window first, or change \"port\" in config.json.\n")
        return
    scheme = "https" if ctx else "http"
    global SCHEME
    SCHEME = scheme
    line = "=" * 64
    print(f"\n{line}\n  SpaceGame hub '{WORLD.name}' is running.\n")
    print(f"  Quest on Wi-Fi:   {scheme}://{ip}:{port}")
    print(f"  Quest on USB:     {scheme}://localhost:{port}   (after start_usb.bat)")
    print(f"  Laptop keyboard:  {scheme}://localhost:{port}/keys   (type here while wearing the headset)\n")
    print(f"  AI for the hack gun: {ai.which(cfg['ai'])}    Webcam: {('phone ' + WEBCAM.url) if WEBCAM.url else ('USB #' + str(WEBCAM.cfg.get('index', 0))) if WEBCAM.ok else 'no'}    Linked laptops: {len(cfg.get('peers', []))}")
    print(f"  First time on a headset: 'not private' -> Advanced -> Proceed.\n  Keep this window open while you play.\n{line}\n")
    asyncio.create_task(saver())
    asyncio.create_task(WORLD.link_peers())
    asyncio.create_task(WORLD.tv_share())
    asyncio.create_task(updates())
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    finally:
        try:
            WORLD.save()
        except Exception:
            pass
