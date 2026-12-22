"""Which joystick the game calls js1, js2, ...: check it against the order you want, repair exported layouts, show bindings.

Reads Game.log, the active control profile and exported layouts. The only file it ever writes in the game folder is a new
"<name>_fixed.xml" next to an exported layout, which you load in the game yourself. The active profile is never touched.
"""
import json
import os
import re
import shutil
import string
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import action_labels

MAPPINGS = Path("user/client/0/Controls/Mappings")
PROFILE = Path("user/client/0/Profiles/default/actionmaps.xml")
ROOTS = ("Program Files/Roberts Space Industries", "Roberts Space Industries", "Games/Roberts Space Industries", "Program Files (x86)/Roberts Space Industries")
GUID = r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}"
CONNECT = re.compile(r"<([^>]+)>\s*-\s*Connected joystick(\d+):\s*(.+?)\s*\{(" + GUID + r")\}")
OPTIONS = re.compile(r'<options\s+type="joystick"[^>]*>')
INSTANCE = re.compile(r'(instance=")(\d+)(")')
JS_INPUT = re.compile(r"\bjs(\d+)_")
ACTIVE = "active"

# VKB Gladiator EVO: the picture for each stick, if the player has put it in stickmaps/
STICKS = {"0201231D": "evo_omni", "0200231D": "evo_std"}
VJOY = "BEAD1234"
ARROWS = {"up": "↑", "down": "↓", "left": "←", "right": "→", "upleft": "↖", "upright": "↗", "downleft": "↙", "downright": "↘"}


def find_game(hint):
    """The given folder if it exists, else LIVE (or another channel) in the usual places on each drive."""
    if hint and Path(hint).is_dir():
        return Path(hint)
    for ch in ("LIVE", "PTU", "EPTU"):
        for d in string.ascii_uppercase[2:]:
            for r in ROOTS:
                p = Path(f"{d}:/") / r / "StarCitizen" / ch
                try:
                    if (p / PROFILE).is_file():
                        return p
                except OSError:
                    break
    return None


def devices_in(text):
    """[{n, name, guid}] from the joystick <options> tags that name a device (empty slots are skipped)."""
    out = []
    for m in OPTIONS.finditer(text):
        tag = m.group(0)
        n, g = INSTANCE.search(tag), re.search(r"\{(" + GUID + r")\}", tag)
        if n and g:
            p = re.search(r'Product="([^"{]*)', tag)
            out.append({"n": int(n.group(2)), "name": " ".join(p.group(1).split()) if p else "", "guid": g.group(1).upper()})
    return sorted(out, key=lambda d: d["n"])


def connected_in(text):
    """The devices of the last session in a piece of Game.log, or None if it lists none."""
    block, ts = None, None
    for m in CONNECT.finditer(text):
        if block is None or m.group(2) == "0":
            block = []
        block.append({"name": " ".join(m.group(3).split()), "guid": m.group(4).upper()})
        ts = m.group(1)
    return None if block is None else {"ts": ts, "devices": block}


def actual_order(profile, log):
    """The saved profile decides the numbers (matched by device id); the log only says which devices were plugged in."""
    seen = {d["guid"] for d in log["devices"]} if log else None
    order = [dict(d) for d in profile if seen is None or d["guid"] in seen]
    saved, used = {d["guid"] for d in profile}, {d["n"] for d in order}
    for d in (log or {}).get("devices", []):
        if d["guid"] not in saved:
            n = next(i for i in range(1, 99) if i not in used)
            used.add(n)
            order.append({"n": n, **d})
    return sorted(order, key=lambda d: d["n"])


def swaps(want, order):
    """Console commands that bring every device to its wanted number, by swapping two at a time."""
    pos, have, out = {d["guid"]: d["n"] for d in order}, {d["n"] for d in order}, []
    for w in sorted(want, key=lambda w: w["n"]):
        cur = pos.get(w["guid"])
        if cur is None or cur == w["n"] or w["n"] not in have:
            continue
        for g, n in pos.items():
            if n == w["n"]:
                pos[g] = cur
        pos[w["guid"]] = w["n"]
        out.append(f"pp_resortdevices joystick {cur} {w['n']}")
    return out


