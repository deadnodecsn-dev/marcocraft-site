#!/usr/bin/env python3
"""MARCOCRAFT site sync: builds leaderboards.json (+ a map image every few days)
from the server files and pushes them to the GitHub Pages repo.
Runs from cron on CT 100. Only READS server files; only WRITES inside the site repo."""
import json, re, subprocess, sys, time
from pathlib import Path

SERVER = Path("/var/opt/minecraft/crafty/crafty-4/servers/42f7fb16-fae3-4946-b84f-8e6de548973c")
SITE = Path("/opt/marcocraft-sync/site")
STATS = SERVER / "world/players/stats"
ESS = SERVER / "plugins/Essentials/userdata"
TILES = SERVER / "plugins/squaremap/web/tiles/minecraft_overworld/0"   # zoom 0 = most zoomed out
TOP = 5
MAP_EVERY = 3 * 24 * 3600      # rebuild the map every 3 days
MAP_MAX = 1600                 # map width/height cap in px
HIDE = set()                   # names to keep off the boards, e.g. {"SomeAlt"}


def git(*a):
    return subprocess.run(["git", "-C", str(SITE), *a], capture_output=True, text=True)


def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


def names():
    n = {}
    try:
        for e in json.loads((SERVER / "usercache.json").read_text()):
            n[e["uuid"]] = e["name"]
    except Exception as e:
        log("usercache:", e)
    return n


def read_stats():
    out = {}
    for f in STATS.glob("*.json"):
        try:
            s = json.loads(f.read_text()).get("stats", {})
        except Exception:
            continue
        hours = s.get("minecraft:custom", {}).get("minecraft:play_time", 0) / 72000
        mined = sum(s.get("minecraft:mined", {}).values())
        out[f.stem] = (hours, mined)
    return out


def read_money(nm):
    out = {}
    for f in ESS.glob("*.yml"):
        t = f.read_text(errors="ignore")
        m = re.search(r"^money:\s*'?(-?[0-9.]+)'?", t, re.M)
        a = re.search(r"^last-account-name:\s*'?([^'\n]+)'?", t, re.M)
        if a:
            nm.setdefault(f.stem, a.group(1).strip())
        if m:
            out[f.stem] = float(m.group(1))
    return out


def top(values, nm, rnd):
    rows = [[nm.get(u, u[:8]), rnd(v)] for u, v in values.items() if nm.get(u, u) not in HIDE]
    rows.sort(key=lambda r: r[1], reverse=True)
    return rows[:TOP]


def build_map(out):
    from PIL import Image
    tiles = []
    for f in TILES.glob("*.png"):
        m = re.fullmatch(r"(-?\d+)_(-?\d+)\.png", f.name)
        if m:
            tiles.append((int(m[1]), int(m[2]), f))
    if not tiles:
        log("map: no tiles in", TILES)
        return False
    x0, x1 = min(t[0] for t in tiles), max(t[0] for t in tiles)
    z0, z1 = min(t[1] for t in tiles), max(t[1] for t in tiles)
    size = Image.open(tiles[0][2]).size[0]
    img = Image.new("RGB", ((x1 - x0 + 1) * size, (z1 - z0 + 1) * size), (30, 31, 34))
    for x, z, f in tiles:
        try:
            t = Image.open(f).convert("RGBA")
        except Exception:
            continue
        img.paste(t, ((x - x0) * size, (z - z0) * size), t)
    img.thumbnail((MAP_MAX, MAP_MAX))
    img.save(out, quality=82)
    log("map: built", img.size, "from", len(tiles), "tiles")
    return True


def main():
    r = git("pull", "--rebase", "--autostash", "-q")
    if r.returncode:
        log("git pull failed:", r.stderr.strip())
        return 1

    nm = names()
    st = read_stats()
    money = read_money(nm)
    boards = [
        {"t": "Richest players", "u": "money", "rows": top(money, nm, lambda v: round(v, 2))},
        {"t": "Most playtime", "u": "hours", "rows": top({u: s[0] for u, s in st.items()}, nm, lambda v: int(v))},
        {"t": "Most blocks mined", "u": "blocks", "rows": top({u: s[1] for u, s in st.items()}, nm, int)},
    ]

    lb = SITE / "leaderboards.json"
    old = {}
    try:
        old = json.loads(lb.read_text())
    except Exception:
        pass
    now = int(time.time())
    data = {"updated": now if old.get("boards") != boards else old.get("updated", now),
            "map": old.get("map")}

    mp = SITE / "map.jpg"
    if not mp.exists() or now - (old.get("map") or 0) > MAP_EVERY:
        try:
            if build_map(mp):
                data["map"] = now
        except Exception as e:
            log("map failed:", e)
    data["boards"] = boards

    lb.write_text(json.dumps(data, indent=1))
    git("add", "leaderboards.json", "map.jpg")
    if git("diff", "--cached", "--quiet").returncode == 0:
        log("no changes")
        return 0
    git("commit", "-qm", "Sync leaderboards" + (" + map" if data["map"] == now else ""))
    r = git("push", "-q")
    log("pushed" if r.returncode == 0 else "push failed: " + r.stderr.strip())
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
