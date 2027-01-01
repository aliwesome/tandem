"""Works out every limit from what the two devices report and what the link measures."""
from __future__ import annotations

from .limits import MB


def _round(x, step):
    return int(x // step * step)


def plan(mac_cores, mac_total, mac_free, phone=None, link=None, rate=None, rtt=None):
    """(values, notes). Sizes in bytes, rate in bytes/s, rtt in ms. phone: dict(slots, avail)."""
    v, notes = {}, []

    def put(why, **kw):
        v.update(kw)
        notes.append([list(kw), why])

    n = phone["slots"] if phone else 6
    warm = max(1, n // 2)
    put(f"All {n} iPhone cores while it's cool, {warm} when warm, and a full stop when hot.",
        phone_cores=n, cores_nominal=n, cores_fair=warm, cores_serious=0)
    put("After a heat pause it starts again once back to warm, at the reduced core count.", resume_at="fair")
    put("A 2 minute break after every 15 minutes of nonstop work, so heat doesn't build up.",
        work_minutes=15, rest_minutes=2)
    spare = 2 if mac_cores >= 8 else 1 if mac_cores >= 2 else 0
    put(f"{mac_cores - spare} of {mac_cores} Mac cores, which leaves {spare} for your other apps.",
        mac_cores=mac_cores - spare)
    put("Above 90% CPU the Mac runs one task at a time, leaving room for your other apps. The iPhone starts helping above 70%.", mac_cpu_max=90, busy_at=70)
    want = max(1.0, min(6.0, 0.15 * mac_total / (1024 * MB)))
    keep = max(0.5, round(min(want, 0.6 * mac_free / (1024 * MB)) * 2) / 2)
    put(f"Keeps {keep:g} GB of Mac memory free, out of {mac_free / (1024 * MB):.1f} GB free now.", mac_min_ram_gb=keep)
    avail = phone and phone.get("avail")
    floor = max(500, min(2000, _round(0.25 * avail / MB, 50))) if avail else 500
    put(f"Keeps {floor} MB in reserve on the iPhone, " +
        (f"a quarter of the {avail / (1024 * MB):.1f} GB iOS gives the app." if avail else "a safe minimum until it reports its memory."),
        phone_min_ram_mb=floor)
    put("Cable first, Wi-Fi only when the cable is out.", link="cable_first")
    if link == "wifi" and rate:
        cap = max(0.5, round(0.8 * rate / MB, 1))
        put(f"Uses at most {cap:g} MB/s, 80% of the {rate / MB:.1f} MB/s measured, so your Wi-Fi stays usable.",
            up_mbps=cap, down_mbps=cap)
    else:
        put("No speed limit on the cable, because nothing else uses it.", up_mbps=0, down_mbps=0)
    size = 10 * (rate or 30 * MB) / MB
    if avail:
        size = min(size, avail / 8 / MB)
    size = max(10, min(2000, _round(size, 10)))
    put(f"At most {size} MB per task, which takes about 10 seconds to send or an eighth of the iPhone's memory, whichever is less."
        if avail else f"At most {size} MB per task, which takes about 10 seconds to send.", task_mb=size)
    put("No total data limit, because traffic stays between your two devices.", session_mb=0)
    base, times = (150, 5) if link == "wifi" else (50, 10)
    delay = max(base, int(round((rtt or 0) * times, -1)))
    put(f"Pauses if the delay passes {delay} ms" + (f" (now {rtt:.1f} ms)." if rtt is not None else "."), max_rtt_ms=delay)
    put("Pauses in Low Power Mode, and stops any single task after 10 minutes.", low_power_pause=True, task_seconds=600)
    return v, notes
