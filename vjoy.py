"""Output to a vJoy virtual joystick, for what the game's action list cannot do (axes, weapons, autoland).

Off until the player switches it on. Needs the vJoy driver and pyvjoy, both optional.
"""
import base64
import json
import os
import subprocess
import tempfile
import threading

AXIS_MAX = 0x8000
NAME = "vJoy Device"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class VJoy:
    def __init__(self, allowed=True, load=None):
        self.allowed, self.on, self.id = allowed, False, 1
        self.dev, self.error = None, ""
        self.buttons, self.axes, self.timers = {}, {}, {}
        self.lock = threading.RLock()
        self._load = load or self._import

    @staticmethod
    def _import():
        import pyvjoy
        return pyvjoy

    def configure(self, on, dev_id):
        dev_id = int(dev_id) if isinstance(dev_id, (int, float)) and 1 <= dev_id <= 16 else 1
        with self.lock:
            if self.dev is not None and (not on or dev_id != self.id):
                self._drop()
            self.on, self.id = bool(on and self.allowed), dev_id
            if self.on and self.dev is None:
                self._acquire()

    def _acquire(self):
        try:
            v = self._load()
        except Exception:  # noqa: BLE001 -- pyvjoy missing, or it could not find the driver's DLL
            self.error = "the vJoy driver or the pyvjoy package is not installed"
            return
        try:
            self.dev, self.error = v.VJoyDevice(self.id), ""
        except Exception:  # noqa: BLE001
            self.dev, self.error = None, f"could not take vJoy device {self.id}: it is switched off in Windows, not set up, or used by another program"

    def _drop(self):
        for t in self.timers.values():
            t.cancel()
        self.timers.clear()
        d, self.dev = self.dev, None
        try:
            for b, down in self.buttons.items():
                if down:
                    d.set_button(b, 0)
            d._sdk.RelinquishVJD(d.rID)
        except Exception:  # noqa: BLE001
            pass
        self.buttons, self.axes = {}, {}

    def _send(self, fn):
        """One write; if the driver dropped us, take the device again once and retry."""
        for attempt in (0, 1):
            if self.dev is None:
                return
            try:
                fn(self.dev)
                return
            except Exception:  # noqa: BLE001
                self.dev = None
                if attempt == 0:
                    self._acquire()

    def button(self, n, down):
        with self.lock:
            if not self.on:
                return
            t = self.timers.pop(n, None)
            if t:
                t.cancel()
            if not down and not self.buttons.get(n):
                return
            self.buttons[n] = down
            self._send(lambda d: d.set_button(n, 1 if down else 0))

    def pulse(self, n, ms):
        with self.lock:
            self.button(n, True)
            if self.on:
                t = self.timers[n] = threading.Timer(ms / 1000, self.button, (n, False))
                t.daemon = True
                t.start()

    def axis(self, name, v):
        with self.lock:
            if not self.on:
                return
            self.axes[name] = v
            if self.dev is not None:
                usage = getattr(self._load(), "HID_USAGE_" + name)
                self._send(lambda d: d.set_axis(usage, max(1, int(v * AXIS_MAX))))

    def note(self):
        return "vJoy is off" if not self.on else "sent to vJoy" if self.dev is not None else "vJoy is not working"

    def retry(self):
        with self.lock:
            if self.on and self.dev is None:
                self._acquire()

    def view(self):
        return {"allowed": self.allowed, "on": self.on, "id": self.id, "ok": self.dev is not None, "error": self.error if self.on else "",
                "buttons": [b for b, d in self.buttons.items() if d], "axes": {k: round(v, 3) for k, v in self.axes.items()}}


# ---- the Windows device itself. vJoy is a driver: the game sees it whether or not this program runs.
def _ps(script, timeout):
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)


def windows_state():
    """'ok', 'disabled', 'missing', 'fault' or 'unknown'. Read-only, needs no admin rights."""
    try:
        r = _ps(f"Get-PnpDevice -FriendlyName '{NAME}' -ErrorAction SilentlyContinue | Select-Object -First 1 @{{n='s';e={{[string]$_.Status}}}},@{{n='p';e={{[string]$_.Problem}}}} | ConvertTo-Json -Compress", 15)
        if not r.stdout.strip():
            return "missing"
        j = json.loads(r.stdout)
        return "ok" if j["s"] == "OK" else "disabled" if "DISABLED" in j["p"] else "fault"
    except Exception:  # noqa: BLE001
        return "unknown"


def elevated_script(enable, result_path):
    verb, q = "Enable" if enable else "Disable", result_path.replace("'", "''")
    return f"""$r = @{{ ok = $false; error = '' }}
try {{
  $d = Get-PnpDevice -FriendlyName '{NAME}' -ErrorAction Stop | Select-Object -First 1
  {verb}-PnpDevice -InstanceId $d.InstanceId -Confirm:$false -ErrorAction Stop
  $r.ok = $true
}} catch {{ $r.error = $_.Exception.Message }}
$r | ConvertTo-Json -Compress | Set-Content -LiteralPath '{q}' -Encoding ASCII"""


def set_windows_device(enable):
    """Switch the vJoy device on or off in Windows. Only from a click: Windows asks the player for admin approval."""
    fd, path = tempfile.mkstemp(prefix="vjoy_", suffix=".json")
    os.close(fd)
    try:
        enc = base64.b64encode(elevated_script(enable, path).encode("utf-16-le")).decode()
        r = _ps("$ErrorActionPreference='Stop'; Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden "
                f"-ArgumentList '-NoProfile','-NonInteractive','-EncodedCommand','{enc}'", 120)
        text = open(path, encoding="ascii").read().strip()
        if text:
            return json.loads(text)
        return {"ok": False, "error": "Windows did not give admin approval" if r.returncode else "no answer from Windows"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timed out waiting for admin approval"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:200]}
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
