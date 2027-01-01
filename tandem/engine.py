"""Runs work through pocketnode and keeps the numbers the dashboard shows.

pocketnode has no monitoring API, so this reads a few of its internals (nodes, attempts,
the ping message). That is why the launcher pins the exact pocketnode version.
"""
from __future__ import annotations

import base64
import functools
import logging
import os
import threading
import time
from collections import deque

import psutil

from . import jobs, safeguard
from .install import plain
from .limits import LEVELS, MB, Limits, Meter, MeteredSocket, PRESETS

POLICIES = ("share", "pressure", "phone", "mac")


MODELS = {"iPhone14,2": "iPhone 13 Pro", "iPhone14,3": "iPhone 13 Pro Max", "iPhone14,4": "iPhone 13 mini",
          "iPhone14,5": "iPhone 13", "iPhone14,7": "iPhone 14", "iPhone14,8": "iPhone 14 Plus",
          "iPhone15,2": "iPhone 14 Pro", "iPhone15,3": "iPhone 14 Pro Max", "iPhone15,4": "iPhone 15",
          "iPhone15,5": "iPhone 15 Plus", "iPhone16,1": "iPhone 15 Pro", "iPhone16,2": "iPhone 15 Pro Max",
          "iPhone17,1": "iPhone 16 Pro", "iPhone17,2": "iPhone 16 Pro Max", "iPhone17,3": "iPhone 16",
          "iPhone17,4": "iPhone 16 Plus", "iPhone17,5": "iPhone 16e"}


class UserError(Exception):
    """A problem the person can fix; its text is a key the page translates."""


class Log(logging.Handler):
    def __init__(self, sink):
        super().__init__()
        self.sink = sink

    def emit(self, record):
        self.sink(record.getMessage())


