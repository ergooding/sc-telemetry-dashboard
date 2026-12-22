"""Session ledger: what you earned and spent, how long each contract took, and how much quantum fuel each ship burns.

Everything is worked out from the collector's own event logs (data/events-*.jsonl) plus the live events, so it survives
page refreshes and restarts. Replayed demo sessions are skipped. Nothing leaves the machine.
"""
import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path

NEW_SESSION_GAP = 90 * 60  # this long outside the game starts a new session
PAY_WINDOW = 10            # seconds between a contract closing and its payout
MIN_TRIP_M = 5e9           # shorter jumps say too little about fuel use
CD = "actor.state.tracked_contract.details."
Q = "vehicle.state.quantum_travel."
QF = "vehicle.state.flight.instruments.quantum_fuel"
WANTED = {"actor.state.uec_balance", "game.state", "actor.state.seat_name", QF, Q + "state", Q + "remaining_distance_m",
          CD + "contract_id", CD + "title", CD + "giver_name", CD + "objectives_completed", CD + "objectives_total"}
MARKS = [m.encode() for m in ("uec_balance", '"game.state"', "seat_name", "quantum_fuel", "quantum_travel.state",
                              "quantum_travel.remaining", "tracked_contract.details", '"type": "conn"', '"type": "section"')]
SEAT = re.compile(r"^(.+?)(?:_SCItem)?_Seat")


def _ts(ev):
    return datetime.fromisoformat(ev["ts"]).timestamp()


