"""Ship importer: a Blender skeleton (.glb or .obj) -> a game-ready ship file.

  python server/importer.py ships/drop_here/my_ship.glb [--scale 3]

Reads the frame (no add-ons needed), finds the hull's ribs, the mount points (empties/single vertices named
mount_*), sizes it into a ship class, checks the limits, fingerprints it, and writes ships/approved/<name>.json.
The game then grows walls, windows, doors, engines, pipes, a ramp and a cockpit canopy onto the frame, and every
one of those parts is hackable.

Conventions (from your Wedge): Y up, +Z is the nose, metres. Objects named hull_frame / deck_and_cargo / ramp_hinge /
engine_mounts / landing_gear / cockpit_tower, and mount points named mount_engine_L, mount_ramp_hinge, mount_pilot_seat...
"""
import hashlib
import json
import math
import os
import struct
import sys

CLASSES = [  # name, max length (m, after scaling), max triangles, points budget
    ("fighter", 20, 10000, 60),
    ("frigate", 80, 40000, 120),
    ("capital", 300, 80000, 300),
]


# ---------------------------------------------------------------- readers
def read_obj(path):
    groups, mounts, cur, verts = {}, {}, None, []
    for line in open(path, encoding="utf-8", errors="replace"):
        p = line.split()
        if not p:
            continue
        if p[0] == "o":
            cur = p[1]
            if not cur.startswith("mount_"):
                groups.setdefault(cur, {"v": [], "f": []})
        elif p[0] == "v":
            verts.append(tuple(float(x) for x in p[1:4]))
            if cur and cur.startswith("mount_"):
                mounts[cur[6:]] = list(verts[-1])
        elif p[0] == "f" and cur in groups:
            groups[cur]["f"].append([int(x.split("/")[0]) - 1 for x in p[1:]])
    out = {}
    for name, g in groups.items():                       # re-index each object's faces onto its own vertex list
        used = sorted({i for f in g["f"] for i in f})
        remap = {i: k for k, i in enumerate(used)}
        out[name] = {"v": [verts[i] for i in used], "f": [[remap[i] for i in f] for f in g["f"]]}
    return out, mounts


def read_glb(path):
    b = open(path, "rb").read()
    if b[:4] != b"glTF":
        raise ValueError("not a .glb file")
    n = struct.unpack("<I", b[12:16])[0]
    j = json.loads(b[20:20 + n])
    off = 20 + n
    bin_ = b[off + 8: off + 8 + struct.unpack("<I", b[off:off + 4])[0]] if off < len(b) else b""

    def accessor(i):
        a = j["accessors"][i]
        bv = j["bufferViews"][a["bufferView"]]
        start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        comps = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
        fmt = {5126: "f", 5125: "I", 5123: "H", 5121: "B"}[a["componentType"]]
        size = struct.calcsize(fmt)
        stride = bv.get("byteStride", size * comps)
        return [struct.unpack_from("<" + fmt * comps, bin_, start + k * stride) for k in range(a["count"])]

    def mat(node):
        import itertools  # noqa: F401
        t = node.get("translation", [0, 0, 0]); s = node.get("scale", [1, 1, 1]); q = node.get("rotation", [0, 0, 0, 1])
        x, y, z, w = q
        r = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
             [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
             [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
        return [[r[i][0] * s[0], r[i][1] * s[1], r[i][2] * s[2], t[i]] for i in range(3)]

    def mul(a, b_):
        return [[sum(a[i][k] * (b_[k][jj] if k < 3 else 0) for k in range(3)) + (a[i][3] if jj == 3 else 0) for jj in range(4)] for i in range(3)]

    def apply(m, p):
        return tuple(m[i][0] * p[0] + m[i][1] * p[1] + m[i][2] * p[2] + m[i][3] for i in range(3))

    groups, mounts = {}, {}
    ident = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]]

    def walk(ni, parent):
        node = j["nodes"][ni]
        m = mul(parent, mat(node))
        name = node.get("name", f"node{ni}")
        if name.startswith("mount_"):
            mounts[name[6:]] = list(apply(m, (0, 0, 0)))
        if "mesh" in node:
            g = groups.setdefault(name, {"v": [], "f": []})
            for prim in j["meshes"][node["mesh"]]["primitives"]:
                pos = accessor(prim["attributes"]["POSITION"])
                base = len(g["v"])
                g["v"] += [apply(m, p) for p in pos]
                idx = [i[0] for i in accessor(prim["indices"])] if "indices" in prim else list(range(len(pos)))
                g["f"] += [[base + idx[k], base + idx[k + 1], base + idx[k + 2]] for k in range(0, len(idx) - 2, 3)]
        for c in node.get("children", []):
            walk(c, m)

    scene = j.get("scenes", [{}])[j.get("scene", 0)] if j.get("scenes") else {"nodes": list(range(len(j["nodes"])))}
    for ni in scene.get("nodes", []):
        walk(ni, ident)
    return {k: v for k, v in groups.items() if v["f"]}, mounts


