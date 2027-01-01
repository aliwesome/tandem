"""The limits the person sets, their allowed ranges, and where they are saved. 0 means no limit
where a range starts at 0, except for core counts, where 0 means none."""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

LEVELS = ("nominal", "fair", "serious", "critical")
MB = 1 << 20

# name: (default, lowest, highest)
RANGES = {
    "phone_cores": (64, 0, 64),      # most iPhone cores at any temperature
    "cores_nominal": (64, 0, 64), "cores_fair": (64, 0, 64), "cores_serious": (2, 0, 64),
    "work_minutes": (0, 0, 240), "rest_minutes": (2, 1, 120),
    "mac_cores": (64, 0, 64), "mac_cpu_max": (0, 0, 99),
    "phone_min_ram_mb": (500, 0, 16000), "mac_min_ram_gb": (0, 0, 256),
    "up_mbps": (0, 0, 10000), "down_mbps": (0, 0, 10000),
    "task_mb": (0, 0, 100000), "session_mb": (0, 0, 10000000), "max_rtt_ms": (0, 0, 10000),
    "task_seconds": (0, 0, 86400), "busy_at": (70, 5, 100),
}
CHOICES = {
    "safeguard": (False, (True, False)),
    "phone_on": (True, (True, False)),
    "low_power_pause": (True, (True, False)),
    "resume_at": ("nominal", ("nominal", "fair")),
    "link": ("cable_first", ("cable_first", "cable", "wifi")),
}
DEFAULTS = {**{k: v[0] for k, v in RANGES.items()}, **{k: v[0] for k, v in CHOICES.items()}, "wifi": ""}
PRESETS = {
    "cool": dict(cores_nominal=3, cores_fair=1, cores_serious=0, resume_at="nominal", work_minutes=10, rest_minutes=3),
    "balanced": {k: DEFAULTS[k] for k in ("cores_nominal", "cores_fair", "cores_serious", "resume_at",
                                          "work_minutes", "rest_minutes")},
    "full": dict(cores_nominal=64, cores_fair=64, cores_serious=64, resume_at="fair", work_minutes=0, rest_minutes=2),
}


def folder() -> Path:
    if os.environ.get("TANDEM_HOME"):
        return Path(os.environ["TANDEM_HOME"])
    return Path.home() / ("Library/Application Support/Tandem" if sys.platform == "darwin" else ".tandem")


def clean(name, value):
    if name == "wifi":
        value = str(value).strip()
        if value and (len(value) > 100 or any(c in value for c in " /@?#")):
            raise ValueError("That isn't an address. Use something like 192.168.1.20.")
        return value
    if name in CHOICES:
        if value not in CHOICES[name][1]:
            raise ValueError(f"{name}: {value!r} isn't one of the choices")
        return value
    if name not in RANGES:
        raise ValueError(f"unknown limit {name}")
    _, lo, hi = RANGES[name]
    value = float(value)
    if not lo <= value <= hi:
        raise ValueError(f"Use a number from {lo} to {hi}.")
    return int(value) if value == int(value) else round(value, 2)


class Limits(dict):
    def __init__(self):
        super().__init__(DEFAULTS)
        self.path = folder() / "settings.json"
        try:
            for k, v in json.loads(self.path.read_text()).items():
                try:
                    self[k] = clean(k, v)
                except (ValueError, TypeError):
                    pass
        except (OSError, ValueError, AttributeError):
            pass

    def change(self, values):
        self.update({k: clean(k, v) for k, v in values.items()})  # all or nothing
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self, indent=1))
        tmp.replace(self.path)


class Meter:
    """Counts one direction's bytes and holds them to a rate."""

    def __init__(self, rate):
        self.rate = rate  # () -> bytes per second, 0 for no limit
        self.total = 0
        self.ready = 0.0
        self.lock = threading.Lock()

    def slice(self):
        r = self.rate()
        return max(1024, min(65536, int(r / 20))) if r else 0

    def passed(self, n):
        r = self.rate()
        with self.lock:
            self.total += n
            if not r:
                self.ready = 0.0
                return
            now = time.monotonic()
            self.ready = max(self.ready, now - 0.05) + n / r
            wait = self.ready - now
        if wait > 0:
            time.sleep(min(wait, 2.0))


class MeteredSocket:
    """Stands in for the phone's socket, so the limit covers everything that crosses the link."""

    def __init__(self, sock, up, down):
        self._sock, self._up, self._down = sock, up, down

    def __getattr__(self, name):
        return getattr(self._sock, name)

    def sendmsg(self, parts):
        cut = self._up.slice()
        n = self._sock.sendmsg([parts[0][:cut]] if cut else parts)
        self._up.passed(n)
        return n

    def recv_into(self, view, n=0):
        cut = self._down.slice()
        got = self._sock.recv_into(view, min(n or len(view), cut) if cut else n)
        self._down.passed(got)
        return got
