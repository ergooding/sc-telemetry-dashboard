"""MIDI input: foot pedals, pads and faders mapped to game actions or to a vJoy virtual joystick.

One deliberate press sends at most one game action, through the same armed-only path as a click on the dashboard.
Nothing is mapped until the player maps it. Needs python-rtmidi (optional: without it the dashboard still runs).
"""
import json
import os
import queue
import threading
import time
import uuid
from collections import deque
from pathlib import Path

try:
    import rtmidi
except ImportError:
    rtmidi = None

AXES = ("X", "Y", "Z", "RX", "RY", "RZ", "SL0", "SL1")
KINDS = ("cc", "note", "program", "bend")
QUIET = 0.2        # the game refuses the same action twice within 200 ms; also swallows contact bounce
STALE = 1.0        # a press that could not be sent within this time is dropped, never sent late
CONFIRM = 2.0      # dangerous actions need a second press within this time
LEARN = 20.0       # nothing is sent while the page is learning a control
DANGER = {"v_self_destruct", "v_eject", "v_emergency_exit", "v_jettison_volatile_cargo", "v_toggle_qdrive_engagement"}


def parse(msg):
    """Raw MIDI bytes -> {kind, ch, num, val, max, down}, or None for anything that is not a control."""
    if not msg or len(msg) < 2:
        return None
    st, ch, a, b = msg[0] & 0xF0, (msg[0] & 0x0F) + 1, msg[1], msg[2] if len(msg) > 2 else 0
    if st == 0x90:
        return {"kind": "note", "ch": ch, "num": a, "val": b, "max": 127, "down": b > 0}
    if st == 0x80:
        return {"kind": "note", "ch": ch, "num": a, "val": 0, "max": 127, "down": False}
    if st == 0xB0:
        return {"kind": "cc", "ch": ch, "num": a, "val": b, "max": 127, "down": b > 63}
    if st == 0xC0:
        return {"kind": "program", "ch": ch, "num": a, "val": 127, "max": 127, "down": True}
    if st == 0xE0:
        return {"kind": "bend", "ch": ch, "num": 0, "val": (b << 7) | a, "max": 16383, "down": False}
    return None


def matches(ev, src):
    return ev["kind"] == src["kind"] and ev["num"] == src["num"] and src["ch"] in (0, ev["ch"])


def same_control(a, b):
    return a["kind"] == b["kind"] and a["num"] == b["num"] and (a["ch"] == b["ch"] or 0 in (a["ch"], b["ch"]))


