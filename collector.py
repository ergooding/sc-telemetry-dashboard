"""Star Citizen telemetry event collector.

Connects to the game's local GameTelemetryService, diffs consecutive frames and records:
  * every discrete GameEvent        (type "game_event")
  * every meaningful field change   (type "change")
  * sections appearing/disappearing (type "section")
  * connection and stale-stream notes (type "conn")
to a JSONL file, and serves them on a local-only HTTP page for browsing.

Passphrase: set SC_TELEMETRY_PASSPHRASE, or pass --passphrase-file. It is never logged or written.
Telemetry stays on this PC (HTTP binds 127.0.0.1). Game actions are only ever sent for a click or a press of a
MIDI control the player has mapped, one action each, and only while controls are armed. Telemetry never triggers one.
"""
import argparse
import re
import json
import os
import sys
import threading
import time
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "gen"))

import grpc  # noqa: E402
from google.protobuf.internal import decoder, encoder  # noqa: E402
from sc.game.telemetry.v1 import api_pb2, api_pb2_grpc  # noqa: E402
import hangar  # noqa: E402
from joysticks import Joysticks  # noqa: E402
from ledger import Ledger
from midi import Midi  # noqa: E402
from settings import Settings  # noqa: E402
from uex_cache import UexCache  # noqa: E402
import vjoy  # noqa: E402
from wiki_cache import WikiCache  # noqa: E402

SECTIONS = ("vehicle", "weapons", "actor", "turret", "force_feedback", "game")
SKIP_PREFIXES = ("header", "events")  # header changes every frame; events handled separately
FLOAT_EPS_ABS = 0.01
FLOAT_EPS_REL = 0.001
FLOAT_MIN_INTERVAL = 0.5  # seconds between emitted changes for one float path
STALE_AFTER = 5.0


# --------------------------------------------------------------------------- flatten
def flatten(msg, prefix, out):
    """Flatten a protobuf message to {dotted.path: scalar}. Unset optional fields are skipped."""
    for f in msg.DESCRIPTOR.fields:
        name = f.name
        path = f"{prefix}.{name}" if prefix else name
        repeated = f.is_repeated if hasattr(f, "is_repeated") else f.label == f.LABEL_REPEATED
        value = getattr(msg, name)
        if repeated:
            for i, item in enumerate(value):
                if f.type == f.TYPE_MESSAGE:
                    flatten(item, f"{path}[{i}]", out)
                else:
                    out[f"{path}[{i}]"] = _scalar(f, item)
            out[f"{path}.#len"] = len(value)
        elif f.type == f.TYPE_MESSAGE:
            if msg.HasField(name):
                flatten(value, path, out)
        else:
            try:
                if not msg.HasField(name):  # proto3 optional that is unset
                    continue
            except ValueError:
                pass  # plain proto3 scalar: always has a value
            out[path] = _scalar(f, value)


def _scalar(f, v):
    if f.type == f.TYPE_ENUM:
        entry = f.enum_type.values_by_number.get(v)
        return entry.name if entry else f"UNKNOWN({v})"
    return v


def significant(old, new):
    if isinstance(new, float) and isinstance(old, float):
        return abs(new - old) > max(FLOAT_EPS_ABS, FLOAT_EPS_REL * abs(old))
    return old != new


# --------------------------------------------------------------------------- store
class Store:
    def __init__(self, path, ring=100_000):
        self.lock = threading.Lock()
        self.ring = deque(maxlen=ring)
        self.next_id = 1
        self.state = {}
        self.stats = {}  # path -> {"n": changes, "last": value}
        self.status = {"connected": False, "frames": 0, "last_frame_ts": None, "note": "starting"}
        self.actions = []
        self.stub = None
        self.wiki = None
        self.uex = None
        self.hangar = None
        self.ledger = None
        self.settings = None
        self.midi = None
        self.sticks = None
        self.streams = None
        self.md = ()
        self.control_enabled = True
        self.armed_until = 0.0
        self.prefs = None
        self.fh = open(path, "a", encoding="utf-8", buffering=1)
        self.path = path

    def emit(self, kind, **fields):
        with self.lock:
            ev = {"id": self.next_id, "ts": datetime.now().isoformat(timespec="milliseconds"), "type": kind, **fields}
            self.next_id += 1
            self.ring.append(ev)
            self.fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
            if kind == "change":
                s = self.stats.setdefault(ev["path"], {"n": 0})
                s["n"] += 1
                s["last"] = ev["new"]
        if self.ledger:
            try:
                self.ledger.feed(ev)
            except Exception:  # noqa: BLE001 -- bookkeeping must never disturb the stream
                pass
        return ev

    def query(self, after=0, limit=500, q="", types=None):
        with self.lock:
            items = [e for e in self.ring if e["id"] > after]
        if types:
            items = [e for e in items if e["type"] in types]
        if q:
            ql = q.lower()
            items = [e for e in items if ql in json.dumps(e, ensure_ascii=False).lower()]
        return items[:limit]


