"""Local-only hangar log and saved loadouts.

Hangar: every vehicle the telemetry shows you controlling is noted (first/last seen, time spent, role, the weapons
actually fitted when seen). Telemetry only ever describes the vehicle you are in, so this is "ships seen while flying"
-- it cannot know what you own. You can star ships you own; nothing is guessed. Stored in data/hangar.json.
Loadouts: named weapon plans you build in the dashboard. Stored in data/loadouts.json. Nothing leaves the machine and
nothing here touches the game: it is planning data only.
"""
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

CLASS_RE = re.compile(r"^[A-Za-z0-9_]{1,80}$")
INSTANCE_SUFFIX = re.compile(r"_\d{8,}$")


def weapon_class(name):
    """Telemetry weapon names carry an instance id: BEHR_LaserCannon_S5_1008946969258 -> BEHR_LaserCannon_S5."""
    if not name or name == "None":
        return None
    return INSTANCE_SUFFIX.sub("", str(name))


class Store:
    def __init__(self, data_dir):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.ships = self._load("hangar.json", {})
        self.loadouts = self._load("loadouts.json", {})
        self.fits = self._load("fitted.json", {})
        self._dirty = False
        self._last_save = 0.0
        self._cur = None
        self._cur_at = 0.0

    def _load(self, name, default):
        try:
            return json.loads((self.dir / name).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return default

    def _save(self, name, obj):
        tmp = self.dir / (name + ".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.dir / name)

    # ------------------------------------------------------------ hangar
    def observe(self, state, dt):
        """Called every few seconds with the live flattened state."""
        cls = state.get("vehicle.state.class_name")
        if not cls or not CLASS_RE.match(str(cls)) or state.get("game.state") != "GAME_STATE_IN_GAME":
            self._cur = None
            return
        now = time.time()
        role = str(state.get("actor.state.crew_role") or "").replace("ACTOR_CREW_ROLE_", "").lower() or None
        weapons = []
        n = state.get("weapons.weapons.#len") or 0
        for i in range(int(n)):
            w = weapon_class(state.get(f"weapons.weapons[{i}].name"))
            if w:
                weapons.append(w)
        with self.lock:
            s = self.ships.setdefault(cls, {"class_name": cls, "first_seen": now, "seconds": 0.0, "pilot_seconds": 0.0, "visits": 0, "mine": False})
            if self._cur != cls or now - self._cur_at > 120:
                s["visits"] += 1
            self._cur, self._cur_at = cls, now
            s["name"] = state.get("vehicle.state.name") or s.get("name")
            s["maker"] = state.get("vehicle.state.manufacturer") or s.get("maker")
            s["last_seen"] = now
            s["seconds"] += dt
            if role == "pilot":
                s["pilot_seconds"] += dt
            s["last_role"] = role
            if weapons:
                s["weapons_seen"] = weapons
                s["weapons_seen_at"] = now
            self._dirty = True
        self.flush()

    def flush(self, force=False):
        now = time.time()
        with self.lock:
            if not self._dirty or (not force and now - self._last_save < 30):
                return
            self._save("hangar.json", self.ships)
            self._dirty, self._last_save = False, now

    def hangar(self):
        with self.lock:
            return sorted(self.ships.values(), key=lambda s: -s.get("last_seen", 0))

    def set_mine(self, cls, mine):
        with self.lock:
            if cls in self.ships:
                self.ships[cls]["mine"] = bool(mine)
                self._dirty = True
        self.flush(True)

    def forget(self, cls):
        with self.lock:
            self.ships.pop(cls, None)
            self._dirty = True
        self.flush(True)

    # ------------------------------------------------------------ loadouts
    def list_loadouts(self, ship=None):
        with self.lock:
            return sorted((l for l in self.loadouts.values() if not ship or l["ship"] == ship), key=lambda l: -l["updated"])

    def save_loadout(self, body):
        ship = str(body.get("ship", ""))
        name = str(body.get("name", "")).strip()[:60]
        picks = body.get("picks")
        if not CLASS_RE.match(ship) or not name or not isinstance(picks, dict) or len(picks) > 200:
            return None, "need a ship, a name and picks"
        clean = {}
        for k, v in picks.items():
            if not re.match(r"^[A-Za-z0-9_.\-]{1,120}$", str(k)) or not CLASS_RE.match(str(v)):
                return None, "bad pick"
            clean[str(k)] = str(v)
        lid = str(body.get("id") or "")
        with self.lock:
            if lid not in self.loadouts:
                lid = uuid.uuid4().hex[:10]
            self.loadouts[lid] = {"id": lid, "ship": ship, "name": name, "picks": clean,
                                  "created": self.loadouts.get(lid, {}).get("created", time.time()), "updated": time.time()}
            self._save("loadouts.json", self.loadouts)
            return self.loadouts[lid], None

    def get_fit(self, ship):
        with self.lock:
            f = self.fits.get(str(ship), {})
            return {"ship": ship, "fitted": f.get("fitted", {}), "plan": f.get("plan", {})}

    def save_fit(self, body):
        """What the player says is fitted to a ship, and what they plan to swap. Slot key -> item class."""
        ship, clean = str(body.get("ship", "")), {}
        if not CLASS_RE.match(ship):
            return None, "need a ship"
        for part in ("fitted", "plan"):
            src = body.get(part)
            if not isinstance(src, dict) or len(src) > 200:
                return None, "need fitted and plan"
            for k, v in src.items():
                if not re.match(r"^[A-Za-z0-9_.\-]{1,160}$", str(k)) or not CLASS_RE.match(str(v)):
                    return None, "bad slot or part"
            clean[part] = {str(k): str(v) for k, v in src.items()}
        with self.lock:
            if clean["fitted"] or clean["plan"]:
                self.fits[ship] = {**clean, "updated": time.time()}
            else:
                self.fits.pop(ship, None)
            self._save("fitted.json", self.fits)
        return {"ok": True}, None

    def delete_loadout(self, lid):
        with self.lock:
            ok = self.loadouts.pop(str(lid), None) is not None
            if ok:
                self._save("loadouts.json", self.loadouts)
            return ok