def compare(want, order):
    now, rows = {d["guid"]: d for d in order}, []
    for w in want:
        d = now.get(w["guid"])
        rows.append({**w, "now": d["n"] if d else None, "state": "missing" if d is None else "ok" if d["n"] == w["n"] else "moved"})
    ids = {w["guid"] for w in want}
    rows += [{"guid": d["guid"], "name": d["name"], "n": None, "now": d["n"], "state": "new"} for d in order if d["guid"] not in ids]
    return sorted(rows, key=lambda r: (r["now"] or 99, r["n"] or 99))


def renumber(text, want):
    """Rewrite jsN throughout a layout so each device has its wanted number. Everything else stays byte for byte."""
    ids = {w["guid"]: w["n"] for w in want}
    perm = {d["n"]: ids[d["guid"]] for d in devices_in(text) if d["guid"] in ids}
    if len(set(perm.values())) != len(perm):
        raise ValueError("two devices want the same number")
    # whoever sits on a taken number moves to a freed one, so no two devices end up sharing a number
    free = sorted(set(perm) - set(perm.values()))
    for n, f in zip(sorted(set(perm.values()) - set(perm)), free):
        perm[n] = f
    if all(a == b for a, b in perm.items()):
        return None
    num = lambda s: str(perm.get(int(s), int(s)))  # noqa: E731
    text = OPTIONS.sub(lambda m: INSTANCE.sub(lambda i: i.group(1) + num(i.group(2)) + i.group(3), m.group(0), count=1), text)
    return re.sub(r'input="[^"]*"', lambda m: JS_INPUT.sub(lambda j: f"js{num(j.group(1))}_", m.group(0)), text)


def bindings(text):
    """{joystick number: {input: [{action, label, map, combo, taps}]}}; a combination is listed under each of its parts."""
    out = {}
    for am in ET.fromstring(text).iter("actionmap"):
        for a in am.findall("action"):
            for r in a.findall("rebind"):
                inp = (r.get("input") or "").strip()
                for part in inp.split("+"):
                    m = re.fullmatch(r"js(\d+)_([a-z0-9_]+)", part.strip())
                    if m:
                        name = a.get("name", "")
                        out.setdefault(int(m.group(1)), {}).setdefault(m.group(2), []).append(
                            {"action": name, "label": action_labels.label_for(name), "map": am.get("name", ""), "combo": inp if "+" in inp else "", "taps": r.get("multiTap") or ""})
    return out