# --------------------------------------------------------------------------- differ
class Differ:
    def __init__(self, store):
        self.store = store
        self.baseline = {}  # path -> last emitted value
        self.last_emit = {}  # path -> monotonic time
        self.sections = None
        self.contract = None  # (revision, ContractDetails) latch, like the SDK's ContractLatch

    def reset(self):
        self.contract = None
        self.baseline.clear()
        self.last_emit.clear()
        self.sections = None

    def absorb(self, frame):
        s = self.store
        now = time.monotonic()
        gt = frame.header.game_time_unix_ms
        seq = frame.header.sequence

        for ev in frame.events.events:
            s.emit("game_event", seq=seq, game_time_ms=gt, event=_event_name(ev.type))

        # The game sends contract details once per revision; keep them between frames.
        tc = frame.actor.state.tracked_contract if frame.HasField("actor") else None
        if tc is not None and frame.actor.state.HasField("tracked_contract"):
            if tc.HasField("details"):
                self.contract = (tc.revision, type(tc.details)())
                self.contract[1].CopyFrom(tc.details)
            elif self.contract and self.contract[0] == tc.revision:
                tc.details.CopyFrom(self.contract[1])
        else:
            self.contract = None

        present = {n for n in SECTIONS if frame.HasField(n)}
        flat = {}
        flatten(frame, "", flat)
        hdr = {"header.sequence": frame.header.sequence, "header.game_time_unix_ms": frame.header.game_time_unix_ms}
        flat = {k: v for k, v in flat.items() if not k.startswith(SKIP_PREFIXES)}

        first = self.sections is None
        toggled = set()
        if not first:
            for n in sorted(present ^ self.sections):
                toggled.add(n)
                s.emit("section", seq=seq, game_time_ms=gt, section=n, present=n in present)
        self.sections = present

        with s.lock:
            s.state = {**flat, **hdr}

        for path, new in flat.items():
            top = path.split(".", 1)[0].split("[", 1)[0]
            if first or top in toggled or path not in self.baseline:
                if not first and top not in toggled:
                    s.emit("change", seq=seq, game_time_ms=gt, path=path, old=None, new=new)
                self.baseline[path] = new
                self.last_emit[path] = now
                continue
            old = self.baseline[path]
            if not significant(old, new):
                continue
            if isinstance(new, float) and now - self.last_emit.get(path, 0) < FLOAT_MIN_INTERVAL:
                continue  # throttled; compared again on the next frame
            s.emit("change", seq=seq, game_time_ms=gt, path=path, old=old, new=new, float=isinstance(new, float))
            self.baseline[path] = new
            self.last_emit[path] = now

        # paths that vanished inside a still-present section (e.g. an optional field cleared)
        for path in [p for p in self.baseline if p not in flat]:
            top = path.split(".", 1)[0].split("[", 1)[0]
            if top in present and top not in toggled and not path.endswith(".#len"):
                s.emit("change", seq=seq, game_time_ms=gt, path=path, old=self.baseline[path], new=None)
            del self.baseline[path]
            self.last_emit.pop(path, None)


def _event_name(n):
    from sc.game.telemetry.v1 import types_pb2

    return types_pb2.GameEvent.GameEventType.Name(n)


# --------------------------------------------------------------------------- capture
class Capture:
    """Raw frames as length-delimited TelemetryStreamResponse (same layout the SDK mock replays)."""

    def __init__(self, path):
        self.fh = open(path, "ab")

    def write(self, frame):
        data = frame.SerializeToString()
        self.fh.write(encoder._VarintBytes(len(data)) + data)
        self.fh.flush()


