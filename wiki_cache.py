"""Polite local cache for ship data from the Star Citizen Wiki API (api.star-citizen.wiki).

Rules this module follows so we hit the API as little as possible:
  * Nothing is fetched until a ship is actually seen in telemetry.
  * The first successful fetch of a ship is stored on disk and used from then on.
  * Freshness checks are conditional requests (If-Modified-Since); the API answers 304 with an empty body.
  * A tiny version probe (/game-versions/default, ~200 bytes) runs at most every VERSION_CHECK_S, and only
    while ships are being looked at. A new default version makes cached ships "due" for one conditional check.
  * Hard limits: >= MIN_GAP_S between requests, <= HOURLY_CAP requests per hour, Retry-After honoured on 429,
    exponential backoff on errors, unknown ships remembered as missing for NEGATIVE_S.
  * Never blocks the dashboard: lookups are served from disk; a single background worker does the network.
Data is unofficial and community-maintained: credit api.star-citizen.wiki wherever it is shown.
"""
import json
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path

BASE = "https://api.star-citizen.wiki/api"
USER_AGENT = "sc-telemetry-collector/0.1 (personal local tool; caches responses on disk)"
CLASS_RE = re.compile(r"^[A-Za-z0-9_]{1,80}$")

MIN_GAP_S = 3.0
HOURLY_CAP = 60
VERSION_CHECK_S = 6 * 3600
REVALIDATE_S = 24 * 3600
NEGATIVE_S = 24 * 3600
ITEMS_TTL_S = 7 * 24 * 3600
ITEM_PAGE = 100
COMPONENT_TYPES = ("Shield", "PowerPlant", "Cooler", "QuantumDrive", "Radar")
# personal gear: fetched whole (all sizes), only when that shop category is opened
FPS_TYPES = ("WeaponPersonal", "Char_Armor_Helmet", "Char_Armor_Torso", "Char_Armor_Arms", "Char_Armor_Legs",
             "Char_Armor_Backpack", "Char_Armor_Undersuit")
CATALOGUE_KINDS = ("WeaponGun",) + COMPONENT_TYPES + FPS_TYPES
MANUAL_COOLDOWN_S = 600
HTTP_TIMEOUT = 20

INTERESTING = ("PowerPlant", "Cooler", "Shield", "QuantumDrive", "WeaponGun", "WeaponDefensive", "MainThruster",
               "ManneuverThruster", "Radar", "FuelTank", "QuantumFuelTank", "Turret", "MissileRack")


def dig(d, *keys, default=None):
    for k in keys:
        if not isinstance(d, dict) or d.get(k) is None:
            return default
        d = d[k]
    return d