class Joysticks:
    def __init__(self, path, game_dir, maps_dir):
        self.path, self.game, self.maps_dir = Path(path), find_game(game_dir), Path(maps_dir)
        self.lock = threading.Lock()
        self.log = {"key": None, "pos": 0, "tail": "", "last": None}

    def want(self):
        try:
            return [w for w in json.loads(self.path.read_text(encoding="utf-8"))["want"] if isinstance(w.get("n"), int)]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return []

    def set_want(self, rows):
        out = []
        for r in rows if isinstance(rows, list) else []:
            if not isinstance(r, dict) or not re.fullmatch(GUID, str(r.get("guid"))) or type(r.get("n")) is not int or not 1 <= r["n"] <= 16:
                raise ValueError("bad device")
            out.append({"guid": r["guid"].upper(), "name": str(r.get("name") or "")[:80], "n": r["n"]})
        if len({r["n"] for r in out}) != len(out) or len({r["guid"] for r in out}) != len(out):
            raise ValueError("two devices want the same number")
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"want": out}, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def _log(self):
        """Game.log grows to many MB while playing: only read what is new since last time."""
        p = self.game / "Game.log"
        with self.lock:
            L = self.log
            try:
                st = p.stat()
                if st.st_size < L["pos"] or L["key"] != st.st_ctime_ns:
                    L.update(key=st.st_ctime_ns, pos=0, tail="", last=None)
                if st.st_size > L["pos"]:
                    with open(p, "rb") as f:
                        f.seek(L["pos"])
                        raw = f.read()
                    L["pos"] += len(raw)
                    text = L["tail"] + raw.decode("utf-8", "ignore")
                    cut = text.rfind("\n") + 1
                    L["tail"] = text[cut:]
                    new = connected_in(text[:cut])
                    if new:
                        if L["last"] and not re.search(r"Connected joystick0:", text[:cut]):  # the same list, read in two parts
                            new["devices"] = L["last"]["devices"] + new["devices"]
                        L["last"] = new
            except OSError:
                pass
            return L["last"]

    def _read(self, p):
        return p.read_text(encoding="utf-8-sig", errors="replace")

    def layouts(self):
        d = self.game / MAPPINGS
        fs = sorted(d.glob("*.xml"), key=lambda p: p.stat().st_mtime, reverse=True) if d.is_dir() else []
        return [{"name": p.name, "when": time.strftime("%Y-%m-%d", time.localtime(p.stat().st_mtime))} for p in fs]

    def _file(self, name):
        if name == ACTIVE:
            return self.game / PROFILE
        if name not in {x["name"] for x in self.layouts()}:  # only ever a file we listed ourselves
            raise ValueError("unknown layout")
        return self.game / MAPPINGS / name

    def status(self):
        if not self.game:
            return {"state": "no_game"}
        try:
            prof = devices_in(self._read(self.game / PROFILE))
        except OSError:
            prof = []
        log, want = self._log(), self.want()
        order = actual_order(prof, log)
        rows = compare(want, order)
        return {"state": "ok", "rows": rows, "set": bool(want), "session": (log or {}).get("ts"), "commands": swaps(want, order),
                "wrong": sum(r["state"] in ("moved", "missing") for r in rows) if want else 0}

    def fix(self, name):
        if name == ACTIVE:
            raise ValueError("choose an exported layout")
        src = self._file(name)
        raw = src.read_bytes()
        bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
        text = renumber(raw[len(bom):].decode("utf-8"), self.want())
        if text is None:
            raise ValueError("this layout already matches your order")
        out = src.with_name(re.sub(r"_exported$", "", src.stem) + "_fixed.xml")
        if out == src:
            raise ValueError("choose the original layout, not the fixed copy")
        if out.exists():
            bk = self.path.parent / "layout-backups"
            bk.mkdir(exist_ok=True)
            shutil.copy2(out, bk / f"{out.stem}.{datetime.now():%Y%m%d-%H%M%S}.xml")
        out.write_bytes(bom + text.encode("utf-8"))
        return {"ok": True, "file": out.name, "command": f"pp_rebindkeys {out.stem}"}

    def sticks(self, name):
        if not self.game:
            return {"state": "no_game"}
        text = self._read(self._file(name or ACTIVE))
        binds, devs = bindings(text), []
        for d in devices_in(text):
            b, pic = binds.get(d["n"], {}), self._picture(d["guid"][:8])
            devs.append({**d, "vjoy": d["guid"].startswith(VJOY), "inputs": b, "picture": pic})
        where = {}
        for d in devs:
            for inp, items in d["inputs"].items():
                for i in items:
                    where.setdefault((i["map"], i["action"], i["label"]), {}).setdefault(d["n"], inp)
        both = [{"label": k[2], "action": k[1], "on": [f"js{n} {i}" for n, i in sorted(v.items())]} for k, v in where.items() if len(v) > 1]
        return {"state": "ok", "file": name or ACTIVE, "layouts": self.layouts(), "devices": devs, "both": both}

    def _picture(self, guid8):
        t = STICKS.get(guid8)
        try:
            j = json.loads((self.maps_dir / f"{t}.json").read_text(encoding="utf-8")) if t else None
            if not j or not (self.maps_dir / j["image"]).is_file():
                return None
        except (OSError, ValueError):
            return None
        boxes = []
        for b in j["boxes"]:
            kind, _, arg = b["key"].partition(":")
            inp = f"button{arg}" if kind == "button" else f"hat1_{arg}" if kind == "hat" else {"alog_base": "slider1", "alog_grip": "slider2"}.get(arg, "")
            boxes.append({"x": b["x"], "y": b["y"], "w": b["w"], "h": b["h"], "input": inp, "tag": arg if kind == "button" else ARROWS.get(arg, "A")})
        return {"src": f"/stickmaps/{j['image']}", "boxes": boxes}
