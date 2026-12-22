"""python -m unittest discover tests   (no game, MIDI gear or vJoy needed)"""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import joysticks as js  # noqa: E402
import midi  # noqa: E402
import vjoy  # noqa: E402

ACTS = [{"name": n, "holdable": n == "v_invoke_ping"} for n in ("v_atc_request", "v_vtol_toggle", "v_invoke_ping", "v_eject")]


class FakeDev:
    rID = 1

    def __init__(self, lib):
        self.lib, self._sdk = lib, lib

    def set_button(self, n, v):
        if self.lib.broken:
            self.lib.broken = False
            raise RuntimeError("lost")
        self.lib.log.append((n, v))

    def set_axis(self, a, v):
        self.lib.log.append((a, v))


class FakeLib:
    HID_USAGE_X = "X"

    def __init__(self):
        self.log, self.broken, self.taken = [], False, 0

    def VJoyDevice(self, _id):
        self.taken += 1
        return FakeDev(self)

    def RelinquishVJD(self, _id):
        self.taken -= 1


class MidiCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.now, self.sent, self.reply, self.lib = 100.0, [], (200, {"status": "OK"}), FakeLib()
        self.m = self.make()

    def make(self):
        def trigger(a, h):
            self.sent.append((a, h))
            return self.reply
        return midi.Midi(Path(self.dir.name) / "midi.json", trigger, vjoy.VJoy(load=lambda: self.lib), lambda: ACTS, clock=lambda: self.now)

    def act(self, name="v_atc_request", num=20, press="down", **kw):
        return self.m.save_map({"src": {"kind": "cc", "ch": 0, "num": num}, "press": press, "out": {"type": "action", "action": name, **kw}})

    def cc(self, num, val, dt=1.0):
        self.now += dt
        self.m.feed([0xB0, num, val])
        n = 0
        while not self.m.jobs.empty():
            self.m.work_one(0)
            n += 1
        return n

    def last(self):
        return [h["result"] for h in self.m.view()["recent"][-1]["hits"]]

    def test_starts_empty_and_sends_nothing(self):
        self.cc(20, 127)
        self.assertEqual((self.m.maps, self.sent), ([], []))

    def test_momentary_press_sends_once(self):
        self.act()
        self.cc(20, 127)
        self.cc(20, 0)
        self.assertEqual(self.sent, [("v_atc_request", 0)])

    def test_alternating_switch_sends_on_every_press(self):
        self.act(press="any")
        for v in (127, 0, 127):
            self.cc(20, v)
        self.assertEqual(len(self.sent), 3)

    def test_fader_cannot_machine_gun(self):
        self.act(press="any")
        for v in range(0, 128):
            self.cc(20, v, dt=.05)
        self.assertEqual(len(self.sent), 1)

    def test_one_press_one_action(self):
        self.act()
        with self.assertRaises(ValueError):
            self.act("v_vtol_toggle")

    def test_danger_needs_second_press(self):
        self.act("v_eject")
        self.cc(20, 127)
        self.assertEqual((self.sent, self.last()), ([], ["press again to confirm"]))
        self.cc(20, 127, dt=5)
        self.assertEqual(self.sent, [])
        self.cc(20, 127)
        self.assertEqual(len(self.sent), 1)

    def test_late_press_is_dropped(self):
        self.act()
        self.m.feed([0xB0, 20, 127])
        self.now += 3
        self.assertEqual(self.m.work_one(0), "skipped: too late")
        self.assertEqual(self.sent, [])

    def test_refusal_is_shown(self):
        self.act()
        self.reply = (403, {"error": "controls are not armed"})
        self.cc(20, 127)
        self.assertEqual(self.last(), ["controls are not armed"])

    def test_learning_sends_nothing(self):
        self.act()
        self.m.learn(True)
        self.cc(20, 127)
        self.assertEqual(self.sent, [])
        self.cc(20, 127, dt=midi.LEARN + 1)
        self.assertEqual(len(self.sent), 1)

    def test_validation(self):
        for name, kw in (("nope", {}), ("v_atc_request", {"hold_ms": 500}), ("v_invoke_ping", {"hold_ms": 99999})):
            with self.assertRaises(ValueError):
                self.act(name, **kw)
        self.act("v_invoke_ping", hold_ms=500)

    def test_vjoy_off_until_switched_on(self):
        self.m.save_map({"src": {"kind": "cc", "ch": 1, "num": 7}, "out": {"type": "axis", "axis": "X", "low": 6, "high": 5}})
        self.cc(7, 127)
        self.assertEqual((self.lib.log, self.last()), ([], ["vJoy is off"]))
        self.m.vjoy.configure(True, 1)
        for v in (0, 7, 64, 127):
            self.cc(7, v)
        vals = [v for _, v in self.lib.log]
        self.assertEqual((vals[0], vals[1], vals[3]), (1, 1, 0x8000))
        self.assertTrue(1 < vals[2] < 0x8000)

    def test_vjoy_buttons_release(self):
        self.m.vjoy.configure(True, 1)
        a = self.m.save_map({"src": {"kind": "note", "ch": 0, "num": 5}, "out": {"type": "button", "button": 3, "mode": "hold"}})
        self.m.feed([0x90, 5, 100])
        self.m.delete_map(a["id"])
        self.assertEqual(self.lib.log, [(3, 1), (3, 0)])
        self.lib.log.clear()
        self.m.vjoy.pulse(4, 30)
        time.sleep(.15)
        self.assertEqual(self.lib.log, [(4, 1), (4, 0)])
        self.lib.broken = True
        self.m.vjoy.button(6, True)
        self.assertEqual(self.lib.log[-1], (6, 1))  # taken again after the driver dropped us

    def test_import_keeps_mappings_as_vjoy(self):
        old = {"mappings": [{"label": "Pedal", "midi": {"type": "control_change", "channel": 1, "control": 7}, "output": {"type": "axis", "axis_id": "X", "deadzone": .06, "deadzone_high": .05, "step": 5}},
                            {"label": "A", "midi": {"type": "control_change", "channel": 0, "control": 20}, "output": {"type": "button", "button_id": 2, "mode": "pulse", "pulse_ms": 125}}]}
        self.assertEqual((self.m.import_old(old), self.m.import_old(old)), (2, 0))
        self.assertEqual([m["out"]["type"] for m in self.m.maps], ["axis", "button"])
        self.assertEqual(self.make().maps, self.m.maps)  # survives a restart
        self.act()
        self.assertEqual(len(self.m.view()["twice"]), 2)

    def test_port_name_number_changes(self):
        self.assertEqual(midi.Midi.find(["Focusrite USB MIDI 0", "FBV Express Mk II 2"], "FBV Express Mk II 1"), 1)
        self.assertIsNone(midi.Midi.find(["Focusrite USB MIDI 0"], "FBV Express Mk II 1"))