class Ledger:
    def __init__(self):
        self.lock = threading.Lock()
        self.sessions = []
        self.burn = {}      # ship class -> [fuel share per metre, newest last]
        self.live = False
        self.last = 0.0
        self.since = None   # in-game clock running since
        self.contract = None
        self.con_since = None
        self.ship = None
        self.trip = None

    # ------------------------------------------------------------ input
    def load(self, folder, skip=None, days=14):
        """Read the logs of the last days, oldest first. Lines are filtered as bytes, so a 60 MB log takes about a second."""
        cutoff = time.time() - days * 86400
        for p in sorted(Path(folder).glob("events-*.jsonl")):
            if p == skip or p.stat().st_mtime < cutoff:
                continue
            line = b""
            try:
                with open(p, "rb") as fh:
                    for line in fh:
                        if any(m in line for m in MARKS):
                            try:
                                self.feed(json.loads(line))
                            except (ValueError, KeyError):
                                continue
                with self.lock:
                    try:
                        self._stop(_ts(json.loads(line)))
                    except (ValueError, KeyError):
                        self._stop(self.last)
            except OSError:
                continue

    def feed(self, ev):
        kind = ev["type"]
        if kind not in ("conn", "section", "change") or kind == "change" and ev["path"] not in WANTED:
            return
        with self.lock:
            t = _ts(ev)
            if kind == "conn":
                if ev.get("state") == "connected":
                    self.live = True
                else:
                    self._stop(t if self.live else self.last)
                return
            if not self.live:
                return
            self.last = t
            if kind == "section":
                if ev["section"] == "actor" and not ev["present"]:
                    self._clock(t, False)
                elif ev["section"] == "vehicle" and not ev["present"]:
                    self.trip = None
                return
            self._change(ev["path"], ev.get("old"), ev.get("new"), t)

    # ------------------------------------------------------------ bookkeeping
    def _stop(self, t):
        self._clock(t, False)
        self.live, self.trip, self.ship = False, None, None  # the seat may change while nobody is looking

    def _clock(self, t, on):
        """Start or stop the in-game clock, and the current contract's clock with it."""
        if on and self.since is None:
            s = self.sessions[-1] if self.sessions else None
            if s is None or t - s["end"] > NEW_SESSION_GAP:
                self.sessions.append({"start": t, "end": t, "secs": 0.0, "txns": [], "contracts": []})
                self.sessions = self.sessions[-20:]
                self.contract = None
            self.since = t
            if self.contract:
                self.con_since = t
        elif not on and self.since is not None:
            s = self.sessions[-1]
            s["secs"] += max(0, t - self.since)
            s["end"] = t
            self.since = None
            self._con_pause(t)

    def _con_pause(self, t):
        if self.contract and self.con_since is not None:
            self.contract["secs"] += max(0, t - self.con_since)
        self.con_since = None

    def _change(self, path, old, new, t):
        if path == "game.state":
            return self._clock(t, new == "GAME_STATE_IN_GAME")
        if path == "actor.state.seat_name":
            m = SEAT.match(new or "")
            self.ship = m.group(1) if m else None
        if path.startswith("actor.") and self.since is None:
            self._clock(t, True)  # connected while already playing
        if path == "actor.state.uec_balance":
            if old is not None and new is not None and new != old:
                self._money(new - old, t)
        elif path.startswith(CD):
            self._contract(path[len(CD):], old, new, t)
        elif path in (QF, Q + "state", Q + "remaining_distance_m"):
            self._fuel(path, old, new)

    def _money(self, d, t):
        s = self.sessions[-1]
        x = {"t": t, "d": d, "contract": None}
        s["txns"].append(x)
        if d > 0:
            for c in reversed(s["contracts"]):
                if c["pay"] is None and c["end"] is not None and t - c["end"] <= PAY_WINDOW:
                    c["pay"], x["contract"] = d, c["title"]
                    break

    def _contract(self, key, old, new, t):
        s = self.sessions[-1]
        if key == "contract_id":
            c = self.contract
            if c is None and old is not None:  # it was already tracked when the log began
                c = self._new_contract(old, t)
                s["contracts"].append(c)
            if c:
                self._con_pause(t)
                c["end"] = t
                for x in reversed(s["txns"]):
                    if x["d"] > 0 and x["contract"] is None and t - x["t"] <= PAY_WINDOW:
                        c["pay"], x["contract"] = x["d"], c["title"]
                        break
            self.contract = None
            if new is not None:
                c = next((k for k in s["contracts"] if k["id"] == new and k["pay"] is None), None)
                if c is None:
                    c = self._new_contract(new, t)
                    s["contracts"].append(c)
                c["end"] = None
                self.contract, self.con_since = c, t
            return
        name = {"title": "title", "giver_name": "giver", "objectives_completed": "done", "objectives_total": "total"}[key] if key in (
            "title", "giver_name", "objectives_completed", "objectives_total") else None
        if name is None:
            return
        if new is not None and self.contract:
            self.contract[name] = new
        elif new is None and old is not None and s["contracts"]:  # closing: fill in what we never saw arrive
            c = s["contracts"][-1]
            if c[name] is None:
                c[name] = old

    @staticmethod
    def _new_contract(cid, t):
        return {"id": cid, "title": None, "giver": None, "start": t, "end": None, "secs": 0.0, "pay": None, "done": None, "total": None}

    def _fuel(self, path, old, new):
        if path == QF:
            if self.trip and new is not None:
                if self.trip["f0"] is None:
                    self.trip["f0"] = old
                self.trip["f1"] = new
        elif path == Q + "remaining_distance_m":
            if new is None:
                self._trip_end()
            elif self.trip is None or new > self.trip["d1"] + 1e6:
                self._trip_end()
                self.trip = {"d0": new, "d1": new, "f0": None, "f1": None}
            else:
                self.trip["d1"] = new
        elif new != "QUANTUM_TRAVEL_STATE_TRAVELING":
            self._trip_end()

    def _trip_end(self):
        k, self.trip = self.trip, None
        if not k or not self.ship or k["f0"] is None or k["d0"] - k["d1"] < MIN_TRIP_M:
            return
        rate = (k["f0"] - k["f1"]) / (k["d0"] - k["d1"])
        if rate > 0:
            self.burn[self.ship] = (self.burn.get(self.ship, []) + [rate])[-5:]

    # ------------------------------------------------------------ output
    def view(self, n=10):
        now = time.time()
        with self.lock:
            out = []
            for i, s in enumerate(self.sessions):
                run = now - self.since if self.since is not None and i == len(self.sessions) - 1 else 0
                cons = []
                for c in s["contracts"]:
                    on = c is self.contract and self.con_since is not None
                    cons.append({**{k: v for k, v in c.items() if k != "id"}, "active": on, "secs": round(c["secs"] + (now - self.con_since if on else 0))})
                out.append({"start": s["start"], "end": now if run else s["end"], "secs": round(s["secs"] + run), "live": bool(run),
                            "earned": sum(x["d"] for x in s["txns"] if x["d"] > 0), "spent": -sum(x["d"] for x in s["txns"] if x["d"] < 0),
                            "contracts": cons, "txns": s["txns"][-200:]})
            out = [s for s in out if s["secs"] >= 60 or s["txns"]]
            return {"sessions": out[-n:], "burn": {k: {"per_m": sum(v) / len(v), "trips": len(v)} for k, v in self.burn.items()}}