class Job:
    def __init__(self, id, kind, count, size, policy, fn):
        self.id, self.kind, self.count, self.size, self.policy, self.fn = id, kind, count, size, policy, fn
        self.mac = self.phone = self.failed = self.sent = 0
        self.state = "running"
        self.started, self.ended = time.monotonic(), None
        self.cancelled = False
        self.values, self.error = [], None
        self.futures = set()
        self.done = threading.Event()

    def seconds(self):
        return (self.ended or time.monotonic()) - self.started

    def summary(self):
        value = None
        nums = [v for v in self.values if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if self.kind in ("montecarlo", "matrix") and nums:
            value = f"{sum(nums) / len(nums):.5f}"
        elif self.kind == "primes" and nums:
            value = str(int(sum(nums)))
        elif self.kind == "custom" and self.values:
            value = repr(self.values[-1])[:80]
        return dict(id=self.id, kind=self.kind, count=self.count, policy=self.policy, mac=self.mac,
                    phone=self.phone, failed=self.failed, state=self.state, seconds=round(self.seconds(), 2),
                    value=value, error=self.error)


class Engine:
    def __init__(self, mac_workers=None):
        self.cores = os.cpu_count() or 2
        self.mac_workers = mac_workers
        self.lock = threading.RLock()
        self.switch = threading.Lock()
        self.ex = None
        self.mode = None
        self.limits = Limits()
        self.up = Meter(lambda: self.limits["up_mbps"] * MB)
        self.down = Meter(lambda: self.limits["down_mbps"] * MB)
        self.notes = []           # what Safeguard set, and why
        self.tuned_for = None     # the phone and link it was worked out for
        self.tuning = threading.Lock()
        self.ping_mark = 0
        self.cooling = False      # paused by temperature until it is back at resume_at
        self.busy_since = None    # the phone has been working without a break since
        self.rest_until = 0.0
        self.wifi_source = None
        self.jobs = deque(maxlen=12)
        self.recent = deque(maxlen=60)
        self.events = deque(maxlen=40)
        self.tiles = {}
        self.tiles_job = None
        self.series = deque(maxlen=120)
        self.compare = None
        self.totals = {"mac": 0, "phone": 0}
        self.moved_from = 0  # bytes counted before the session total was last reset
        self.rtt = None
        self.cache = None
        self.cpu = self.mem = 0.0
        self.free = psutil.virtual_memory().available
        self.heat = False
        self._n = 0
        self._usb_gone = 0
        self._stop = False
        log = logging.getLogger("pocketnode")
        log.addHandler(Log(self.event))
        log.setLevel(logging.INFO)
        log.propagate = False
        threading.Thread(target=self._sampler, daemon=True).start()

    def event(self, text):
        self.events.appendleft({"at": time.strftime("%H:%M:%S"), "text": plain(text.replace("pocketnode: ", "", 1))})

    # ------------------------------------------------------------ connection

    def connect(self, mode):
        """mode: "phone" (the real one), "demo" (a stand-in on this Mac) or "off"."""
        import pocketnode as pn
        if mode not in ("demo", "phone", "off"):
            raise UserError("Unknown connection.")
        with self.switch:
            old = self.ex
            self.cancel()
            self.ex = None
            if old:
                old.shutdown(wait=False, cancel_futures=True)
            self.rtt = self.cache = self.wifi_source = None
            self.heat, self.cooling, self.busy_since, self.rest_until, self._usb_gone = False, False, None, 0.0, 0
            # The stand-in runs on this Mac's own cores, so leave it some.
            n = self.mac_workers or (max(1, self.cores // 2) if mode == "demo" else self.cores)
            link = self.limits["link"]
            ex = pn.connect(mac_workers=n, phone=False, simulate_phone=False)
            self._hook(ex)
            self.mode, self.ex = mode, ex
            from pocketnode import sources
            if mode == "demo":
                ex.add_source(sources.SimulatedPhone())
            elif mode == "phone" and link != "wifi":
                ex.add_source(sources.PhoneLink())
            elif mode == "phone" and self.limits["wifi"]:
                self._add_wifi()

    def _add_wifi(self):
        from pocketnode.sources import Address
        a = self.limits["wifi"]
        self.wifi_source = Address(a if ":" in a else a + ":7151")
        self.ex.add_source(self.wifi_source)

    def _hook(self, ex):
        """Put the limits where pocketnode decides: how many tasks a device may hold, what may be
        sent to it, and its socket."""
        on_message, add_node, eligible = ex._on_message, ex._add_node, ex._eligible

        def message(node, msg, bufs):
            if msg.get("t") == "pong" and node.kind == "phone":
                # A reply that waited behind our own data says nothing about the link.
                if isinstance(msg.get("ts"), (int, float)) and self.up.total + self.down.total - self.ping_mark < 262144:
                    self.rtt = (time.monotonic() - msg["ts"]) * 1000
                self.cache = msg.get("store")
            return on_message(node, msg, bufs)

        def added(node):
            own = node.effective_slots
            if node.kind == "phone":
                node.conn.sock = MeteredSocket(node.conn.sock, self.up, self.down)
                node.effective_slots = lambda: self._phone_slots(node, own)[0]
            else:
                node.effective_slots = lambda: self._mac_slots(ex, node, own)
            return add_node(node)

        def allowed(task, node):
            cap = self.limits["task_mb"] * MB
            if cap and node.kind == "phone":
                size = len(task.packed.data) + sum(b.nbytes for b in task.packed.buffers)
                if size > cap:
                    why = f"it sends {size / MB:.1f} MB, over your {self.limits['task_mb']} MB limit per task"
                    if task.placement == "phone":
                        ex._fail(task, RuntimeError(f"Not sent to the iPhone: {why}"))
                    return False, why
            return eligible(task, node)

        ex._on_message, ex._add_node, ex._eligible = message, added, allowed

    def moved(self):
        return self.up.total + self.down.total - self.moved_from

    def _phone_slots(self, node, own=None):
        """(how many tasks the phone may hold now, why it is held back or None)."""
        L, st = self.limits, node.state
        level = st.get("thermal") if st.get("thermal") in LEVELS else "nominal"
        if not node.connected:
            return 0, "Not connected"
        if not L["phone_on"]:
            return 0, "Paused by you"
        if level == "critical":
            return 0, "Paused: too hot"
        if own is not None and st.get("lifecycle") in ("background", "suspending", "inactive-long"):
            return 0, "Paused: open the app on the iPhone"
        if self.cooling:
            return 0, f"Paused: cooling down to {'cool' if L['resume_at'] == 'nominal' else 'warm'}"
        cores = L["cores_" + level]
        if cores == 0:
            return 0, "Paused: temperature limit"
        if time.monotonic() < self.rest_until:
            return 0, f"Resting for {max(1, round(self.rest_until - time.monotonic()))} s"
        if L["low_power_pause"] and st.get("low_power"):
            return 0, "Paused: Low Power Mode is on"
        avail = st.get("avail_mem")
        if L["phone_min_ram_mb"] and avail and avail < L["phone_min_ram_mb"] * MB:
            return 0, "Paused: memory limit"
        if L["session_mb"] and self.moved() >= L["session_mb"] * MB:
            return 0, "Paused: data limit reached"
        if L["max_rtt_ms"] and self.rtt is not None and self.rtt > L["max_rtt_ms"]:
            return 0, "Paused: connection too slow"
        n = min(node.slots, L["phone_cores"], cores)
        if n and st.get("lifecycle") == "background-continued":
            return n, "Slow: open the app on the iPhone"
        return n, None if n else "Paused: 0 cores allowed"

    def _mac_slots(self, ex, node, own):
        L = self.limits
        names = sorted(n.id for n in list(ex.nodes.values()) if n.kind == "mac")
        # Other apps may keep the CPU busy for good, so one core always stays in use: work slows, never hangs.
        if L["mac_cpu_max"] and self.cpu > L["mac_cpu_max"] and node.id in names[1:]:
            return 0
        if L["mac_min_ram_gb"] and self.free < L["mac_min_ram_gb"] * 1024 * MB:
            return 0
        if L["mac_cores"] < self.cores and node.id in names[L["mac_cores"]:]:
            return 0
        return own()

    def _mac_reason(self):
        L = self.limits
        if L["mac_cpu_max"] and self.cpu > L["mac_cpu_max"]:
            return "Slowed: CPU limit"
        if L["mac_min_ram_gb"] and self.free < L["mac_min_ram_gb"] * 1024 * MB:
            return "Holding: memory limit"
        return None if L["mac_cores"] else "Paused: 0 cores allowed"

    def measure(self, node, size=4 * MB):
        """Bytes per second over the link, from one block sent to the phone and back."""
        back, started = threading.Event(), time.monotonic()
        node.source.on_echo = lambda *a: back.set()
        try:
            node.post({"t": "echo", "back": True}, [os.urandom(size)])
            return 2 * size / (time.monotonic() - started) if back.wait(20) else None
        finally:
            del node.source.on_echo

    def _tune_key(self):
        node = self._phone()
        return (node.id, type(node.source).__name__) if node else None

    def apply_safeguard(self):
        """Set every limit from what the devices are and what the link does right now."""
        if not self.tuning.acquire(blocking=False):
            return
        try:
            node, key, rate = self._phone(), self._tune_key(), None
            if self.limits["link"] != "cable_first" and any(j.state == "running" for j in self.jobs):
                raise UserError("Stop the running job before turning Safeguard on.")
            if node:
                # Measured without the old caps, and only while the link is quiet.
                if not node.running:
                    self.limits.update(up_mbps=0, down_mbps=0)
                    rate = self.measure(node)
                rate = rate or node.bandwidth
            link = None if node is None else "wifi" if type(node.source).__name__ == "Address" else "cable"
            vm = psutil.virtual_memory()
            values, notes = safeguard.plan(
                self.cores, vm.total, vm.available,
                node and {"slots": node.slots, "avail": node.state.get("avail_mem")}, link, rate, self.rtt)
            self.set_limits(values, own=True)
            self.limits.change({"safeguard": True})
            self.notes, self.tuned_for = notes, key
        finally:
            self.tuning.release()

    def _retune(self):
        key = self._tune_key()
        if self.limits["safeguard"] and (not self.notes or key and key != self.tuned_for) \
                and not any(j.state == "running" for j in self.jobs):
            def go():
                try:
                    self.apply_safeguard()
                    self.event("Safeguard worked out the limits again for this connection")
                except Exception as e:  # noqa: BLE001
                    self.event(f"Safeguard: {type(e).__name__}: {e}")
            threading.Thread(target=go, daemon=True).start()

    def set_limits(self, values, own=False):
        values = {k: v for k, v in values.items() if k != "safeguard"}
        if not own and set(values) - {"phone_on", "wifi"}:
            values["safeguard"] = False  # changed by hand: no longer Safeguard's settings
        link = any(k in values and values[k] != self.limits[k] for k in ("link", "wifi"))
        if link and any(j.state == "running" for j in self.jobs):
            raise UserError("Stop the running job before changing the connection.")
        try:
            self.limits.change(values)
        except (ValueError, TypeError) as e:
            raise UserError(str(e))
        if "resume_at" in values or any(k.startswith("cores_") for k in values):
            self.cooling = False  # judged again at the next reading
        if "work_minutes" in values or "rest_minutes" in values:
            self.rest_until, self.busy_since = 0.0, None
        if link and self.mode == "phone":
            self.connect("phone")

    def preset(self, name):
        if name not in PRESETS:
            raise UserError("Unknown preset.")
        self.set_limits(PRESETS[name])

    def reset_data(self):
        self.moved_from = self.up.total + self.down.total

    def _watch(self, node):
        """Once a second: temperature pauses, rest breaks and the time limit per task."""
        L, now = self.limits, time.monotonic()
        if node:
            level = node.state.get("thermal")
            i = LEVELS.index(level) if level in LEVELS else 0
            if i == 3 or L["cores_" + LEVELS[i]] == 0:
                self.cooling = i > 0
            elif self.cooling and i <= LEVELS.index(L["resume_at"]):
                self.cooling = False
            if not node.running:
                self.busy_since = None
            elif self.busy_since is None:
                self.busy_since = now
            elif L["work_minutes"] and now - self.busy_since >= L["work_minutes"] * 60:
                self.rest_until, self.busy_since = now + L["rest_minutes"] * 60, None
        ex = self.ex
        if ex and L["task_seconds"]:
            for a in list(ex.attempts.values()):
                if now - a.started > L["task_seconds"] and not a.task.done:
                    ex._fail(a.task, TimeoutError(f"Stopped after your limit of {L['task_seconds']} s per task"))

    def _phone(self):
        ex = self.ex
        return next((n for n in list(ex.nodes.values()) if n.kind == "phone" and n.connected), None) if ex else None

    def _usb(self):
        ex = self.ex
        return next((s for s in ex.sources if type(s).__name__ == "PhoneLink"), None) if ex else None

    def _choose_link(self):
        """Cable first. Wi-Fi only while no phone is on the cable, and dropped when one is."""
        ex, usb = self.ex, self._usb()
        if not (ex and usb and self.limits["wifi"] and self.limits["link"] == "cable_first"):
            return
        node = self._phone()
        if node is not None and node.source is usb:
            self._usb_gone = 0
            self._drop_wifi()
            return
        self._usb_gone += 1
        if self._usb_gone >= 3 and self.wifi_source is None:
            self._add_wifi()

    def _drop_wifi(self):
        src, self.wifi_source = self.wifi_source, None
        if src is None:
            return
        src.stop()
        ex = self.ex
        with ex._cv:
            if src in ex.sources:
                ex.sources.remove(src)
        for n in [*ex.nodes.values(), *ex._gone.values()]:
            if n.source is src:
                n.bye = "moved to the cable"  # so pocketnode doesn't count this as a crash
                n.conn.close()

    def set_heat(self, level):
        """Demo only: make the stand-in report that it is hot, to watch the scheduler back off."""
        node = self._phone()
        if self.mode != "demo" or node is None:
            raise UserError("Only the demo iPhone's temperature can be set.")
        if level not in LEVELS:
            raise UserError("Unknown temperature.")
        self.heat = level
        node.post({"t": "override_state", "state": {"thermal": level}})

    # ------------------------------------------------------------------ work

    def busy(self):
        return self.cpu >= self.limits["busy_at"] or self.mem >= 90

    def run(self, kind, count, size, policy, code=""):
        if policy not in POLICIES:
            raise UserError("Unknown place to run.")
        if self.ex is None:
            raise UserError("Still starting. Try again in a few seconds.")
        if policy == "phone" and self._phone() is None:
            raise UserError("No iPhone is connected.")
        if any(j.state == "running" for j in self.jobs):
            raise UserError("A job is already running. Stop it or wait for it to finish.")
        count, size = max(1, min(5000, int(count))), max(1, min(20, int(size)))
        if kind == "custom":
            try:
                fn = functools.partial(jobs.call_custom, jobs.compile_custom(code))
            except ValueError as e:
                raise UserError("Your code needs a function named task(i)." if str(e) == "no_task" else f"Your code: {e}")
            except Exception as e:  # noqa: BLE001
                raise UserError(f"Your code: {type(e).__name__}: {e}")
        elif kind in jobs.CATALOG:
            fn = jobs.CATALOG[kind]
        else:
            raise UserError("Unknown job.")
        if kind == "fractal":
            count = jobs.COLS * jobs.ROWS
        with self.lock:
            self._n += 1
            job = Job(self._n, kind, count, size, policy, fn)
            if kind == "fractal":
                self.tiles, self.tiles_job = {}, job.id
            self.jobs.appendleft(job)
        threading.Thread(target=self._feed, args=(job, self.ex), daemon=True).start()
        return job

    def _feed(self, job, ex):
        """Submit the work. pocketnode gives the phone a task only when the queue is long enough that
        the phone would finish it sooner, so the queue has to be real: everything at once, except in
        "pressure" mode, where tasks go in gradually and each is placed by how busy the Mac is then."""
        gate = threading.Condition()
        deep = 4 if job.policy == "pressure" else 5000

        def finished(i, fut):
            self._finished(job, i, fut)
            with gate:
                job.futures.discard(fut)
                gate.notify()

        try:
            for i in range(job.count):
                with gate:
                    while len(job.futures) >= ex.total_slots() * deep and not job.cancelled:
                        gate.wait(0.2)
                if job.cancelled:
                    break
                where = {"share": "auto", "phone": "phone", "mac": "mac"}.get(job.policy) \
                    or ("auto" if self.busy() else "mac")
                fut = ex.on(where).submit(job.fn, i, job.size)
                with gate:
                    job.futures.add(fut)
                job.sent += 1
                fut.add_done_callback(functools.partial(finished, i))
            with gate:
                while job.futures and not (job.cancelled and self.ex is not ex):
                    gate.wait(0.2)
        except Exception as e:  # noqa: BLE001
            job.error = f"{type(e).__name__}: {e}"
        job.ended = time.monotonic()
        job.state = "stopped" if job.cancelled else "failed" if job.error and not (job.mac + job.phone) else "done"
        job.done.set()

    def _finished(self, job, i, fut):
        if fut.cancelled():
            return
        p = fut.placement
        where = "phone" if p.kind == "phone" else "mac"
        exc = fut.exception()
        with self.lock:
            if exc is not None:
                job.failed += 1
                job.error = f"{type(exc).__name__}: {exc}"[:300]
            else:
                value = fut.result()
                setattr(job, where, getattr(job, where) + 1)
                self.totals[where] += 1
                if job.kind == "fractal":
                    if job.id == self.tiles_job:
                        self.tiles[i] = (where, base64.b64encode(value).decode())
                else:
                    job.values.append(value)
            self.recent.appendleft(dict(job=job.id, kind=job.kind, i=i, where=where, ok=exc is None,
                                        reason=p.reason, seconds=round(p.seconds, 3), sent=p.transfer_bytes,
                                        at=time.strftime("%H:%M:%S")))

    def _cancel(self, job):
        if job.state == "running":
            job.cancelled = True
            for f in list(job.futures):
                f.cancel()

    def cancel(self):
        if self.compare and self.compare["state"] == "running":
            self.compare["state"] = "stopped"
        for j in list(self.jobs):
            self._cancel(j)

    def start_compare(self, kind, count, size, code=""):
        if self._phone() is None:
            raise UserError("No iPhone is connected.")
        first = self.run(kind, count, size, "mac", code)
        cmp = self.compare = dict(state="running", kind=kind, count=first.count, mac=None, both=None, demo=self.mode == "demo")

        def go():
            try:
                first.done.wait()
                if cmp["state"] != "running" or first.state != "done":
                    cmp["state"] = "stopped"
                    return
                cmp["mac"] = round(first.seconds(), 2)
                second = self.run(kind, count, size, "share", code)
                second.done.wait()
                if second.state == "done" and cmp["state"] == "running":
                    cmp.update(both=round(second.seconds(), 2), phone_tasks=second.phone, state="done")
                else:
                    cmp["state"] = "stopped"
            except Exception as e:  # noqa: BLE001
                cmp.update(state="stopped", error=str(e))

        threading.Thread(target=go, daemon=True).start()

    # -------------------------------------------------------------- readings

    def _sampler(self):
        psutil.cpu_percent()
        last, net = dict(self.totals), (0, 0)
        while not self._stop:
            time.sleep(1.0)
            try:
                self.cpu = 0.5 * self.cpu + 0.5 * psutil.cpu_percent()
                vm = psutil.virtual_memory()
                self.mem, self.free = vm.percent, vm.available
                self._choose_link()
                node = self._phone()
                if node is None:
                    self.rtt = self.cache = None
                else:
                    self.ping_mark = self.up.total + self.down.total
                    node.post({"t": "ping", "ts": time.monotonic()})
                self._watch(node)
                self._retune()
                now, sent = dict(self.totals), (self.up.total, self.down.total)
                self.series.append(dict(mac=now["mac"] - last["mac"], phone=now["phone"] - last["phone"],
                                        cpu=round(self.cpu, 1),
                                        up=sent[0] - net[0], down=sent[1] - net[1],
                                        heat=(LEVELS.index(node.state.get("thermal")) if node and
                                              node.state.get("thermal") in LEVELS else None),
                                        avail=(node.state.get("avail_mem") if node else None)))
                last, net = now, sent
            except Exception as e:  # noqa: BLE001 - one bad reading must not end monitoring
                self.event(f"monitor: {type(e).__name__}: {e}")

    def snapshot(self, tiles_seen=0, tiles_job=None):
        ex, node = self.ex, self._phone()
        nodes = list(ex.nodes.values()) if ex else []
        vm = psutil.virtual_memory()
        mac_nodes = [n for n in nodes if n.kind == "mac" and n.connected]
        out = dict(mode=self.mode, limits=dict(self.limits), notes=self.notes if self.limits["safeguard"] else [], pressure=self.busy(), heat=self.heat,
                   mac=dict(cpu=round(self.cpu), mem=round(vm.percent), total=vm.total, free=vm.available,
                            slots=len(mac_nodes), usable=sum(n.effective_slots() for n in mac_nodes),
                            held=self._mac_reason(),
                            running=[a for n in mac_nodes for a in list(n.running)]),
                   phone=None, status=None, moved=self.moved(), queued=0, totals=dict(self.totals))
        if ex:
            out["queued"] = sum(1 for t in list(ex.queue) if t.queued and not t.done)
        if node:
            st, h = node.state, node.hello
            usable, held = self._phone_slots(node, True)
            out["phone"] = dict(
                name=MODELS.get(node.name, node.name), model=h.get("model"), slots=node.slots, usable=usable, held=held,
                running=list(node.running), link="demo" if self.mode == "demo" else
                "usb" if node.source is self._usb() else "wifi",
                rtt=round(self.rtt, 1) if self.rtt is not None else None, 
                thermal=st.get("thermal"), low_power=st.get("low_power"),
                lifecycle=st.get("lifecycle"), avail=st.get("avail_mem"), memory=h.get("memory") or None,
                cache=(self.cache or {}).get("bytes"), packages=len(h.get("packages", {})))
        elif self.mode == "phone":
            usb = self._usb()
            out["status"] = plain(self.wifi_source.status if self.wifi_source else usb.status if usb else "no Wi-Fi address yet")
        with self.lock:
            out.update(jobs=[j.summary() for j in self.jobs], recent=list(self.recent)[:30],
                       events=list(self.events)[:20], series=list(self.series), compare=self.compare)
            items = list(self.tiles.items())
            start = tiles_seen if tiles_job == self.tiles_job else 0
            out["tiles"] = dict(job=self.tiles_job, start=start, n=len(items),
                                items=[[i, w, d] for i, (w, d) in items[start:]])
        return out

    def close(self):
        self._stop = True
        self.cancel()
        if self.ex:
            self.ex.shutdown(wait=False, cancel_futures=True)