L, R, V = ("0201231D-0000-0000-0000-504944564944", "0200231D-0000-0000-0000-504944564944", "BEAD1234-0000-0000-0000-504944564944")


def layout(*devs, empty=()):
    o = "".join(f' <options type="joystick" instance="{n}" Product=" Stick  {g[:4]}   {{{g}}}">\r\n </options>\r\n' for n, g in devs)
    o += "".join(f' <options type="joystick" instance="{n}"/>\r\n' for n in empty)
    acts = "".join(f'  <action name="v_a{n}"><rebind input="js{n}_button1+js{n}_button12" multiTap="2"/></action>\r\n' for n, _ in devs)
    return f'<ActionMaps>\r\n <options type="keyboard" instance="1" Product="Keyboard"/>\r\n{o} <actionmap name="m">\r\n{acts}  <action name="js1_name"><rebind input="kb1_a"/></action>\r\n </actionmap>\r\n</ActionMaps>\r\n'


class StickCase(unittest.TestCase):
    def test_renumber_moves_options_and_inputs(self):
        self.assertEqual(js.renumber(layout((1, L), (2, R)), [{"guid": L, "n": 2}, {"guid": R, "n": 1}]).replace("v_a1", "T").replace("v_a2", "v_a1").replace("T", "v_a2").count("js2_button12"), 1)
        t = js.renumber(layout((1, L), (2, R)), [{"guid": L, "n": 2}, {"guid": R, "n": 1}])
        self.assertEqual({d["guid"]: d["n"] for d in js.devices_in(t)}, {L: 2, R: 1})
        self.assertIn('name="v_a1"><rebind input="js2_button1+js2_button12"', t)
        self.assertIn('type="keyboard" instance="1"', t)
        self.assertIn('name="js1_name"', t)

    def test_renumber_never_shares_a_number(self):
        t = js.renumber(layout((1, L), (2, V), (3, R), empty=(4,)), [{"guid": L, "n": 1}, {"guid": R, "n": 2}])
        self.assertEqual({d["guid"]: d["n"] for d in js.devices_in(t)}, {L: 1, R: 2, V: 3})
        t = js.renumber(layout((1, L), (2, R), empty=(3,)), [{"guid": R, "n": 3}])
        self.assertEqual(sorted(int(m.group(2)) for o in js.OPTIONS.finditer(t) for m in [js.INSTANCE.search(o.group(0))]), [1, 2, 3])

    def test_renumber_round_trip_and_no_change(self):
        a = layout((1, L), (10, R))
        b = js.renumber(a, [{"guid": L, "n": 10}, {"guid": R, "n": 1}])
        self.assertEqual(js.renumber(b, [{"guid": L, "n": 1}, {"guid": R, "n": 10}]), a)
        self.assertIsNone(js.renumber(a, [{"guid": L, "n": 1}]))

    def test_order_comes_from_profile_not_log(self):
        prof = js.devices_in(layout((1, R), (2, L), (3, V)))
        log = js.connected_in(f"<t1> - Connected joystick0:  Left    {{{L}}}\n<t2> - Connected joystick1:  Right  {{{R}}}\n")
        order = js.actual_order(prof, log)
        self.assertEqual({d["guid"]: d["n"] for d in order}, {R: 1, L: 2})
        want = [{"guid": L, "name": "", "n": 1}, {"guid": R, "name": "", "n": 2}, {"guid": V, "name": "", "n": 3}]
        self.assertEqual(sorted(r["state"] for r in js.compare(want, order)), ["missing", "moved", "moved"])
        self.assertEqual(js.swaps(want, order), ["pp_resortdevices joystick 2 1"])

    def test_files(self):
        with tempfile.TemporaryDirectory() as d:
            g, d = Path(d) / "LIVE", Path(d)
            (g / js.MAPPINGS).mkdir(parents=True)
            (g / js.PROFILE).parent.mkdir(parents=True)
            active = layout((1, R), (2, L)).encode()
            (g / js.PROFILE).write_bytes(active)
            src = b"\xef\xbb\xbf" + layout((1, L), (2, R)).encode()
            (g / js.MAPPINGS / "layout_x_exported.xml").write_bytes(src)
            (g / "Game.log").write_text(f"<t1> - Connected joystick0:  Left    {{{L}}}\n")
            j = js.Joysticks(d / "j.json", str(g), d)
            self.assertEqual((j.status()["wrong"], j.status()["set"]), (0, False))
            with open(g / "Game.log", "a") as f:
                f.write(f"noise\n<t2> - Connected joystick1:  Right    {{{R}}}\n")
            self.assertEqual([r["guid"] for r in j.status()["rows"]], [R, L])
            j.set_want([{"guid": R, "name": "R", "n": 1}, {"guid": L, "name": "L", "n": 2}])
            self.assertEqual(j.status()["wrong"], 0)
            for bad in ("../../x.xml", "active", "nope.xml"):
                with self.assertRaises(ValueError):
                    j.fix(bad)
            r = j.fix("layout_x_exported.xml")
            self.assertEqual(r["command"], "pp_rebindkeys layout_x_fixed")
            j.fix("layout_x_exported.xml")
            self.assertEqual(len(list((d / "layout-backups").iterdir())), 1)
            out = (g / js.MAPPINGS / "layout_x_fixed.xml").read_bytes()
            self.assertTrue(out.startswith(b"\xef\xbb\xbf") and out.count(b"\r\n") == src.count(b"\r\n"))
            self.assertEqual((g / js.MAPPINGS / "layout_x_exported.xml").read_bytes(), src)
            self.assertEqual((g / js.PROFILE).read_bytes(), active)
            s = j.sticks("active")
            self.assertEqual([i["action"] for i in s["devices"][0]["inputs"]["button12"]], ["v_a1"])
            with self.assertRaises(ValueError):
                j.set_want([{"guid": R, "n": 1}, {"guid": L, "n": 1}])


if __name__ == "__main__":
    unittest.main()
