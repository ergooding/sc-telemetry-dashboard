"""Credentials entered in the dashboard's Settings tab.

  * Held in memory while the collector runs.
  * Persisted only if the user ticks "remember": on Windows encrypted with DPAPI (bound to the current Windows
    login, unreadable by other users or machines); elsewhere written with owner-only permissions, un-encrypted
    (the UI says so). Nothing is ever logged, returned by the API, or sent anywhere except the game (passphrase)
    and UEX (token).
  * Environment / command-line values still work and take precedence on start-up.
"""
import base64
import json
import os
import re
import sys
from pathlib import Path

ADDR_RE = re.compile(r"^(127\.0\.0\.1|localhost|\[::1\]):\d{1,5}$")
SECRET_RE = re.compile(r"^[\x21-\x7e]{1,200}$")  # printable ASCII, no whitespace


def _dpapi(data, protect):
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, out = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    args = (ctypes.byref(src), "stardeck", None, None, None, 0, ctypes.byref(out)) if protect else \
           (ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out))
    if not fn(*args):
        raise OSError("DPAPI failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


class Settings:
    def __init__(self, path):
        self.path = Path(path)
        self.addr = "127.0.0.1:2942"
        self.passphrase = ""
        self.uex_token = ""
        self.persisted = False
        self.scheme = "dpapi" if sys.platform == "win32" else "file"

    # ------------------------------------------------------------ persistence
    def _enc(self, s):
        if not s:
            return ""
        raw = s.encode()
        return base64.b64encode(_dpapi(raw, True) if self.scheme == "dpapi" else raw).decode()

    def _dec(self, s):
        if not s:
            return ""
        raw = base64.b64decode(s)
        return (_dpapi(raw, False) if self.scheme == "dpapi" else raw).decode()

    def load(self):
        try:
            j = json.loads(self.path.read_text(encoding="utf-8"))
            if j.get("scheme") != self.scheme:
                return False  # saved on another OS / scheme: ignore rather than guess
            self.addr = j.get("addr") or self.addr
            self.passphrase = self._dec(j.get("passphrase", ""))
            self.uex_token = self._dec(j.get("uex_token", ""))
            self.persisted = True
            return True
        except Exception:  # noqa: BLE001
            return False

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"scheme": self.scheme, "addr": self.addr, "passphrase": self._enc(self.passphrase),
                                   "uex_token": self._enc(self.uex_token)}), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)
        self.persisted = True

    def forget(self):
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
        self.persisted = False

    # ------------------------------------------------------------ validation
    @staticmethod
    def valid_addr(a):
        return bool(ADDR_RE.match(a or "")) and 0 < int(a.rsplit(":", 1)[1]) < 65536

    @staticmethod
    def valid_secret(s):
        return bool(SECRET_RE.match(s or ""))