# --------------------------------------------------------------------------- stream loop
def run_stream(addr, passphrase, store, differ, capture, stop):
    md = (("authorization", f"Bearer {passphrase}"),) if passphrase else ()
    delay = 1.0
    while not stop.is_set():
        store.status.update(connected=False, note="connecting")
        started = time.monotonic()
        try:
            with grpc.insecure_channel(addr) as ch:
                grpc.channel_ready_future(ch).result(timeout=5)
                stub = api_pb2_grpc.GameTelemetryServiceStub(ch)
                acts = stub.ListTriggerableActions(api_pb2.ListTriggerableActionsRequest(), metadata=md, timeout=5)
                store.actions = [{"name": a.action_name, "category": a.category, "holdable": a.holdable} for a in acts.actions]
                save_actions(store)
                store.stub, store.md = stub, md
                store.emit("conn", state="connected", addr=addr, actions=len(store.actions))
                store.status.update(connected=True, note="streaming")
                differ.reset()
                stream = stub.TelemetryStream(api_pb2.TelemetryStreamRequest(), metadata=md)
                for frame in stream:
                    if stop.is_set():
                        stream.cancel()
                        return
                    store.status["frames"] += 1
                    store.status["last_frame_ts"] = time.time()
                    if capture:
                        capture.write(frame)
                    differ.absorb(frame)
            store.emit("conn", state="stream_ended")
        except grpc.FutureTimeoutError:
            store.status["note"] = "game not reachable (is telemetry enabled and the game running?)"
            if delay <= 1.0:
                store.emit("conn", state="unreachable", addr=addr)
        except grpc.RpcError as e:
            code = e.code()
            store.emit("conn", state="rpc_error", code=code.name, detail=(e.details() or "")[:200])
            if code == grpc.StatusCode.UNAUTHENTICATED:
                store.status["note"] = "passphrase rejected - stopped (retrying only feeds the game's throttle)"
                print("Passphrase rejected by the game. Fix it and restart.", file=sys.stderr)
                return
        except Exception as e:  # noqa: BLE001
            store.emit("conn", state="error", detail=repr(e)[:200])
        store.stub = None
        store.status.update(connected=False)
        if time.monotonic() - started > 5:
            delay = 1.0
        stop.wait(delay)
        delay = min(delay * 2, 10.0)


# --------------------------------------------------------------------------- demo mode (replay a recorded session)
DEMO_NAME = "Demo Pilot"
DEMO_UEC = 1_234_567


def save_actions(store):
    """Remember the action list so demo mode can show the Controls tab without a game."""
    try:
        (HERE / "data" / "actions.json").write_text(json.dumps(store.actions), encoding="utf-8")
    except OSError:
        pass