class WikiCache:
    def __init__(self, root, game_dir=None, emit=None):
        self.root = Path(root)
        (self.root / "vehicles").mkdir(parents=True, exist_ok=True)
        (self.root / "items").mkdir(parents=True, exist_ok=True)
        self.emit = emit or (lambda *a, **k: None)
        self.game_dir = Path(game_dir) if game_dir else None
        self.lock = threading.Lock()
        self.q = queue.Queue()
        self.pending = set()
        self.current = None
        self.last_demand = 0.0
        self.paused_until = 0.0
        self.fail = 0
        self.last_req = 0.0
        self.req_times = deque()
        self.total_requests = 0
        self.last_error = None
        self._ver_at, self._ver = 0, None
        self.meta = self._read(self.root / "meta.json") or {}
        self.last_manual = {}
        threading.Thread(target=self._run, daemon=True, name="wiki-worker").start()

    # ------------------------------------------------------------------ disk
    @staticmethod
    def _read(path):
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    @staticmethod
    def _write(path, obj):
        tmp = Path(str(path) + ".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)

    def _rec_path(self, cls):
        return self.root / "vehicles" / f"{cls}.json"

    def load(self, cls):
        return self._read(self._rec_path(cls)) if CLASS_RE.match(cls or "") else None

    # ------------------------------------------------------------------ demand
    def default_code(self):
        return dig(self.meta, "default", "code")

    def _version_due(self, now):
        return now - dig(self.meta, "default", "checked_at", default=0) > VERSION_CHECK_S

    def _needs_work(self, cls, rec, now):
        if rec is None:
            return True
        if rec.get("missing"):
            return now - rec.get("checked_at", 0) > NEGATIVE_S
        if self._version_due(now):
            return True
        if now - rec.get("validated_at", 0) > REVALIDATE_S:
            return True
        code = self.default_code()
        return bool(code) and rec.get("validated_against") != code

    def want(self, cls):
        """Called often and cheaply (no network): note demand and queue work only if something is due."""
        if not CLASS_RE.match(cls or ""):
            return
        now = time.time()
        self.current = cls
        self.last_demand = now
        if now < self.paused_until or cls in self.pending:
            return
        if self._needs_work(cls, self.load(cls), now):
            self.pending.add(cls)
            self.q.put((cls, False))

    def ensure(self, cls):
        """Like want(), but for a ship we are NOT in (hangar / planner): fetch once if missing, no revalidation, no demand note."""
        if not CLASS_RE.match(cls or "") or cls in self.pending or time.time() < self.paused_until:
            return
        if self.load(cls) is None:
            self.pending.add(cls)
            self.q.put((cls, False))

    # ------------------------------------------------------------------ weapon catalogue (per size, fetched on demand)
    def _items_path(self, size, kind="WeaponGun"):
        return self.root / "items" / f"{kind}_s{int(size)}.json"

    @staticmethod
    def _slim_weapon(it):
        vw = it.get("vehicle_weapon") or {}
        dmg = vw.get("damage") or {}
        modes = vw.get("modes") or []
        types = [k for k, v in (dig(dmg, "dps") or {}).items() if v]
        prices = [(p.get("price_buy"), p.get("terminal_name")) for p in dig(it, "uex_prices", "purchase", default=[]) if p.get("price_buy")]
        prices.sort(key=lambda x: x[0])
        return {
            "uuid": it.get("uuid"), "name": it.get("name"), "class_name": it.get("class_name"), "size": it.get("size"),
            "grade": it.get("grade"), "mass": it.get("mass"), "maker": dig(it, "manufacturer", "name"),
            "kind": vw.get("type"), "rpm": vw.get("rpm"), "range": vw.get("range"),
            "dps": dmg.get("burst") or (modes[0].get("damage_per_second") if modes else None),
            "sustained": dmg.get("sustained_60s"), "alpha": dmg.get("alpha_total") or vw.get("damage_per_shot"),
            "pellets": (modes[0].get("pellets_per_shot") if modes else None) or 1,  # alpha is all pellets together
            "dmg_types": types, "ammo": vw.get("capacity") or None, "speed": dig(vw, "ammunition", "speed"),
            "base": it.get("is_base_variant"),
            "price": prices[0][0] if prices else None, "sold_at": [p[1] for p in prices[:3]],
        }

    @staticmethod
    def _slim_fps(it):
        """The handful of properties worth a table column for personal weapons and armour."""
        out = {"name": it.get("name"), "class_name": it.get("class_name"), "size": it.get("size"), "mass": it.get("mass"),
               "maker": dig(it, "manufacturer", "name"), "sub": it.get("sub_type_label")}
        pw = it.get("personal_weapon")
        if pw:
            out.update({"dclass": pw.get("class"), "wtype": pw.get("type"), "dps": dig(pw, "damage", "dps_total"),
                        "alpha": dig(pw, "damage", "alpha_total"), "rpm": pw.get("rpm"), "range": pw.get("effective_range"),
                        "mag": pw.get("magazine_size")})
        ar = it.get("suit_armor") or it.get("clothing")
        if ar:
            phys = dig(ar, "damage_resistance", "physical", "multiplier")
            out.update({"reduce": None if phys is None else round((1 - phys) * 100),
                        "tmin": dig(it, "temperature_resistance", "min"), "tmax": dig(it, "temperature_resistance", "max"),
                        "rad": dig(it, "radiation_resistance", "maximum_radiation_capacity"),
                        "store": dig(it, "inventory", "scu_converted") or dig(it, "resource_container", "capacity", "value")})
        return out

    @staticmethod
    def _power_draw(it):
        """Power segments consumed (shield/cooler/QD/radar) from the item's resource network, Online state."""
        for st in dig(it, "resource_network", "states", default=[]) or []:
            if (st.get("name") or "").lower() != "online":
                continue
            tot = 0
            for dl in st.get("deltas") or []:
                if dl.get("resource") == "Power" and dl.get("type") in ("Consumption", "Conversion") and dl.get("rate"):
                    tot += dl["rate"]
            return tot or None
        return None

    @classmethod
    def _slim_component(cls, kind, it):
        prices = [(p.get("price_buy"), p.get("terminal_name")) for p in dig(it, "uex_prices", "purchase", default=[]) if p.get("price_buy")]
        prices.sort(key=lambda x: x[0])
        base = {"uuid": it.get("uuid"), "name": it.get("name"), "class_name": it.get("class_name"), "size": it.get("size"),
                "grade": it.get("grade"), "class": it.get("class"), "mass": it.get("mass"), "maker": dig(it, "manufacturer", "name"),
                "kind": kind, "power": cls._power_draw(it), "em": dig(it, "emission", "em_max"), "ir": dig(it, "emission", "ir"),
                "price": prices[0][0] if prices else None, "sold_at": [p[1] for p in prices[:3]], "base": it.get("is_base_variant")}
        st = {}
        if kind == "Shield":
            sh = it.get("shield") or {}
            st = {"hp": sh.get("max_health"), "regen": sh.get("regen_rate"), "delay": dig(sh, "regen_delay", "downed"),
                  "dmg_delay": dig(sh, "regen_delay", "damage"), "abs_phys": dig(sh, "absorption", "physical", "max")}
        elif kind == "PowerPlant":
            pp = it.get("power_plant") or {}
            st = {"segs": pp.get("power_segment_generation")}
        elif kind == "Cooler":
            st = {"segs": dig(it, "cooler", "coolant_segment_generation")}
        elif kind == "QuantumDrive":
            q = it.get("quantum_drive") or {}
            sj = q.get("standard_jump") or {}
            st = {"speed": (sj.get("drive_speed") or 0) / 1e6 or None, "spool": sj.get("spool_up_time"), "cooldown": sj.get("cooldown_time"),
                  "fuel_gm": q.get("fuel_consumption_scu_per_gm"), "disconnect": q.get("disconnect_range")}
        elif kind == "Radar":
            r = it.get("radar") or {}
            sn = r.get("sensitivity") or {}
            st = {"ir": sn.get("infrared"), "em": sn.get("electromagnetic"), "cs": sn.get("cross_section"), "cooldown": r.get("cooldown"),
                  "aim": dig(r, "aim_assist", "distance_max_assignment"), "aim_min": dig(r, "aim_assist", "distance_min_assignment"),
                  "aim_buf": dig(r, "aim_assist", "outside_range_buffer_distance"), "ground": dig(r, "ground_vehicle_sensitivity", "infrared"),
                  "hp": dig(it, "durability", "health"), "dist": dig(it, "distortion", "max"),
                  "pmin": dig(it, "resource_network", "usage", "power", "min"), "em_min": dig(it, "emission", "em_min")}
        base["s"] = st
        base["details"] = cls._details(kind, it, st, base)
        return base

    @staticmethod
    def _details(kind, it, st, b):
        """Human-readable [label, value] rows for the expanded view."""
        def n(v, d=0, unit=""):
            return None if v is None else (f"{v:,.{d}f}" + unit)
        rows = [("Manufacturer", b["maker"]), ("Size", f"S{b['size']}" if b["size"] is not None else None), ("Grade", b["grade"]),
                ("Class", b["class"]), ("Mass", n(b["mass"], 0, " kg"))]
        if kind == "Shield":
            sh = it.get("shield") or {}
            rows += [("Shield HP", n(st["hp"])), ("Regen", n(st["regen"], 0, " /s")), ("Regen delay (after down)", n(st["delay"], 1, " s")),
                     ("Regen delay (after damage)", n(st["dmg_delay"], 1, " s")), ("Physical absorption (max)", n((st["abs_phys"] or 0) * 100, 0, "%") if st["abs_phys"] is not None else None),
                     ("Energy absorption (max)", n((dig(sh, "absorption", "energy", "max") or 0) * 100, 0, "%") if dig(sh, "absorption", "energy", "max") is not None else None),
                     ("Distortion absorption (max)", n((dig(sh, "absorption", "distortion", "max") or 0) * 100, 0, "%") if dig(sh, "absorption", "distortion", "max") is not None else None)]
        elif kind == "PowerPlant":
            rows += [("Power segments generated", n(st["segs"]))]
        elif kind == "Cooler":
            rows += [("Cooling segments generated", n(st["segs"]))]
        elif kind == "QuantumDrive":
            rows += [("Drive speed", n(st["speed"], 1, " Mm/s")), ("Spool-up", n(st["spool"], 1, " s")), ("Cooldown", n(st["cooldown"], 1, " s")),
                     ("Fuel use", n((st["fuel_gm"] or 0) * 1000, 3, " per Tm") if st["fuel_gm"] is not None else None),
                     ("Disconnect range", n((st["disconnect"] or 0) / 1000, 1, " km") if st["disconnect"] is not None else None)]
        elif kind == "Radar":
            rows += [("Aim assist range", n(st["aim"], 0, " m")), ("Aim assist, minimum figure", n(st["aim_min"], 0, " m")),
                     ("Aim assist buffer", n(st["aim_buf"], 0, " m")), ("Health", n(st["hp"])), ("Distortion tolerance", n(st["dist"])),
                     ("Least power it runs on", n(st["pmin"], 0, " segments")), ("EM signature at least power", n(st["em_min"])),
                     ("Sensitivity to ground vehicles", n(st["ground"], 2)), ("IR sensitivity", n(st["ir"], 2)), ("EM sensitivity", n(st["em"], 2)), ("Cross-section sensitivity", n(st["cs"], 2)), ("Cooldown", n(st["cooldown"], 1, " s"))]
        rows += [("Power draw", n(b["power"], 0, " segments")), ("EM signature", n(b["em"])), ("IR signature", n(b["ir"])),
                 ("Lowest price", n(b["price"], 0, " aUEC")), ("Sold at", ", ".join(b["sold_at"]) or None)]
        return [[k, v] for k, v in rows if v not in (None, "", "0")]

    def catalogue(self, kind, size):
        """Catalogue of one item kind at one size (weapons or core components). Served from disk; queues a fetch when due."""
        if kind not in CATALOGUE_KINDS:
            return {"state": "none", "items": []}
        try:
            size = int(size)
        except (TypeError, ValueError):
            return {"state": "none", "items": []}
        fps = kind in FPS_TYPES
        if fps:
            size = 0  # one list per type, every size
        key = f"items:{kind}:{size}"
        rec = self._read(self._items_path(size, kind))
        now = time.time()
        stale = rec is not None and (now - rec.get("fetched_at", 0) > ITEMS_TTL_S or self._outdated(rec) or (kind in COMPONENT_TYPES and rec.get("v") != 2)
                                     or (kind == "Radar" and any("aim" not in (i.get("s") or {}) for i in rec.get("items", [])))
                                     or (kind == "WeaponGun" and any("pellets" not in i for i in rec.get("items", []))))
        if (rec is None or stale) and key not in self.pending and now >= self.paused_until and (fps or 1 <= size <= 12):
            self.pending.add(key)
            self.q.put((key, False))
        if rec is None:
            return {"state": "fetching" if key in self.pending else "paused", "items": []}
        return {"state": "ok", "fetched_at": rec.get("fetched_at"), "items": rec.get("items", [])}

    def weapons(self, size):
        """Catalogue of ship guns of one size. Served from disk; queues a fetch when missing or older than a week."""
        try:
            size = int(size)
        except (TypeError, ValueError):
            return {"state": "none", "items": []}
        return self.catalogue("WeaponGun", size)

    def _fetch_items(self, kind, size):
        out, page, last = [], 1, 1
        inc = "&include=vehicle_weapon,ammunition" if kind == "WeaponGun" else ""
        fps = kind in FPS_TYPES
        by_size = "" if fps else f"&filter[size]={size}"
        while page <= last and page <= (8 if fps else 5):
            status, headers, body = self._http(
                f"/items?filter[type]={kind}{by_size}{inc}&page[size]={ITEM_PAGE}&page[number]={page}")
            if status != 200:
                if status != "capped":
                    self._backoff(status, headers)
                return
            try:
                j = json.loads(body)
            except ValueError:
                self.last_error = "unreadable items response"
                return
            slim = self._slim_weapon if kind == "WeaponGun" else self._slim_fps if fps else (lambda it, k=kind: self._slim_component(k, it))
            out += [slim(it) for it in j.get("data", [])]
            last = dig(j, "meta", "last_page", default=1) or 1
            page += 1
        self._write(self._items_path(size, kind), {"kind": kind, "v": 2, "size": size, "fetched_at": time.time(), "version": self.default_code(), "items": out})
        self.fail = 0

    def targets(self):
        """Armour figures of every ship and vehicle, to compare gun damage with. One small list, refreshed weekly."""
        rec, now = self._read(self.root / "targets.json"), time.time()
        if (rec is None or now - rec.get("fetched_at", 0) > ITEMS_TTL_S or self._outdated(rec)) and "targets" not in self.pending and now >= self.paused_until:
            self.pending.add("targets")
            self.q.put(("targets", False))
        if rec is None:
            return {"state": "fetching" if "targets" in self.pending else "paused", "ships": []}
        return {"state": "ok", "fetched_at": rec.get("fetched_at"), "ships": rec.get("ships", [])}

    def _fetch_targets(self):
        best, page, last = {}, 1, 1
        while page <= last and page <= 12:
            status, headers, body = self._http(f"/vehicles?page[size]={ITEM_PAGE}&page[number]={page}")
            if status != 200:
                if status != "capped":
                    self._backoff(status, headers)
                return
            try:
                j = json.loads(body)
            except ValueError:
                self.last_error = "unreadable ship list"
                return
            for d in j.get("data", []):
                ar = d.get("armor") or {}
                df = {k: v for k, v in (ar.get("deflection") or {}).items() if k in ("physical", "energy") and v}
                cls, name = d.get("class_name") or "", d.get("name")
                if not df or not name or not CLASS_RE.match(cls) or max(df.values()) >= 1e6:  # showroom copies are indestructible
                    continue
                row = {"class_name": cls, "name": name, "full": d.get("game_name") or name, "size": d.get("size_class"), "deflect": df,
                       "armor_hp": ar.get("health"), "shield_hp": d.get("shield_hp"), "hull_hp": d.get("health")}
                if name not in best or len(cls) < len(best[name]["class_name"]):  # variants share a name: keep the plain one
                    best[name] = row
            last = dig(j, "meta", "last_page", default=1) or 1
            page += 1
        self._write(self.root / "targets.json", {"fetched_at": time.time(), "version": self.default_code(), "ships": sorted(best.values(), key=lambda r: r["name"])})
        self.fail = 0

    def refresh(self, cls):
        """Manual re-check (conditional request). Returns (ok, message)."""
        if not CLASS_RE.match(cls or ""):
            return False, "bad class name"
        now = time.time()
        if now - self.last_manual.get(cls, 0) < MANUAL_COOLDOWN_S:
            return False, f"already re-checked in the last {MANUAL_COOLDOWN_S // 60} minutes"
        self.last_manual[cls] = now
        if cls not in self.pending:
            self.pending.add(cls)
            self.q.put((cls, True))
        return True, "queued"

    # ------------------------------------------------------------------ network
    def _throttle(self):
        """Block (in the worker only) until a request is allowed. Returns False if the hourly cap is hit."""
        now = time.time()
        while self.req_times and now - self.req_times[0] > 3600:
            self.req_times.popleft()
        if len(self.req_times) >= HOURLY_CAP:
            self.paused_until = self.req_times[0] + 3600
            return False
        wait = self.last_req + MIN_GAP_S - now
        if wait > 0:
            time.sleep(wait)
        return True

    def _http(self, path, ims=None):
        if not self._throttle():
            return "capped", {}, None
        req = urllib.request.Request(BASE + path, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        if ims:
            req.add_header("If-Modified-Since", ims)
        self.last_req = time.time()
        self.req_times.append(self.last_req)
        self.total_requests += 1
        try:
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
                body = r.read()
                status, headers = r.status, dict(r.headers)
        except urllib.error.HTTPError as e:
            status, headers, body = e.code, dict(e.headers or {}), None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            self.emit("wiki", path=path, status="NETWORK_ERROR", detail=str(e)[:120])
            return "error", {}, None
        self.emit("wiki", path=path, status=status, bytes=len(body) if body else 0, conditional=bool(ims))
        return status, headers, body

    def _backoff(self, status, headers):
        if status == 429:
            try:
                delay = max(30, int(headers.get("Retry-After", 120)))
            except ValueError:
                delay = 120
        else:
            self.fail += 1
            delay = min(60 * 2 ** self.fail, 1800)
        self.paused_until = time.time() + delay
        self.last_error = f"HTTP {status}; paused {int(delay)}s"

    def _check_version(self):
        d = self.meta.get("default") or {}
        status, headers, body = self._http("/game-versions/default", ims=d.get("last_modified"))
        now = time.time()
        if status == 304:
            d["checked_at"] = now
        elif status == 200:
            try:
                code = json.loads(body)["data"]["code"]
            except (ValueError, KeyError, TypeError):
                self.last_error = "unreadable version response"
                return False
            d = {"code": code, "last_modified": headers.get("Last-Modified") or headers.get("last-modified"), "checked_at": now}
            self.fail = 0
        else:
            if status != "capped":
                self._backoff(status, headers)
            return False
        self.meta["default"] = d
        self._write(self.root / "meta.json", self.meta)
        return True

    def _fetch_ship(self, cls, rec, force):
        now = time.time()
        ims = rec.get("last_modified") if rec and not rec.get("missing") else None
        status, headers, body = self._http(f"/vehicles/{cls}?include=hardpoints", ims=ims)
        if status == 304 and rec:
            rec["validated_at"] = now
            rec["validated_against"] = self.default_code()
            self._write(self._rec_path(cls), rec)
            self.fail = 0
        elif status == 200:
            try:
                data = json.loads(body)
                data = data.get("data", data)
            except ValueError:
                self.last_error = "unreadable ship response"
                return
            self._write(self._rec_path(cls), {
                "class_name": cls, "fetched_at": now, "validated_at": now, "validated_against": self.default_code(),
                "last_modified": headers.get("Last-Modified") or headers.get("last-modified"),
                "version": data.get("version"), "data": data})
            self.fail = 0
        elif status == 404:
            self._write(self._rec_path(cls), {"class_name": cls, "missing": True, "checked_at": now})
        elif status != "capped":
            self._backoff(status, headers)

    def _run(self):
        while True:
            try:
                cls, force = self.q.get(timeout=300)
            except queue.Empty:
                # Idle wake-up: only probe the version if a ship was looked at recently.
                if time.time() - self.last_demand < 24 * 3600 and self._version_due(time.time()) and time.time() >= self.paused_until:
                    self._check_version()
                continue
            try:
                if time.time() < self.paused_until:
                    continue
                if cls == "targets":
                    self._fetch_targets()
                    continue
                if cls.startswith("items:"):
                    _, kind, size = cls.split(":")
                    if kind in CATALOGUE_KINDS:
                        self._fetch_items(kind, int(size))
                    continue
                if self._version_due(time.time()) or not self.default_code():
                    self._check_version()
                rec = self.load(cls)
                if force or self._needs_work(cls, rec, time.time()):
                    self._fetch_ship(cls, rec, force)
            except Exception as e:  # noqa: BLE001
                self.last_error = repr(e)[:160]
            finally:
                self.pending.discard(cls)

    # ------------------------------------------------------------------ views
    def game_build(self):
        if not self.game_dir:
            return None
        m = self._read(self.game_dir / "build_manifest.id")
        branch = re.search(r"(\d+\.\d+\.\d+)", str(dig(m, "Data", "Branch") or ""))  # "sc-alpha-5.0.0"; Version has no patch number
        return branch.group(1) if branch else dig(m, "Data", "Version")

    def _outdated(self, rec):
        """A saved list made from another game version than the wiki serves now."""
        code = self.default_code()
        return bool(code and rec.get("version") and rec["version"] != code)

    @staticmethod
    def _patch_no(text):
        m = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
        return tuple(int(x or 0) for x in m.groups()) if m else None

    def status(self):
        now = time.time()
        build, code = self.game_build(), self.default_code()
        game, data = self._patch_no(build), self._patch_no(code)
        if game and data and game[2] >= 100:  # no branch name in the manifest: the third number is a build counter
            game, data = game[:2], data[:2]
        mismatch = game != data if game and data else None
        return {
            "dataset_version": code, "game_build": build, "version_mismatch": mismatch, "data_behind": game > data if mismatch else False,
            "version_checked_at": dig(self.meta, "default", "checked_at"),
            "requests_total": self.total_requests, "requests_last_hour": sum(1 for t in self.req_times if now - t < 3600),
            "paused_for_s": max(0, int(self.paused_until - now)), "last_error": self.last_error,
            "limits": {"min_gap_s": MIN_GAP_S, "hourly_cap": HOURLY_CAP, "version_check_h": VERSION_CHECK_S // 3600,
                       "revalidate_h": REVALIDATE_S // 3600},
        }

    def versions(self):
        """Which game version the figures describe and which one is installed (re-read at most once a minute)."""
        now = time.time()
        if now - self._ver_at > 60:
            st = self.status()
            self._ver_at, self._ver = now, {"wiki": self._short(st["dataset_version"]), "game": self._short(st["game_build"]),
                                            "mismatch": bool(st["version_mismatch"]), "behind": st["data_behind"]}
        return self._ver

    @staticmethod
    def _short(text):
        return re.split(r"-", text or "")[0] or None

    def cached_ships(self):
        out = []
        for f in sorted((self.root / "vehicles").glob("*.json")):
            rec = self._read(f)
            if rec and not rec.get("missing"):
                d = rec.get("data") or {}
                out.append({"class_name": rec.get("class_name") or f.stem, "name": d.get("game_name") or d.get("name"),
                            "maker": dig(d, "manufacturer", "name") if isinstance(d.get("manufacturer"), dict) else d.get("manufacturer")})
        return out

    def planner(self, cls):
        """Weapon hardpoints of a ship (from its cached wiki record) for the loadout planner."""
        if not CLASS_RE.match(cls or ""):
            return {"state": "none"}
        rec = self.load(cls)
        if rec is None:
            self.ensure(cls)
            return {"state": "fetching", "class_name": cls}
        if rec.get("missing"):
            return {"state": "missing", "class_name": cls}
        d = rec["data"]
        spots, sizes = [], set()

        def walk(ports, anc):
            for p in ports or []:
                if p.get("type") == "WeaponGun":
                    it = p.get("equipped_item") or {}
                    sz = p.get("sizes") or {}
                    mount = next((a for a in reversed(anc) if a.get("type") == "Turret"), None)
                    top = anc[0] if anc else p
                    spots.append({
                        "port_id": p.get("port_id"), "label": (mount or p).get("port_display_name") or p.get("port_display_name"),
                        "group": top.get("port_display_name"), "min": sz.get("min"), "max": sz.get("max"),
                        "editable": bool(p.get("editable")), "mount": (mount or {}).get("sub_type"),
                        "stock": it.get("class_name"), "stock_name": it.get("name")})
                    if p.get("editable") and sz.get("max"):
                        sizes.update(range(int(sz.get("min") or sz["max"]), int(sz["max"]) + 1))
                walk(p.get("ports"), anc + [p])

        comps, csizes = [], {}

        def walk_c(ports):
            for p in ports or []:
                if p.get("type") in COMPONENT_TYPES:
                    it = p.get("equipped_item") or {}
                    sz = p.get("sizes") or {}
                    comps.append({"port_id": p.get("port_id"), "label": p.get("port_display_name") or p.get("name"), "type": p["type"],
                                  "min": sz.get("min"), "max": sz.get("max"), "editable": bool(p.get("editable")),
                                  "stock": it.get("class_name"), "stock_name": it.get("name")})
                    if p.get("editable") and sz.get("max"):
                        csizes.setdefault(p["type"], set()).update(range(int(sz.get("min") or sz["max"]), int(sz["max"]) + 1))
                walk_c(p.get("ports"))

        walk(d.get("ports"), [])
        walk_c(d.get("ports"))
        w = d.get("weaponry") or {}
        return {"state": "ok", "class_name": cls, "name": d.get("game_name") or d.get("name"),
                "version": rec.get("version"), "spots": spots, "sizes": sorted(sizes),
                "components": comps, "armor": self._armor(d), "comp_sizes": {k: sorted(v) for k, v in csizes.items()},
                "stock_totals": {"pilot_dps": w.get("pilot_dps"), "pilot_alpha": w.get("pilot_alpha"),
                                 "pilot_sustained": w.get("pilot_sustained_dps"), "turret_dps": w.get("turret_dps")}}

    @staticmethod
    def _armor(d):
        """Hull/armour/shield resistances from the wiki ship record. Damage multipliers are the fraction of damage that gets through (1 = full)."""
        ar = d.get("armor") or {}
        if not ar:
            return None
        dm, sm = ar.get("damage_multipliers") or {}, ar.get("signal_multipliers") or {}
        sr = dig(d, "shield", "resistance") or {}
        keys = ("physical", "energy", "distortion", "thermal", "biochemical", "stun")
        df = ar.get("deflection") or {}
        return {"armor_hp": ar.get("health"), "hull_hp": d.get("health"),
                "deflect": {k: df.get(k) for k in ("physical", "energy") if df.get(k)},
                "takes": {k: dm.get(k) for k in keys if dm.get(k) is not None},
                "signal": {"ir": sm.get("infrared"), "em": sm.get("electromagnetic"), "cs": sm.get("cross_section")},
                "shield_blocks": {k: [sr[k].get("minimum"), sr[k].get("maximum")] for k in keys if isinstance(sr.get(k), dict)}}

    def specs(self, cls):
        cls = cls or self.current
        out = {"class_name": cls, "wiki": self.status(), "attribution": "Ship data: api.star-citizen.wiki (unofficial, community-maintained)"}
        if not cls or not CLASS_RE.match(cls):
            return {**out, "state": "none"}
        rec = self.load(cls)
        if rec is None:
            return {**out, "state": "fetching" if cls in self.pending or time.time() >= self.paused_until else "paused"}
        if rec.get("missing"):
            return {**out, "state": "missing", "checked_at": rec.get("checked_at")}
        d = rec["data"]
        sp = d.get("speed") or {}
        ports = {}
        for p in d.get("ports") or []:
            it = p.get("equipped_item")
            if not it or p.get("type") not in INTERESTING:
                continue
            nm = it.get("name") or ""
            nm = it.get("class_name") if (not nm or "PLACEHOLDER" in nm) else nm
            key = (p["type"], nm, it.get("size"), it.get("grade"))
            ports[key] = ports.get(key, 0) + 1
        return {**out, "state": "ok", "fetched_at": rec.get("fetched_at"), "validated_at": rec.get("validated_at"),
                "version": rec.get("version"), "name": d.get("game_name") or d.get("name"),
                "manufacturer": dig(d, "manufacturer", "name") if isinstance(d.get("manufacturer"), dict) else d.get("manufacturer"),
                "role": d.get("role"), "career": d.get("career"),
                "stats": {
                    "mass_total": d.get("mass_total"), "mass_hull": d.get("mass_hull"), "health": d.get("health"),
                    "shield_hp": dig(d, "shield", "hp"), "armor_hp": dig(d, "armor", "health"),
                    "speed_scm": sp.get("scm"), "speed_max": sp.get("max"), "speed_boost_forward": sp.get("boost_forward"),
                    "zero_to_scm": sp.get("zero_to_scm"), "zero_to_max": sp.get("zero_to_max"),
                    "pitch": dig(d, "agility", "pitch"), "yaw": dig(d, "agility", "yaw"), "roll": dig(d, "agility", "roll"),
                    "ab_capacitor": dig(d, "afterburner", "capacitor"), "ab_regen_time": dig(d, "afterburner", "regen_time"),
                    "fuel_capacity": dig(d, "fuel", "capacity"), "quantum_fuel_capacity": dig(d, "quantum", "quantum_fuel_capacity"),
                    "cargo_capacity": d.get("cargo_capacity"), "crew_min": dig(d, "crew", "min"), "crew_max": dig(d, "crew", "max"),
                    "sig_ir": dig(d, "emission", "ir"), "sig_em": dig(d, "emission", "em_max"), "cross_section": d.get("cross_section"),
                    "power_segments": dig(d, "power", "generation_segments"), "cooling_segments": dig(d, "cooling", "generation_segments"),
                },
                "armor": self._armor(d),
                "components": [{"type": k[0], "name": k[1], "size": k[2], "grade": k[3], "count": n}
                               for k, n in sorted(ports.items(), key=lambda kv: (INTERESTING.index(kv[0][0]), str(kv[0][1])))]}
