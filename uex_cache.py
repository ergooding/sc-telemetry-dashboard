"""Polite, locally cached client for the UEX API 2.0 (https://uexcorp.space/api): shop terminals and item prices.

Etiquette (UEX is a community-run service; this is deliberately gentle):
  * UEX documents items_prices_all as hourly data with a 12 h cache TTL, so we refetch at most every 12 h,
    and only while the player is actually at a location (never in the background otherwise).
  * Terminals and categories change with game patches only: refreshed weekly.
  * One worker thread, >= 3 s between requests, hard hourly cap, Retry-After honoured, exponential backoff.
  * Manual refresh has a 30 min cooldown.
  * Needs a free personal token (UEX_TOKEN env var, created on the UEX "My Apps" page). Never logged or stored.
Prices are community reports, not live game data: the UI labels them that way.
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://api.uexcorp.uk/2.0/"
UA = "stardeck-local-collector/0.1 (personal, local, cached)"
MIN_GAP_S = 3
HOURLY_CAP = 20
PRICES_TTL_S = 12 * 3600
STATIC_TTL_S = 7 * 86400
MANUAL_COOLDOWN_S = 1800
MAX_BACKOFF_S = 1800


def norm(s):
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


class UexCache:
    def __init__(self, cache_dir, emit=None, token=None):
        self.dir = Path(cache_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.emit = emit or (lambda *a, **k: None)
        self._token = token if token is not None else os.environ.get("UEX_TOKEN", "").strip()
        self.lock = threading.Lock()
        self.meta = self._load("meta.json", {"fetched": {}})
        self.terminals = self._load("terminals.json", [])
        self.categories = self._load("categories.json", {})
        self.prices = self._load("prices.json", [])
        self._index = None  # lazily built lookup tables
        self.wanted = False
        self.manual_at = 0.0
        self.requests_total = 0
        self.req_times = []
        self.backoff = 0
        self.paused_until = 0.0
        self.last_error = ""
        self.working = False
        self.last_req = 0.0
        self.wake = threading.Event()
        threading.Thread(target=self._worker, daemon=True).start()

    # ------------------------------------------------------------ persistence
    def _load(self, name, default):
        try:
            return json.loads((self.dir / name).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return default

    def _save(self, name, obj):
        tmp = self.dir / (name + ".tmp")
        tmp.write_text(json.dumps(obj), encoding="utf-8")
        tmp.replace(self.dir / name)

    # ------------------------------------------------------------ scheduling
    def set_token(self, token):
        """Change the token at runtime (Settings tab). An empty value removes it. Clears any 403 pause."""
        self._token = (token or "").strip()
        self.paused_until = 0.0
        self.backoff = 0
        self.last_error = ""
        self.wanted = False
        self._index = None

    def test_token(self, candidate=None):
        """One tiny request (game_versions) to check a token. Returns (ok, message). Never logs the token."""
        tok = (candidate or self._token or "").strip()
        if not tok:
            return False, "no token entered"
        if time.time() - getattr(self, "_last_test", 0) < 10:
            return False, "wait a few seconds between tests"
        self._last_test = time.time()
        wait = MIN_GAP_S - (time.time() - self.last_req)
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(BASE + "game_versions", headers={"Authorization": "Bearer " + tok, "Accept": "application/json", "User-Agent": UA})
        self.last_req = time.time()
        self.requests_total += 1
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                obj = json.loads(r.read())
            return (True, "UEX accepted the token") if obj.get("status") == "ok" else (False, "UEX answered: " + str(obj.get("status")))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                return False, "UEX rejected the token. Use the Bearer token from your app, not the account Secret Key."
            return False, f"UEX error (HTTP {e.code})"
        except Exception as e:  # noqa: BLE001
            return False, "could not reach UEX: " + type(e).__name__

    def has_token(self):
        return bool(self._token)

    def _due(self):
        now = time.time()
        f = self.meta.get("fetched", {})
        due = []
        if now - f.get("terminals", 0) > STATIC_TTL_S or not self.terminals:
            due.append("terminals")
        if now - f.get("categories", 0) > STATIC_TTL_S or not self.categories:
            due.append("categories")
        if now - f.get("prices", 0) > PRICES_TTL_S or not self.prices:
            due.append("prices")
        return due

    def want(self):
        """The player is at a location: fetch whatever is stale. Cheap when nothing is due."""
        if not self._token:
            return
        if self._due() and not self.wanted:
            self.wanted = True
            self.wake.set()

    def refresh(self):
        if not self._token:
            return False, "no UEX token configured"
        now = time.time()
        if now - self.manual_at < MANUAL_COOLDOWN_S:
            return False, f"please wait {int((MANUAL_COOLDOWN_S - (now - self.manual_at)) / 60) + 1} min before refreshing again"
        self.manual_at = now
        self.meta.setdefault("fetched", {})["prices"] = 0
        self.wanted = True
        self.wake.set()
        return True, "refresh queued"

    def _budget_ok(self):
        cut = time.time() - 3600
        self.req_times = [t for t in self.req_times if t > cut]
        return len(self.req_times) < HOURLY_CAP

    # ------------------------------------------------------------ http
    def _get(self, resource):
        wait = MIN_GAP_S - (time.time() - self.last_req)
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(BASE + resource, headers={
            "Authorization": "Bearer " + self._token, "Accept": "application/json", "User-Agent": UA})
        self.last_req = time.time()
        self.req_times.append(self.last_req)
        self.requests_total += 1
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
        obj = json.loads(body)
        if obj.get("status") != "ok":
            raise RuntimeError("UEX status: " + str(obj.get("status")))
        self.emit("wiki", source="uex", resource=resource.split("?")[0], bytes=len(body))
        return obj.get("data") or []

    def _worker(self):
        while True:
            self.wake.wait()
            self.wake.clear()
            if not self.wanted:
                continue
            try:
                self._run_due()
            except Exception as e:  # noqa: BLE001
                self.last_error = type(e).__name__ + ": " + str(e)[:160]
            self.working = False

    def _run_due(self):
        for kind in self._due():
            now = time.time()
            if now < self.paused_until:
                return self._retry_later()
            if not self._budget_ok():
                self.last_error = "hourly request cap reached; waiting"
                self.paused_until = now + 600
                return self._retry_later()
            self.working = True
            try:
                if kind == "terminals":
                    self.terminals = self._get("terminals?type=item")
                    self._save("terminals.json", self.terminals)
                elif kind == "categories":
                    cats = self._get("categories?type=item")
                    self.categories = {str(c["id"]): (c.get("section") or "") + " / " + (c.get("name") or "") for c in cats}
                    self._save("categories.json", self.categories)
                else:
                    rows = self._get("items_prices_all")
                    self.prices = [{k: r.get(k) for k in ("id_item", "id_terminal", "id_category", "price_buy", "price_sell", "date_modified", "item_name")} for r in rows]
                    self._save("prices.json", self.prices)
                self.meta.setdefault("fetched", {})[kind] = time.time()
                self._save("meta.json", self.meta)
                self._index = None
                self.backoff = 0
                self.last_error = ""
            except urllib.error.HTTPError as e:
                ra = e.headers.get("Retry-After") if e.headers else None
                if e.code in (401, 403):
                    self.last_error = f"UEX rejected the token (HTTP {e.code})"
                    self.paused_until = time.time() + 3600
                else:
                    self.backoff = min(MAX_BACKOFF_S, max(60, self.backoff * 2 or 60))
                    self.paused_until = time.time() + (int(ra) if ra and ra.isdigit() else self.backoff)
                    self.last_error = f"HTTP {e.code}"
                return self._retry_later()
            except Exception as e:  # noqa: BLE001
                self.backoff = min(MAX_BACKOFF_S, max(60, self.backoff * 2 or 60))
                self.paused_until = time.time() + self.backoff
                self.last_error = type(e).__name__
                return self._retry_later()
        self.wanted = False

    def _retry_later(self):
        # leave wanted=True; a timer re-wakes the worker once the pause is over
        delay = max(5, self.paused_until - time.time())
        threading.Timer(delay, self.wake.set).start()

    # ------------------------------------------------------------ lookup
    def _idx(self):
        if self._index is None:
            by_term = {}
            for p in self.prices:
                by_term.setdefault(p["id_terminal"], []).append(p)
            self._index = {"by_term": by_term, "terms": {t["id"]: t for t in self.terminals}}
        return self._index

    @staticmethod
    def _place(t):
        return t.get("space_station_name") or t.get("outpost_name") or t.get("city_name") or t.get("poi_name") or ""

    def places(self):
        """Every place that has at least one terminal with item prices (for the manual picker)."""
        ix = self._idx()
        out = {}
        for tid in ix["by_term"]:
            t = ix["terms"].get(tid)
            if t and self._place(t):
                out[self._place(t)] = out.get(self._place(t), 0) + 1
        return sorted(out)

    def tree(self):
        """Flat list of {system, body, place, shops, items} for every place with item prices; the page builds the cascade from it."""
        ix = self._idx()
        out = {}
        for tid, rows in ix["by_term"].items():
            t = ix["terms"].get(tid)
            pl = t and self._place(t)
            if not pl:
                continue
            e = out.setdefault(pl, {"system": t.get("star_system_name") or "?", "body": t.get("moon_name") or t.get("planet_name") or t.get("orbit_name") or "Other",
                                    "place": pl, "shops": 0, "items": 0})
            e["shops"] += 1
            e["items"] += len(rows)
        return sorted(out.values(), key=lambda e: (e["system"], e["body"], e["place"]))

    def match(self, hierarchy):
        """hierarchy: display names, outermost first (system, body, ..., place). Returns the UEX place name or None."""
        places = self.places()
        keys = {norm(p): p for p in places}
        sysn = norm(hierarchy[0]).replace("system", "") if hierarchy else ""
        for name in reversed(hierarchy[1:] or hierarchy):
            n = norm(name)
            if len(n) < 4:
                continue
            # UEX place names carry the system, e.g. "Stanton Gateway (Nyx)": prefer the system we are in
            cands = [p for k, p in keys.items() if k == n or k.startswith(n) or (len(k) >= 5 and k in n)]
            if not cands:
                cands = [p for k, p in keys.items() if len(n) >= 5 and n in k]
            if cands:
                same = [p for p in cands if sysn and sysn in norm(p)]
                return (same or cands)[0]
        return None

    def shops(self, place):
        ix = self._idx()
        shops = []
        for tid, rows in ix["by_term"].items():
            t = ix["terms"].get(tid)
            if not t or self._place(t) != place:
                continue
            items = []
            for r in rows:
                cat = self.categories.get(str(r.get("id_category")), "")
                items.append({"name": r.get("item_name") or "?", "cat": cat.split(" / ")[-1] if cat else "",
                              "section": cat.split(" / ")[0] if cat else "",
                              "buy": r.get("price_buy") or 0, "sell": r.get("price_sell") or 0, "t": r.get("date_modified")})
            items.sort(key=lambda i: (i["section"], i["cat"], i["name"]))
            shops.append({"id": tid, "name": (t.get("fullname") or t.get("name") or t.get("displayname") or str(tid)).split(" - ")[0].strip(),
                          "fps": bool(t.get("is_shop_fps")), "items": items})
        shops.sort(key=lambda s: s["name"])
        return shops

    def find(self, names, limit=200):
        """Where can each named item be bought? Local lookup only (no UEX requests). {name: [offers cheapest first]}."""
        ix = self._idx()
        want = {norm(n): n for n in names if n}
        out = {n: [] for n in want.values()}
        for tid, rows in ix["by_term"].items():
            t = ix["terms"].get(tid)
            pl = t and self._place(t)
            if not pl:
                continue
            for r in rows:
                n = norm(r.get("item_name") or "")
                price = r.get("price_buy") or 0
                if n in want and price > 0:
                    out[want[n]].append({"place": pl, "system": t.get("star_system_name") or "?",
                                         "body": t.get("moon_name") or t.get("planet_name") or t.get("orbit_name") or "",
                                         "shop": (t.get("fullname") or t.get("name") or str(tid)).split(" - ")[0].strip(),
                                         "buy": price, "t": r.get("date_modified")})
        for n in out:
            out[n].sort(key=lambda o: o["buy"])
            out[n] = out[n][:limit]
        return out

    def view(self, hierarchy, place_override=None):
        f = self.meta.get("fetched", {})
        base = {"fetched": f.get("prices"), "requests_total": self.requests_total, "error": self.last_error}
        if not self._token and not self.prices:
            return {**base, "state": "no_token"}
        if not self.prices or not self.terminals:
            st = "paused" if time.time() < self.paused_until else "fetching"
            return {**base, "state": st if self._token else "no_token"}
        place = place_override or self.match(hierarchy)
        out = {**base, "state": "ok", "place": place, "matched": bool(place) and not place_override,
               "tree": self.tree(), "shops": self.shops(place) if place else []}
        if not self._token:
            out["note"] = "cached data only (no UEX token set)"
        return out