def _int(v, lo, hi, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise ValueError(f"{what} must be between {lo} and {hi}")
    return int(v)


def clean_map(m, actions=()):
    """Validate one mapping from the page or from disk. Raises ValueError with a message fit for the player."""
    if not isinstance(m, dict) or not isinstance(m.get("src"), dict) or not isinstance(m.get("out"), dict):
        raise ValueError("incomplete mapping")
    s, o = m["src"], m["out"]
    if s.get("kind") not in KINDS:
        raise ValueError("press the control you want to use first")
    src = {"kind": s["kind"], "ch": _int(s.get("ch", 0), 0, 16, "channel"), "num": _int(s.get("num", 0), 0, 127, "control number")}
    t = o.get("type")
    if t == "action":
        name = str(o.get("action") or "")
        known = {a["name"]: a for a in actions}
        if not name:
            raise ValueError("choose a game action")
        if known and name not in known:
            raise ValueError(f"the game does not list the action {name}")
        if src["kind"] == "bend":
            raise ValueError("a pitch wheel cannot press an action")
        hold = _int(o.get("hold_ms") or 0, 0, 10_000, "hold time")
        if hold and known and not known[name]["holdable"]:
            raise ValueError("the game does not allow holding this action")
        out = {"type": t, "action": name, "hold_ms": hold}
    elif t == "button":
        if src["kind"] == "bend":
            raise ValueError("a pitch wheel cannot press a button")
        mode = o.get("mode") if o.get("mode") in ("hold", "pulse", "toggle") else "hold"
        out = {"type": t, "button": _int(o.get("button", 1), 1, 128, "button"), "mode": mode, "pulse_ms": _int(o.get("pulse_ms") or 125, 20, 5000, "press length")}
        if src["kind"] == "program" and mode == "hold":
            out["mode"] = "pulse"  # a program change has no release
    elif t == "axis":
        if src["kind"] not in ("cc", "bend"):
            raise ValueError("an axis needs a pedal, fader or knob")
        if o.get("axis") not in AXES:
            raise ValueError("choose an axis")
        out = {"type": t, "axis": o["axis"], "low": _int(o.get("low") or 0, 0, 45, "heel dead zone"), "high": _int(o.get("high") or 0, 0, 45, "toe dead zone"),
               "step": _int(o.get("step") or 0, 0, 20, "step"), "invert": bool(o.get("invert"))}
    else:
        raise ValueError("choose what the control should do")
    return {"id": str(m.get("id") or uuid.uuid4().hex[:12])[:40], "label": str(m.get("label") or "")[:40], "src": src,
            "press": "any" if m.get("press") == "any" else "down", "out": out}


def from_translator(cfg):
    """Mappings from the older SC MIDI Translator file, unchanged: they stay vJoy buttons and axes."""
    out = []
    for m in cfg.get("mappings") or []:
        s, o = m.get("midi") or {}, m.get("output") or {}
        kind = {"control_change": "cc", "note_on": "note", "note_off": "note"}.get(s.get("type"))
        if not kind:
            continue
        src = {"kind": kind, "ch": s.get("channel", 0), "num": s.get("control" if kind == "cc" else "note", 0)}
        if o.get("type") == "button":
            mode = {"momentary": "hold", "pulse": "pulse", "toggle": "toggle"}.get(o.get("mode"), "hold")
            new = {"type": "button", "button": o.get("button_id", 1), "mode": mode, "pulse_ms": o.get("pulse_ms", 250)}
        elif o.get("type") == "axis":
            new = {"type": "axis", "axis": o.get("axis_id", "X"), "low": round(o.get("deadzone", .05) * 100), "high": round(o.get("deadzone_high", 0) * 100), "step": o.get("step", 0)}
        else:
            continue
        # the old "pulse" fired on every message of a CC, which is what alternating (latching) switches need
        out.append(clean_map({"label": m.get("label"), "src": src, "press": "any" if new.get("mode") == "pulse" and kind == "cc" else "down", "out": new}))
    return out


class Midi:
    def __init__(self, path, trigger, vjoy, actions=lambda: (), clock=time.monotonic):
        self.path, self.trigger, self.vjoy, self.actions, self.clock = Path(path), trigger, vjoy, actions, clock
        self.lock = threading.RLock()      # mappings and state; the MIDI callback takes it
        self.dev_lock = threading.RLock()  # opening and closing ports; never take it from the callback, or closing could deadlock
        self.maps, self.device_name = [], ""
        self.port, self.connected, self.error = None, "", ""
        self.recent, self.seq = deque(maxlen=60), 0
        self.learn_until = 0.0
        self.last, self.confirm, self.toggles, self.axis_raw = {}, {}, {}, {}
        self.ports, self.scanner = [], None
        self.jobs = queue.Queue(maxsize=8)
        self.load()

    # ---- settings
    def load(self):
        try:
            j = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.device_name = str(j.get("device") or "")
        for m in j.get("maps") or []:
            try:
                self.maps.append(clean_map(m))
            except ValueError:
                pass
        v = j.get("vjoy") or {}
        self.vjoy.configure(bool(v.get("on")), v.get("id") or 1)

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"device": self.device_name, "maps": self.maps, "vjoy": {"on": self.vjoy.on, "id": self.vjoy.id}}, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def save_map(self, m):
        with self.lock:
            new = clean_map(m, self.actions())
            rest = [x for x in self.maps if x["id"] != new["id"]]
            if new["out"]["type"] == "action":  # one press, one action
                for x in rest:
                    if x["out"]["type"] == "action" and same_control(x["src"], new["src"]):
                        raise ValueError(f"this control already presses {x['out']['action']}; one press can only send one action")
            i = next((i for i, x in enumerate(self.maps) if x["id"] == new["id"]), None)
            if i is None:
                self.maps.append(new)
            else:
                self._release(self.maps[i])
                self.maps[i] = new
            self.save()
            return new

    def delete_map(self, mid):
        with self.lock:
            for m in self.maps:
                if m["id"] == mid:
                    self._release(m)
            self.maps = [m for m in self.maps if m["id"] != mid]
            self.save()

    def import_old(self, cfg):
        with self.lock:
            add = [m for m in from_translator(cfg) if not any(same_control(m["src"], x["src"]) and m["out"] == x["out"] for x in self.maps)]
            self.maps += add
            self.save()
            return len(add)

    def _release(self, m):
        """Never leave a virtual button pressed when its mapping changes or goes away."""
        self.toggles.pop(m["id"], None)
        self.axis_raw.pop(m["id"], None)
        if m["out"]["type"] == "button":
            self.vjoy.button(m["out"]["button"], False)

    # ---- input
    def feed(self, msg):
        """Called on the MIDI library's thread: decide quickly, never wait for the game here."""
        ev = parse(msg)
        if not ev:
            return
        now = self.clock()
        with self.lock:
            hits, learning = [m for m in self.maps if matches(ev, m["src"])], now < self.learn_until
            self.seq += 1
            row = {"seq": self.seq, "t": time.time(), **ev, "hits": []}
            self.recent.append(row)
            if learning:
                return
            for m in hits:
                note = self._apply(m, ev, now, row)
                if note:
                    row["hits"].append({"id": m["id"], "result": note})

    def _pressed(self, m, ev, now):
        """True once per deliberate press. "any" suits switches that alternate on/off, one message per press."""
        if not ev["down"] and not (m["press"] == "any" and ev["kind"] == "cc"):
            return False
        before, self.last[m["id"]] = self.last.get(m["id"], -9.0), now  # a moving fader keeps this fresh, so it cannot machine-gun an action
        return now - before >= QUIET

    def _apply(self, m, ev, now, row):
        o = m["out"]
        if o["type"] == "axis":
            last = self.axis_raw.get(m["id"])
            if o["step"] and last is not None and abs(ev["val"] - last) < o["step"] and 0 < ev["val"] < ev["max"]:
                return ""
            self.axis_raw[m["id"]] = ev["val"]
            v, lo, hi = ev["val"] / ev["max"], o["low"] / 100, 1 - o["high"] / 100
            v = min(1.0, max(0.0, (v - lo) / (hi - lo)))
            self.vjoy.axis(o["axis"], 1 - v if o["invert"] else v)
            return self.vjoy.note()
        if o["type"] == "button":
            if o["mode"] == "hold" and m["press"] == "down":
                self.vjoy.button(o["button"], ev["down"])
                return self.vjoy.note() if ev["down"] else ""
            if not self._pressed(m, ev, now):
                return ""
            if o["mode"] == "toggle":
                on = self.toggles[m["id"]] = not self.toggles.get(m["id"], False)
                self.vjoy.button(o["button"], on)
            else:
                self.vjoy.pulse(o["button"], o["pulse_ms"])
            return self.vjoy.note()
        if not self._pressed(m, ev, now):
            return ""
        if o["action"] in DANGER:
            if now - self.confirm.pop(m["id"], -9.0) > CONFIRM:
                self.confirm[m["id"]] = now
                return "press again to confirm"
        try:
            self.jobs.put_nowait((now, m, row))
        except queue.Full:
            return "skipped: the game is not answering"
        return "sending"

    def work_one(self, timeout=None):
        """Send one queued press. Runs on its own thread because the game can take seconds to answer."""
        t, m, row = self.jobs.get(timeout=timeout)
        o = m["out"]
        if self.clock() - t > STALE:
            res = "skipped: too late"
        else:
            try:
                _, r = self.trigger(o["action"], o["hold_ms"])
                res = r.get("status") or r.get("error") or "failed"
            except Exception as e:  # noqa: BLE001 -- one failed press must not end the worker
                res = type(e).__name__
        with self.lock:
            for h in row["hits"]:
                if h["id"] == m["id"]:
                    h["result"] = res
        return res

    def _worker(self):
        while True:
            self.work_one()

    # ---- device
    def scan(self):
        if rtmidi is None:
            return []
        try:
            if self.scanner is None:
                self.scanner = rtmidi.MidiIn()
            self.ports = list(self.scanner.get_ports())
        except Exception as e:  # noqa: BLE001
            self.error, self.ports = str(e)[:120], []
        return self.ports

    @staticmethod
    def find(ports, name):
        """Windows puts a changing number after the name, so fall back to the name without it."""
        if name in ports:
            return ports.index(name)
        base = name.rsplit(" ", 1)[0]
        return next((i for i, p in enumerate(ports) if base and p.rsplit(" ", 1)[0] == base), None)

    def connect(self, name):
        with self.dev_lock:
            self.close()
            self.device_name, self.error = name, ""
            with self.lock:
                self.save()
            return self._open(self.scan())

    def _open(self, ports):
        i = self.find(ports, self.device_name) if self.device_name else None
        if i is None:
            return False
        try:
            p = rtmidi.MidiIn()
            p.open_port(i)
            p.ignore_types(sysex=True, timing=True, active_sense=True)
            p.set_callback(lambda e, _=None: self.feed(e[0]))
        except Exception:  # noqa: BLE001 -- Windows gives a MIDI port to one program at a time
            self.error = "could not open it: another program may be using it"
            return False
        self.port, self.connected, self.error = p, ports[i], ""
        return True

    def close(self):
        p, self.port, self.connected = self.port, None, ""
        if p is not None:
            try:
                p.close_port()
            except Exception:  # noqa: BLE001
                pass
            with self.lock:
                for m in self.maps:
                    self._release(m)  # unplugged mid-press: let go of everything

    def _watch(self, stop):
        while not stop.wait(4):
            with self.dev_lock:
                ports = self.scan()
                if self.connected and self.connected not in ports:
                    self.close()
                if not self.connected and self.device_name:
                    self._open(ports)

    def start(self, stop):
        threading.Thread(target=self._worker, daemon=True).start()
        if rtmidi is None:
            return
        with self.dev_lock:
            self._open(self.scan())
        threading.Thread(target=self._watch, args=(stop,), daemon=True).start()

    # ---- page
    def learn(self, on):
        self.learn_until = self.clock() + LEARN if on else 0.0

    def view(self):
        with self.lock:
            twice = [m["id"] for m in self.maps if m["out"]["type"] != "axis" and any(
                x is not m and x["out"]["type"] != "axis" and same_control(x["src"], m["src"]) for x in self.maps)]
            return {"available": rtmidi is not None, "ports": self.ports, "device": self.device_name, "connected": self.connected, "error": self.error,
                    "maps": self.maps, "twice": twice, "seq": self.seq, "learning": self.clock() < self.learn_until,
                    "recent": [{**r, "hits": [dict(h) for h in r["hits"]]} for r in list(self.recent)[-24:]], "vjoy": self.vjoy.view()}