def saved_actions():
    """The action list from the last live session, so controls can be mapped while the game is off."""
    try:
        return json.loads((HERE / "data" / "actions.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def demo_files(out_dir):
    """Recorded sessions worth replaying (>200 KB), newest first."""
    fs = [p for p in Path(out_dir).glob("frames-*.bin") if p.stat().st_size > 200_000]
    return sorted(({"name": p.name, "mb": round(p.stat().st_size / 1e6, 1), "when": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")} for p in fs),
                  key=lambda f: f["name"], reverse=True)


def read_frames(path):
    """Yield (frame, fraction_through_file) from a Capture file (varint-length-delimited TelemetryStreamResponse)."""
    size = path.stat().st_size or 1
    with open(path, "rb") as f:
        while True:
            head = f.read(5)
            if not head:
                return
            n, pos = decoder._DecodeVarint32(head, 0)
            body = head[pos:] + f.read(n - (len(head) - pos))
            fr = api_pb2.TelemetryStreamResponse()
            fr.ParseFromString(body)
            yield fr, f.tell() / size


def run_demo(path, speed, store, differ, stop):
    """Feed recorded frames through the same Differ as the live stream, paced by the game clock. Loops. Personal fields are replaced."""
    try:
        store.actions = json.loads((HERE / "data" / "actions.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    store.stub = None  # nothing is ever sent to the game in demo mode
    store.emit("conn", state="demo", file=path.name, speed=speed)
    while not stop.is_set():
        differ.reset()
        store.status.update(connected=True, note=f"DEMO replay of {path.name}")
        prev = None
        for frame, frac in read_frames(path):
            if stop.is_set():
                return
            while store.status.get("demo_paused") and not stop.is_set():  # paused: hold this frame, keep the feed looking fresh
                store.status["last_frame_ts"] = time.time()
                stop.wait(0.2)
            if stop.is_set():
                return
            gt = frame.header.game_time_unix_ms
            if prev is not None and gt > prev:
                if stop.wait(min((gt - prev) / 1000.0 / speed, 1.0)):
                    return
            prev = gt
            if frame.HasField("actor"):
                st = frame.actor.state
                if st.player_name:
                    st.player_name = DEMO_NAME
                if st.uec_balance:
                    st.uec_balance = DEMO_UEC
            store.status["frames"] += 1
            store.status["last_frame_ts"] = time.time()
            store.status["demo_pos"] = round(frac, 3)
            differ.absorb(frame)
        store.emit("conn", state="demo_loop")



class StreamCtl:
    """Owns the telemetry stream thread so Settings can (re)start it with a new address / passphrase."""

    def __init__(self, store, differ, capture):
        self.store, self.differ, self.capture = store, differ, capture
        self.thread, self.sstop, self.lock = None, None, threading.Lock()

    def start(self, addr, passphrase):
        with self.lock:
            self.stop()
            if not passphrase:
                self.store.status.update(connected=False, needs_setup=True,
                                         note="no telemetry passphrase yet - open the Settings tab")
                return
            self.store.status["needs_setup"] = False
            self.sstop = threading.Event()
            self.thread = threading.Thread(target=run_stream, daemon=True,
                                           args=(addr, passphrase, self.store, self.differ, self.capture, self.sstop))
            self.thread.start()

    def start_demo(self, path, speed):
        with self.lock:
            self.stop()
            self.store.status.update(needs_setup=False, demo=path.name, demo_speed=speed, demo_paused=False)
            self.sstop = threading.Event()
            self.thread = threading.Thread(target=run_demo, daemon=True, args=(path, speed, self.store, self.differ, self.sstop))
            self.thread.start()

    def stop(self):
        if self.thread and self.sstop:
            self.sstop.set()
            self.thread.join(timeout=8)
        self.thread = self.sstop = None
        self.store.stub = None
        self.store.status.update(connected=False, demo=None, demo_pos=None, demo_paused=False)


def wiki_watch(store, stop):
    """Tell the wiki cache which ship we are in. want() is cheap and only queues work when something is due."""
    while not stop.wait(2.0):
        cls = store.state.get("vehicle.state.class_name")
        if cls and store.wiki:
            store.wiki.want(cls)


def location_names(state):
    out, i = [], 0
    while state.get(f"actor.state.location.hierarchy[{i}].display_name") is not None:
        out.append(state[f"actor.state.location.hierarchy[{i}].display_name"])
        i += 1
    return out


def uex_watch(store, stop):
    """While the player is on foot somewhere, make sure shop data is cached. want() does nothing unless data is stale."""
    while not stop.wait(5.0):
        st = store.state
        if store.uex and st.get("actor.state.locomotion") == "ACTOR_LOCOMOTION_STATE_ON_FOOT" and location_names(st):
            store.uex.want()


def hangar_watch(store, stop):
    """Every 5 s note which vehicle you are in. Local file only; no network."""
    while not stop.wait(5.0):
        try:
            if not store.status.get("demo"):  # a replay must not add visits to the real hangar log
                store.hangar.observe(store.state, 5.0)
        except Exception:  # noqa: BLE001
            pass
    store.hangar.flush(True)


def apply_settings(store, body):
    """Apply a POST /api/settings body. Returns (json, http_code). Secrets are never echoed or logged."""
    st = store.settings
    msgs = []
    restart = False
    addr = body.get("addr")
    if addr is not None and str(addr).strip() and str(addr).strip() != st.addr:
        if not Settings.valid_addr(str(addr).strip()):
            return {"error": "address must be this computer, e.g. 127.0.0.1:2942"}, 400
        st.addr, restart = str(addr).strip(), True
    pp = body.get("passphrase")
    if pp:
        pp = str(pp).strip()
        if not Settings.valid_secret(pp):
            return {"error": "the passphrase has unexpected characters or is too long"}, 400
        st.passphrase, restart = pp, True
    tok = body.get("uex_token")
    if tok:
        tok = str(tok).strip()
        if not Settings.valid_secret(tok):
            return {"error": "the UEX token has unexpected characters or is too long"}, 400
        st.uex_token = tok
        if store.uex:
            store.uex.set_token(tok)
        msgs.append("UEX token set")
    for which in body.get("clear") or []:
        if which == "passphrase":
            st.passphrase, restart = "", True
        elif which == "uex_token":
            st.uex_token = ""
            if store.uex:
                store.uex.set_token("")
    am = body.get("arm_minutes")
    if am is not None:
        if am not in ARM_CHOICES:
            return {"error": "auto-disarm must be one of " + ", ".join(map(str, ARM_CHOICES)) + " minutes (0 = never)"}, 400
        store.prefs.arm_minutes = am
        store.prefs.save()
        if time.time() < store.armed_until:
            store.armed_until = arm_deadline(store)
        msgs.append("auto-disarm: " + (f"{am} min idle" if am else "never"))
    if body.get("remember") is True:
        try:
            st.save()
            msgs.append("saved on this computer")
        except Exception:  # noqa: BLE001
            return {"error": "could not save settings"}, 500
    elif body.get("remember") is False and st.persisted:
        st.forget()
        msgs.append("saved credentials removed")
    if restart:
        store.streams.start(st.addr, st.passphrase)
        msgs.append("reconnecting")
    return {"ok": True, "message": ", ".join(msgs) or "no changes"}, 200


def stale_watch(store, stop):
    was_stale = False
    while not stop.wait(1.0):
        ts = store.status.get("last_frame_ts")
        stale = bool(store.status["connected"] and ts and time.time() - ts > STALE_AFTER)
        if stale != was_stale:
            store.emit("conn", state="stale" if stale else "fresh")
            was_stale = stale


# --------------------------------------------------------------------------- http
ARM_CHOICES = (0, 15, 60, 240)  # auto-disarm after this many idle minutes; 0 = stay armed until you disarm


class Prefs:
    """Small non-secret preferences kept in config/prefs.json (separate from credentials)."""

    def __init__(self, path):
        self.path = Path(path)
        self.armed = False  # controls were armed when last changed; restored on start
        self.arm_minutes = 0

    def load(self):
        try:
            j = json.loads(self.path.read_text(encoding="utf-8"))
            self.armed = bool(j.get("armed", False))
            self.arm_minutes = j.get("arm_minutes") if j.get("arm_minutes") in ARM_CHOICES else 0
        except Exception:  # noqa: BLE001
            pass

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"armed": self.armed, "arm_minutes": self.arm_minutes}), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass


def arm_deadline(store):
    m = store.prefs.arm_minutes if store.prefs else 0
    return time.time() + m * 60 if m else float("inf")
ALLOWED_HOSTS = {"127.0.0.1:%d", "localhost:%d"}


def do_trigger(store, action, hold_ms, source="click"):
    """Press one allowlisted game action. Only ever called for a click or a press of a mapped MIDI control."""
    if not store.control_enabled:
        return 403, {"error": "controls disabled (started with --read-only)"}
    if time.time() > store.armed_until:
        return 403, {"error": "controls are not armed"}
    stub = store.stub
    if stub is None or not store.status.get("connected"):
        return 503, {"error": "demo mode: nothing is sent to the game" if store.status.get("demo") else "not connected to the game"}
    known = {a["name"]: a for a in store.actions}
    if action not in known:
        return 400, {"error": f"unknown action {action!r}"}
    hold = int(hold_ms or 0)
    if hold and not known[action]["holdable"]:
        return 400, {"error": "action is not holdable"}
    kwargs = {"action_name": action}
    if hold > 0:
        kwargs["hold_ms"] = min(hold, 10_000)
    try:
        resp = stub.TriggerGameAction(api_pb2.TriggerGameActionRequest(**kwargs), metadata=store.md, timeout=5)
    except grpc.RpcError as e:
        store.emit("action", action=action, hold_ms=hold or None, source=source, status="RPC_ERROR", message=e.code().name)
        return 502, {"error": e.code().name, "detail": (e.details() or "")[:200]}
    status = api_pb2.TriggerGameActionStatus.Name(resp.status).replace("TRIGGER_GAME_ACTION_STATUS_", "")
    store.armed_until = arm_deadline(store)  # activity keeps the session armed
    store.emit("action", action=action, hold_ms=hold or None, source=source, status=status, message=resp.message)
    return 200, {"status": status, "message": resp.message}


def midi_op(store, body):
    m, op = store.midi, body.get("op")
    if m is None:
        return {"error": "MIDI is off (--no-midi)"}, 400
    try:
        if op == "connect":
            ok = m.connect(str(body.get("device") or "")[:120])
            return ({"ok": True} if ok or not body.get("device") else {"error": m.error or "that device is not plugged in"}), 200
        if op == "learn":
            m.learn(bool(body.get("on")))
        elif op == "save":
            return {"ok": True, "map": m.save_map(body.get("map"))}, 200
        elif op == "delete":
            m.delete_map(str(body.get("id") or ""))
        elif op == "import":
            if not isinstance(body.get("config"), dict) or not isinstance(body["config"].get("mappings"), list):
                return {"error": "that is not a translation_config.json from SC MIDI Translator"}, 400
            return {"ok": True, "added": m.import_old(body["config"])}, 200
        elif op == "vjoy":
            m.vjoy.configure(bool(body.get("on")), body.get("id") or m.vjoy.id)
            with m.lock:
                m.save()
        elif op in ("vjoy_enable", "vjoy_disable"):
            if op == "vjoy_disable":
                m.vjoy.configure(False, m.vjoy.id)  # let go first, or Windows calls it "in use"
                with m.lock:
                    m.save()
            r = vjoy.set_windows_device(op == "vjoy_enable")
            m.vjoy.retry()
            return r, 200
        else:
            return {"error": "unknown request"}, 400
    except (ValueError, TypeError, AttributeError) as e:
        return {"error": str(e) or "bad request"}, 400
    return {"ok": True}, 200


def make_handler(store, port):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path == "/":
                body = (HERE / "dashboard.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif u.path in ("/theme.css", "/widgets.js", "/controls.js"):
                body = (HERE / u.path[1:]).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/css; charset=utf-8" if u.path.endswith(".css") else "text/javascript; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif u.path == "/api/events":
                types = set(q["types"].split(",")) if q.get("types") else None
                evs = store.query(int(q.get("after", 0)), int(q.get("limit", 500)), q.get("q", ""), types)
                self._json({"events": evs, "max_id": store.next_id - 1, "status": store.status})
            elif u.path == "/api/state":
                with store.lock:
                    self._json(store.state)
            elif u.path == "/api/paths":
                with store.lock:
                    self._json(dict(sorted(store.stats.items(), key=lambda kv: -kv[1]["n"])))
            elif u.path == "/api/actions":
                self._json(store.actions or (saved_actions() if q.get("saved") else []))
            elif u.path == "/api/midi":
                self._json(store.midi.view() if store.midi else {"off": True})
            elif u.path == "/api/vjoy":
                self._json({"windows": vjoy.windows_state()})
            elif u.path == "/api/joysticks":
                self._json(store.sticks.status())
            elif u.path == "/api/sticks":
                try:
                    self._json(store.sticks.sticks(q.get("file") or ""))
                except (ValueError, OSError, SyntaxError) as e:  # ParseError is a SyntaxError
                    self._json({"state": "error", "error": "could not read that layout: " + str(e)[:120]})
            elif re.fullmatch(r"/stickmaps/[a-z0-9_]+\.jpg", u.path) and (HERE / u.path[1:]).is_file():
                body = (HERE / u.path[1:]).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "max-age=86400")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif u.path == "/api/specs":
                if store.wiki is None:
                    self._json({"state": "disabled"})
                else:
                    self._json(store.wiki.specs(q.get("class") or None))
            elif u.path == "/api/hangar":
                ships = store.hangar.hangar()
                known = {x["class_name"] for x in ships}
                extra = [c for c in (store.wiki.cached_ships() if store.wiki else []) if c["class_name"] not in known]
                self._json({"ships": ships, "cached": extra, "current": store.state.get("vehicle.state.class_name")})
            elif u.path == "/api/ledger":
                self._json(store.ledger.view() if store.ledger else {"sessions": [], "burn": {}})
            elif u.path == "/api/planner":
                if store.wiki is None:
                    self._json({"state": "disabled"})
                else:
                    self._json(store.wiki.planner(q.get("class", "")))
            elif u.path == "/api/catalogue":
                self._json(store.wiki.catalogue(q.get("kind", ""), q.get("size")) if store.wiki else {"state": "disabled", "items": []})
            elif u.path == "/api/targets":
                self._json(store.wiki.targets() if store.wiki else {"state": "disabled", "ships": []})
            elif u.path == "/api/weapons":
                self._json(store.wiki.weapons(q.get("size")) if store.wiki else {"state": "disabled", "items": []})
            elif u.path == "/api/fitted":
                self._json(store.hangar.get_fit(q.get("ship") or ""))
            elif u.path == "/api/loadouts":
                self._json({"loadouts": store.hangar.list_loadouts(q.get("ship") or None)})
            elif u.path == "/api/settings":
                st = store.settings
                self._json({"addr": st.addr, "has_passphrase": bool(st.passphrase), "has_uex_token": bool(st.uex_token),
                            "persisted": st.persisted, "storage": st.scheme, "uex_enabled": store.uex is not None,
                            "uex_state": store.uex.view([], None)["state"] if store.uex else "disabled",
                            "uex_error": store.uex.last_error if store.uex else ""})
            elif u.path == "/api/shops":
                if store.uex is None:
                    self._json({"state": "disabled"})
                else:
                    self._json(store.uex.view(location_names(store.state), q.get("place") or None))
            elif u.path == "/api/demo":
                self._json({"active": store.status.get("demo"), "speed": store.status.get("demo_speed"), "pos": store.status.get("demo_pos"), "paused": bool(store.status.get("demo_paused")),
                            "files": demo_files(store.out_dir)})
            elif u.path == "/api/shops/find":
                names = [n for n in (q.get("names") or "").split("|") if n][:40]
                self._json(store.uex.find(names) if store.uex is not None else {})
            elif u.path == "/api/status":
                self._json({**store.status, "data": store.wiki.versions() if store.wiki else None, "control": store.control_enabled,
                            "armed": time.time() < store.armed_until, "arm_minutes": store.prefs.arm_minutes})
            else:
                self._json({"error": "not found"}, 404)

        def do_POST(self):
            u = urlparse(self.path)
            # Local-only guards: right Host (DNS-rebinding), same-origin, JSON + custom header (forces CORS preflight).
            host_ok = self.headers.get("Host", "") in {h % port for h in ALLOWED_HOSTS}
            origin = self.headers.get("Origin")
            origin_ok = origin is None or origin.replace("http://", "") in {h % port for h in ALLOWED_HOSTS}
            if not (host_ok and origin_ok and self.headers.get("X-SC-Control") == "1"
                    and self.headers.get("Content-Type", "").startswith("application/json")):
                return self._json({"error": "forbidden"}, 403)
            try:
                n = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(n) or b"{}")
            except Exception:  # noqa: BLE001
                return self._json({"error": "bad json"}, 400)
            if u.path == "/api/arm":
                if not store.control_enabled:
                    return self._json({"error": "controls disabled (--read-only)"}, 403)
                store.armed_until = arm_deadline(store) if body.get("on") else 0.0
                store.prefs.armed = bool(body.get("on"))
                store.prefs.save()
                store.emit("conn", state="controls_armed" if body.get("on") else "controls_disarmed")
                return self._json({"armed": time.time() < store.armed_until})
            if u.path == "/api/midi":
                return self._json(*midi_op(store, body))
            if u.path == "/api/joysticks":
                try:
                    if "want" in body:
                        store.sticks.set_want(body["want"])
                        return self._json({"ok": True})
                    return self._json(store.sticks.fix(str(body.get("fix") or "")))
                except (ValueError, OSError) as e:
                    return self._json({"error": str(e)[:200]}, 400)
            if u.path == "/api/specs/refresh":
                if store.wiki is None:
                    return self._json({"error": "wiki disabled"}, 400)
                ok, msg = store.wiki.refresh(str(body.get("class", "")) or store.wiki.current)
                return self._json({"ok": ok, "message": msg}, 200 if ok else 429)
            if u.path == "/api/hangar/mine":
                store.hangar.set_mine(str(body.get("class", "")), body.get("mine"))
                return self._json({"ok": True})
            if u.path == "/api/hangar/forget":
                store.hangar.forget(str(body.get("class", "")))
                return self._json({"ok": True})
            if u.path == "/api/fitted":
                obj, err = store.hangar.save_fit(body)
                return self._json(obj or {"error": err}, 200 if obj else 400)
            if u.path == "/api/loadouts/save":
                obj, err = store.hangar.save_loadout(body)
                return self._json(obj or {"error": err}, 200 if obj else 400)
            if u.path == "/api/loadouts/delete":
                return self._json({"ok": store.hangar.delete_loadout(body.get("id"))})
            if u.path == "/api/settings":
                return self._json(*apply_settings(store, body))
            if u.path == "/api/settings/test-uex":
                if store.uex is None:
                    return self._json({"ok": False, "message": "UEX lookups are disabled (--no-uex)"})
                cand = str(body.get("token") or "") or None
                if cand and not Settings.valid_secret(cand):
                    return self._json({"ok": False, "message": "that does not look like a token"})
                ok, msg = store.uex.test_token(cand)
                return self._json({"ok": ok, "message": msg})
            if u.path == "/api/shops/refresh":
                if store.uex is None:
                    return self._json({"error": "uex disabled"}, 400)
                ok, msg = store.uex.refresh()
                return self._json({"ok": ok, "message": msg}, 200 if ok else 429)
            if u.path == "/api/demo":
                st = store.settings
                if "pause" in body and not body.get("on") and store.status.get("demo"):
                    store.status["demo_paused"] = bool(body["pause"])
                    return self._json({"ok": True, "paused": store.status["demo_paused"]})
                if body.get("on"):
                    name = str(body.get("file", ""))
                    if not re.fullmatch(r"frames-[0-9-]+\.bin", name) or not (Path(store.out_dir) / name).is_file():
                        return self._json({"error": "unknown recording"}, 400)
                    sp = body.get("speed")
                    sp = sp if sp in (1, 2, 4, 8) else 1
                    store.streams.start_demo(Path(store.out_dir) / name, sp)
                else:
                    store.streams.stop()
                    store.streams.start(st.addr, st.passphrase)
                return self._json({"ok": True, "active": store.status.get("demo")})
            if u.path == "/api/trigger":
                code, obj = do_trigger(store, str(body.get("action", "")), body.get("hold_ms"))
                return self._json(obj, code)
            self._json({"error": "not found"}, 404)

    return H


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--addr", default="127.0.0.1:2942")
    ap.add_argument("--passphrase-file", help="file holding the passphrase (default: env SC_TELEMETRY_PASSPHRASE)")
    ap.add_argument("--http-port", type=int, default=8650)
    ap.add_argument("--out-dir", default=str(HERE / "data"))
    ap.add_argument("--read-only", action="store_true", help="disable the control endpoints entirely")
    ap.add_argument("--no-midi", action="store_true", help="do not open any MIDI device or vJoy")
    ap.add_argument("--no-wiki", action="store_true", help="never contact api.star-citizen.wiki")
    ap.add_argument("--no-uex", action="store_true", help="never contact api.uexcorp.uk (shop prices)")
    ap.add_argument("--game-dir", default=r"C:\Program Files\Roberts Space Industries\StarCitizen\LIVE",
                    help="read for the game build, joystick order and control layouts")
    ap.add_argument("--demo", nargs="?", const="latest", metavar="FILE", help="replay a recorded session (data/frames-*.bin) instead of connecting to the game")
    ap.add_argument("--capture", action="store_true", help="also record raw frames (~tens of MB/hour)")
    args = ap.parse_args()

    settings = Settings(HERE / "config" / "settings.json")
    settings.load()
    settings.addr = args.addr if args.addr != "127.0.0.1:2942" else settings.addr
    if args.passphrase_file:
        settings.passphrase = Path(args.passphrase_file).read_text(encoding="utf-8").strip()
    elif os.environ.get("SC_TELEMETRY_PASSPHRASE", "").strip():
        settings.passphrase = os.environ["SC_TELEMETRY_PASSPHRASE"].strip()
    if os.environ.get("UEX_TOKEN", "").strip():
        settings.uex_token = os.environ["UEX_TOKEN"].strip()

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    store = Store(out / f"events-{stamp}.jsonl")
    store.settings = settings
    capture = Capture(out / f"frames-{stamp}.bin") if args.capture else None
    differ = Differ(store)
    stop = threading.Event()

    store.control_enabled = not args.read_only
    store.prefs = Prefs(HERE / "config" / "prefs.json")
    store.prefs.load()
    if store.control_enabled and store.prefs.armed:
        store.armed_until = arm_deadline(store)  # armed state is remembered between runs
    store.out_dir = out
    store.sticks = Joysticks(out / "joysticks.json", args.game_dir, HERE / "stickmaps")
    if not args.no_midi:
        store.midi = Midi(out / "midi.json", lambda a, h: do_trigger(store, a, h, "midi"), vjoy.VJoy(allowed=store.control_enabled),
                          actions=lambda: store.actions or saved_actions())
        store.midi.start(stop)
    ThreadingHTTPServer.request_queue_size = 64  # the default of 5 refuses connections when the page sends a burst
    srv = ThreadingHTTPServer(("127.0.0.1", args.http_port), make_handler(store, args.http_port))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=stale_watch, args=(store, stop), daemon=True).start()
    if not args.no_wiki:
        store.wiki = WikiCache(HERE / "cache" / "wiki", game_dir=args.game_dir, emit=store.emit)
        threading.Thread(target=wiki_watch, args=(store, stop), daemon=True).start()
    store.hangar = hangar.Store(Path(args.out_dir))
    led = Ledger()
    led.load(out, skip=store.path)
    store.ledger = led  # attached once the old logs are in, before the game connects
    threading.Thread(target=hangar_watch, args=(store, stop), daemon=True).start()
    if not args.no_uex:
        store.uex = UexCache(HERE / "cache" / "uex", emit=store.emit, token=settings.uex_token)
        threading.Thread(target=uex_watch, args=(store, stop), daemon=True).start()
    print(f"events -> {store.path}\nbrowse  -> http://127.0.0.1:{args.http_port}/   (Ctrl+C to stop)")

    store.streams = StreamCtl(store, differ, capture)
    if args.demo:
        files = demo_files(out)
        pick = next((f for f in files if args.demo in ("latest", f["name"])), None)
        if pick is None:
            print("no recording to replay in", out)
            store.streams.start(settings.addr, settings.passphrase)
        else:
            store.streams.start_demo(out / pick["name"], 1)
    else:
        store.streams.start(settings.addr, settings.passphrase)
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    store.streams.stop()
    stop.set()
    if store.midi:
        store.midi.close()
        store.midi.vjoy.configure(False, store.midi.vjoy.id)
    srv.shutdown()
    store.fh.close()


if __name__ == "__main__":
    main()
