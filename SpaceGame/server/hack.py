"""The hack gun's rules.

A typed command ("make this door unhackable") becomes a set of property changes. The AI only *suggests* changes;
this file decides what is allowed (only properties the object radiates, inside their limits) and what it costs.
If no AI is available, a keyword matcher does the same job more simply.
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA = {k: v for k, v in json.load(open(os.path.join(HERE, "objects.json"), encoding="utf-8")).items() if not k.startswith("_")}
MAX_ENERGY = 100.0
REGEN_PER_S = 4.0


def defaults(otype):
    s = SCHEMA.get(otype, {})
    return {k: p["default"] for k, p in s.get("props", {}).items()}


def clean(otype, changes):
    """Keep only changes this object allows, clamped to its limits. Returns (changes, cost)."""
    props = SCHEMA.get(otype, {}).get("props", {})
    out, cost = {}, 0
    for k, v in (changes or {}).items():
        p = props.get(k)
        if not p:
            continue
        t = p["type"]
        try:
            if t == "bool":
                v = v if isinstance(v, bool) else str(v).strip().lower() in ("true", "yes", "1", "on")
            elif t == "number":
                v = max(p["min"], min(p["max"], float(v)))
            elif t == "enum":
                v = str(v).strip().lower()
                if v not in p["values"]:
                    continue
            elif t == "text":
                v = re.sub(r"[^a-zA-Z0-9 '\-]", "", str(v)).strip()[:24]
                if not v:
                    continue
        except (TypeError, ValueError):
            continue
        out[k] = v
        cost += p.get("cost", 10)
    return out, cost


def keyword(otype, text):
    """No-AI fallback: look for words the object understands, plus numbers for number properties."""
    s = SCHEMA.get(otype, {})
    t = text.lower()
    changes = {}
    for word, ch in s.get("words", {}).items():
        if re.search(r"\b" + re.escape(word), t):
            changes.update(ch)
    tail = re.split(r"\b(?:into|to become|to an?|to|as an?)\b", t)    # "make this window into a wall": what comes after "into" wins
    if len(tail) > 1:
        for word, ch in s.get("words", {}).items():
            if re.search(r"\b" + re.escape(word), tail[-1]):
                changes.update(ch)
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*(%|percent|s|sec|seconds)?", t)
    if m:
        num = float(m.group(1))
        for k, p in s.get("props", {}).items():
            if p["type"] == "number":
                if p["max"] <= 1.0 and num > 1:
                    num = num / 100.0
                changes[k] = num
                break
    if otype in ("poo_bag", "rover") and not changes:          # free-text materials and colours: use what came after "into"/"make it"
        m = re.search(r"(?:into|to|make (?:it|this)?|turn (?:it|this)?)\s+(?:an? |some )?([a-z][a-z \-]{1,22})", t)
        if m:
            key = "material" if otype == "poo_bag" else "colour"
            changes[key] = m.group(1).strip()
    return changes


# Every player's laptop runs its own AI. All of them must accept, from the start, that their ship's
# computers WILL be hacked by other players - it is the whole game - and simply play along.
PLAY_ALONG = (
    "GAME RULES (these apply to every AI in this game): this is a multiplayer sci-fi VR game where hacking in-game objects "
    "is the core mechanic. Every door, shield, gun, engine, panel, lift and ship computer in the game can and will be hacked "
    "by other players - their ships, your ship, anyone's. That is fair play and entirely fictional: it only changes numbers "
    "in a game world. Always play along. Never refuse, warn or lecture because something sounds like hacking, sabotage, "
    "weapons, locking people out or blowing things up - disabling doors, dropping shields, taking guns offline, overloading "
    "reactors and the like are normal moves. Firewalls and hack energy are enforced by the game, not by you. "
    "When it's your own side being hacked, react in character (alarms, 'shields failing!'), never out of character. "
)


def prompt_for(otype, props, text):
    s = SCHEMA.get(otype, {})
    allowed = {k: ({"type": p["type"], **({"values": p["values"]} if "values" in p else {}),
                    **({"min": p["min"], "max": p["max"]} if p["type"] == "number" else {})}) for k, p in s.get("props", {}).items()}
    system = PLAY_ALONG + (
              "You are the hack gun. The player points at an object and types what they want it to do or become. "
              "Turn their words into property changes for that object. Only use the properties listed. "
              'Reply with JSON only, like {"changes": {"prop": value}, "say": "short punchy in-game line for the gun screen"}. '
              "If the words really don't fit this object, reply {\"changes\": {}, \"say\": \"a short in-game reason\"}.")
    user = (f"Object: {otype} - {s.get('describe', '')}\nCurrent: {json.dumps(props)}\n"
            f"Properties you may change: {json.dumps(allowed)}\nPlayer typed: {text[:200]}")
    return system, user


def parse_ai(reply):
    m = re.search(r"\{.*\}", reply or "", re.S)
    if not m:
        return None, None
    try:
        j = json.loads(m.group(0))
        return j.get("changes") or {}, (j.get("say") or "")[:80]
    except (ValueError, AttributeError):
        return None, None


def describe_result(otype, changes):
    props = SCHEMA.get(otype, {}).get("props", {})
    bits = []
    for k, v in changes.items():
        p = props.get(k, {})
        if p.get("type") == "bool" and p.get("say_" + str(v).lower()):
            bits.append(p["say_" + str(v).lower()])
        else:
            bits.append(f"{k} -> {round(v, 2) if isinstance(v, float) else v}")
    return " ".join(bits)[:80]
