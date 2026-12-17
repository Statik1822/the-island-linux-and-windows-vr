"""Keeps every linked computer on the same version as the main (Windows) laptop.

The main laptop serves a list of its game files with a fingerprint for each (/update/manifest).
Every other laptop that lists it in "peers" checks that list now and then, downloads only the files
that differ, and restarts itself if the server code changed. Only game files are shared - never
config.json, certificates, the saved world, AI models or start scripts.
"""
import fnmatch, hashlib, json, os, ssl, time, urllib.parse, urllib.request

SHARE = ["web/*.html", "web/*.js", "web/*.json", "web/*.css", "web/*.png", "web/*.jpg", "web/*.bin", "web/*.mp3",
         "server/*.py", "server/objects.json", "ships/approved/*.json"]
SKIP = ["server/*.bak*", "web/three.min.js.part"]

_cache = {}          # rel path -> (mtime, size, sha)
STATUS = {"state": "idle", "done": 0, "total": 0, "from": "", "changed": [], "at": 0, "error": ""}


def _files(root):
    out = []
    for pat in SHARE:
        folder, glob = os.path.split(pat)
        d = os.path.join(root, folder)
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            rel = f"{folder}/{name}"
            if fnmatch.fnmatch(name, glob) and not any(fnmatch.fnmatch(rel, s) for s in SKIP) and os.path.isfile(os.path.join(d, name)):
                out.append(rel)
    return out


def manifest(root):
    files = {}
    for rel in _files(root):
        full = os.path.join(root, *rel.split("/"))
        st = os.stat(full)
        c = _cache.get(rel)
        if not c or c[0] != st.st_mtime or c[1] != st.st_size:
            h = hashlib.sha256()
            with open(full, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            c = _cache[rel] = (st.st_mtime, st.st_size, h.hexdigest())
        files[rel] = {"sha": c[2], "size": c[1]}
    version = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:10]
    return {"version": version, "files": files}


def file_for(root, rel):
    """Path of a shareable file, or None (stops anyone asking for config.json or ../../anything)."""
    rel = (rel or "").replace("\\", "/")
    if rel not in _files(root):
        return None
    return os.path.join(root, *rel.split("/"))


def base_url(peer):
    """wss://192.168.4.111:8443/ws -> https://192.168.4.111:8443"""
    u = urllib.parse.urlparse(peer)
    return f"{'https' if u.scheme in ('wss', 'https') else 'http'}://{u.netloc}"


def _get(url, timeout=20):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE                      # our own LAN certificates
    with urllib.request.urlopen(url, timeout=timeout, context=ctx if url.startswith("https") else None) as r:
        return r.read()


def pull(root, peer, log=print):
    """Bring this computer's game files in line with `peer`. Returns the list of files that changed."""
    base = base_url(peer)
    STATUS.update(state="checking", done=0, total=0, **{"from": base}, error="")
    try:
        theirs = json.loads(_get(base + "/update/manifest"))
    except Exception as e:
        STATUS.update(state="idle", error=f"can't reach {base} ({e.__class__.__name__})")
        return []
    mine = manifest(root)["files"]
    need = [rel for rel, f in theirs["files"].items() if mine.get(rel, {}).get("sha") != f["sha"]]
    if not need:
        STATUS.update(state="idle", at=time.time())
        return []
    log(f"  Updating {len(need)} file(s) from {base}...")
    STATUS.update(state="downloading", total=len(need))
    changed = []
    for rel in need:
        try:
            data = _get(base + "/update/file?p=" + urllib.parse.quote(rel), timeout=60)
            if hashlib.sha256(data).hexdigest() != theirs["files"][rel]["sha"]:
                raise ValueError("checksum didn't match")
            full = os.path.join(root, *rel.split("/"))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            tmp = full + ".download"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, full)
            changed.append(rel)
            log(f"    {rel}")
        except Exception as e:
            log(f"    couldn't get {rel}: {e}")
            STATUS["error"] = f"{rel}: {e}"
        STATUS["done"] += 1
    STATUS.update(state="idle", changed=changed, at=time.time())
    return changed