# ---------------------------------------------------------------- frame analysis
def components(g):
    """Split an object into its separate bars (connected pieces), merging vertices that sit on top of each other."""
    key = {}
    vid = []
    for p in g["v"]:
        k = (round(p[0], 4), round(p[1], 4), round(p[2], 4))
        vid.append(key.setdefault(k, len(key)))
    parent = list(range(len(key)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for f in g["f"]:
        for a, b in zip(f, f[1:]):
            ra, rb = find(vid[a]), find(vid[b])
            if ra != rb:
                parent[ra] = rb
    pts = {}
    inv = {v: k for k, v in key.items()}
    for v in range(len(key)):
        pts.setdefault(find(v), []).append(inv[v])
    return list(pts.values())


def segment(pts):
    """A bar's centre line: the two ends of its longest direction."""
    best, a_, b_ = -1, None, None
    for i in range(len(pts)):
        for k in range(i + 1, len(pts)):
            d = sum((pts[i][c] - pts[k][c]) ** 2 for c in range(3))
            if d > best:
                best, a_, b_ = d, pts[i], pts[k]
    ax = [b_[c] - a_[c] for c in range(3)]
    L = math.sqrt(best) or 1
    ax = [c / L for c in ax]
    proj = [sum((p[c] - a_[c]) * ax[c] for c in range(3)) for p in pts]
    lo = [p for p, t in zip(pts, proj) if t < L / 2]
    hi = [p for p, t in zip(pts, proj) if t >= L / 2]
    mean = lambda q: [sum(p[c] for p in q) / len(q) for c in range(3)]
    e1, e2 = mean(lo), mean(hi)
    thick = max(0.01, min(0.2, 2 * max(math.dist(p, e1 if t < L / 2 else e2) for p, t in zip(pts, proj))))
    return e1, e2, thick


def find_ribs(segs):
    """Ribs are the bars lying flat across the ship (same Z at both ends). Group them by Z; each group's corners
    in order round the middle make one ring of the hull."""
    bykey = {}
    for a, b, _ in segs:
        if abs(a[2] - b[2]) < 0.06 and math.dist(a, b) > 0.15:
            z = round((a[2] + b[2]) / 2 / 0.1) * 0.1
            bykey.setdefault(z, []).extend([a, b])
    rings = []
    for z, pts in sorted(bykey.items()):
        uniq = []
        for p in pts:
            if not any(math.dist(p[:2], q[:2]) < 0.06 for q in uniq):
                uniq.append(p)
        if len(uniq) < 4:
            continue
        cx = sum(p[0] for p in uniq) / len(uniq)
        cy = sum(p[1] for p in uniq) / len(uniq)
        uniq.sort(key=lambda p: math.atan2(p[1] - cy, p[0] - cx))
        rings.append({"z": round(sum(p[2] for p in uniq) / len(uniq), 4), "pts": [[round(p[0], 4), round(p[1], 4)] for p in uniq]})
    n = max((len(r["pts"]) for r in rings), default=0)
    return [r for r in rings if len(r["pts"]) == n]


def convex_panels(points, min_y=None):
    """Wrap a skin round a set of frame points (a convex hull) and merge it into flat panels - used for the cockpit
    canopy, so whatever shape of tower you model gets glass that fits it."""
    pts = []
    for p in points:
        if (min_y is None or p[1] >= min_y) and not any(math.dist(p, q) < 0.05 for q in pts):
            pts.append(p)
    sub = lambda a, b: [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
    cross = lambda a, b: [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
    dot = lambda a, b: a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
    planes = []
    n = len(pts)
    for i in range(n):
        for j in range(i + 1, n):
            for k in range(j + 1, n):
                nrm = cross(sub(pts[j], pts[i]), sub(pts[k], pts[i]))
                L = math.sqrt(dot(nrm, nrm))
                if L < 1e-6:
                    continue
                nrm = [c / L for c in nrm]
                d = dot(nrm, pts[i])
                side = [dot(nrm, p) - d for p in pts]
                if max(side) <= 0.02:
                    pass
                elif min(side) >= -0.02:
                    nrm, d = [-c for c in nrm], -d
                else:
                    continue
                if not any(dot(nrm, q[0]) > 0.995 and abs(q[1] - d) < 0.03 for q in planes):
                    planes.append((nrm, d))
    panels = []
    for nrm, d in planes:
        on = [p for p in pts if abs(dot(nrm, p) - d) < 0.03]
        if len(on) < 3:
            continue
        c = [sum(p[x] for p in on) / len(on) for x in range(3)]
        u = sub(on[0], c); L = math.sqrt(dot(u, u)) or 1; u = [x / L for x in u]; v = cross(nrm, u)
        on.sort(key=lambda p: math.atan2(dot(sub(p, c), v), dot(sub(p, c), u)))
        panels.append({"n": [round(x, 4) for x in nrm], "pts": [[round(x, 4) for x in p] for p in on]})
    return panels


def import_ship(path, scale=3.0):
    raw = open(path, "rb").read()
    groups, mounts = read_glb(path) if path.lower().endswith(".glb") else read_obj(path)
    bars, tris = {}, 0
    for name, g in groups.items():
        bars[name] = [segment(c) for c in components(g) if len(c) >= 4]
        tris += sum(len(f) - 2 for f in g["f"])
    rings = find_ribs(bars.get("hull_frame", []) or [s for v in bars.values() for s in v])
    allp = [p for g in groups.values() for p in g["v"]]
    lo = [min(p[c] for p in allp) for c in range(3)]
    hi = [max(p[c] for p in allp) for c in range(3)]
    # the nose: the frontmost point the hull bars reach
    hull_pts = [p for a, b, _ in bars.get("hull_frame", []) for p in (a, b)]
    nose = max(hull_pts, key=lambda p: p[2]) if hull_pts else [0, 0, hi[2]]
    length = (hi[2] - lo[2]) * scale
    cls = next((c for c in CLASSES if length <= c[1]), CLASSES[-1])
    S = lambda p: [round(c * scale, 4) for c in p]
    # cockpit canopy: a skin round the tower frame (above the upper deck)
    tower = [p for a, b, _ in bars.get("cockpit_tower", []) for p in (a, b)]
    deck_y = max((p[1] for a, b, _ in bars.get("deck_and_cargo", []) for p in (a, b)), default=0)
    canopy = convex_panels(tower, min_y=deck_y + 0.6) if tower else []
    spec = {
        "name": os.path.splitext(os.path.basename(path))[0].split("-", 1)[-1],
        "source": os.path.basename(path), "fingerprint": hashlib.sha256(raw).hexdigest()[:16],
        "scale": scale, "class": cls[0], "length_m": round(length, 2),
        "width_m": round((hi[0] - lo[0]) * scale, 2), "height_m": round((hi[1] - lo[1]) * scale, 2),
        "triangles": tris, "limits_ok": tris <= cls[2] and length <= cls[1],
        "bbox": [S(lo), S(hi)],
        "rings": [{"z": round(r["z"] * scale, 4), "pts": [S(p) for p in r["pts"]]} for r in rings],
        "nose": S(nose),
        "mounts": {k: S(v) for k, v in mounts.items()},
        "bars": {k: [[*S(a), *S(b), round(t * scale, 3)] for a, b, t in v] for k, v in bars.items()},
        "deck_y": round(deck_y * scale, 4),
        "canopy": [{"n": c["n"], "pts": [S(p) for p in c["pts"]]} for c in canopy],
    }
    return spec


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    scale = float(sys.argv[sys.argv.index("--scale") + 1]) if "--scale" in sys.argv else 3.0
    spec = import_ship(sys.argv[1], scale)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_dir = os.path.join(root, "ships", "approved")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, spec["name"] + ".json")
    json.dump(spec, open(out, "w"), separators=(",", ":"))
    print(f"  {spec['name']}: {spec['class']}, {spec['length_m']} m long, {len(spec['rings'])} ribs, "
          f"{len(spec['mounts'])} mount points, {spec['triangles']} triangles, limits {'OK' if spec['limits_ok'] else 'EXCEEDED'}")
    print(f"  -> {out}")
