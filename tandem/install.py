"""Putting the app on the iPhone. Apple lets a QR code install an app directly only from a paid
developer account over trusted HTTPS, so here the code opens a page on the iPhone whose button
makes this Mac build, sign and install the app, with the steps shown on both screens."""
from __future__ import annotations

import json
import os
import re
import secrets
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STEPS = [("mac", "Check this Mac"), ("account", "Apple account"), ("phone", "Find the iPhone"),
         ("build", "Build and install"), ("open", "Open the app"), ("test", "Test it")]
WEB = Path(__file__).parent / "web"


def lan_address():
    if sys.platform == "darwin":
        for i in ("en0", "en1"):
            r = subprocess.run(["ipconfig", "getifaddr", i], capture_output=True, text=True)
            if r.stdout.strip():
                return r.stdout.strip()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # sends nothing; only picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def plain(text):
    """pocketnode's own messages, in this app's names."""
    for a, b in (("the pocketnode app", "the Tandem app"), ("run `pocketnode setup` again", "choose Install again"),
                 ("`pocketnode setup` picks up", "installing again picks up"),
                 ("`pocketnode setup`", "Install on iPhone"), ("`pocketnode app install`", "Install on iPhone")):
        text = text.replace(a, b)
    return text


class PageServer(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        # The standard one also looks up this Mac's network name, which can take half a minute.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Installer:
    def __init__(self, engine, command=None):
        self.engine = engine
        self.command = command or [sys.executable, "-m", "tandem.phone_install"]
        self.lock = threading.RLock()
        self.proc = self.server = self.url = self.svg = self.phone_ip = None
        self.wifi = self.no_network = False
        self.opts = {}
        self.clear("idle")

    def clear(self, state):
        self.state, self.step, self.action, self.detail, self.error = state, None, None, None, None
        self.teams, self.needs_download = None, False
        self.log = deque(maxlen=400)

    # ------------------------------------------------------------- QR page

    def open_page(self):
        with self.lock:
            if self.server:
                return
            ip = lan_address()
            self.no_network = not ip
            if not ip:
                return
            import segno
            token = secrets.token_urlsafe(9)
            self.server = PageServer((ip, 0), self._handler(f"/{token}"))
            self.url = f"http://{ip}:{self.server.server_port}/{token}"
            self.svg = segno.make(self.url, error="m").svg_inline(scale=5, border=2, omitsize=True, dark="#000", light="#fff")
            threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close_page(self):
        with self.lock:
            s, self.server, self.url, self.svg = self.server, None, None, None
        if s:
            threading.Thread(target=lambda: (s.shutdown(), s.server_close()), daemon=True).start()

    def _handler(self, base):
        me = self

        class Page(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, body, ctype="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == base:
                    if "iPhone" in self.headers.get("User-Agent", ""):
                        me.phone_ip = self.client_address[0]
                    return self.reply(200, (WEB / "phone.html").read_bytes(), "text/html; charset=utf-8")
                if self.path == base + "/status":
                    return self.reply(200, json.dumps(me.public()).encode())
                self.reply(404, b"{}")

            def do_POST(self):
                if self.path != base + "/install":
                    return self.reply(404, b"{}")
                me.start(**me.opts)
                self.reply(200, b"{}")

        return Page

    # ----------------------------------------------------------- the install

    def start(self, wifi=None, downloads=False, team=None):
        with self.lock:
            if self.state == "running":
                return
            if wifi is not None:
                self.wifi = bool(wifi)
            self.clear("running")
            self.step = "mac"
        threading.Thread(target=self._run, args=(downloads, team), daemon=True).start()

    def _run(self, downloads, team):
        code = 1
        try:
            self.engine.connect("off")  # two programs talking to the phone would get in each other's way
            cmd = [*self.command, *(["--wifi"] if self.wifi else []), *(["--downloads"] if downloads else []),
                   *(["--team", team] if team else [])]
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                         errors="replace", stdin=subprocess.DEVNULL, start_new_session=True)
            if self.state != "running":  # cancelled while it was starting
                self._kill()
            for line in self.proc.stdout:
                self._line(line.rstrip("\n"))
            code = self.proc.wait()
        except Exception as e:  # noqa: BLE001
            self.error = f"{type(e).__name__}: {e}"
        with self.lock:
            self.proc = None
            self.action = None
            if self.state == "running":
                self.state = "done" if code == 0 else "choose" if self.teams else "failed"
            if self.state == "done" and self.wifi and self.phone_ip:
                try:
                    self.engine.set_limits({"wifi": self.phone_ip})
                except Exception:  # noqa: BLE001
                    pass
        try:
            self.engine.connect("phone")
        except Exception as e:  # noqa: BLE001
            self.engine.event(f"{type(e).__name__}: {e}")

    def _line(self, line):
        if not line.startswith("@"):
            if line.strip():
                self.log.append(line)
                self.detail = plain(line.strip())[:160]
            return
        m = json.loads(line[1:])
        if "step" in m:
            self.step, self.action, self.detail = m["step"], None, None
        if "detail" in m:
            self.detail = m["detail"]
        if "teams" in m:
            self.teams = m["teams"]
        if "say" not in m:
            return
        t = plain(m["say"])
        if not t.strip():
            return
        self.log.append(t)
        s = re.sub(r"^\s*to fix: ", "", t)
        if s != t:
            self.action = s
        elif t.startswith("  now: "):
            self.action = t.split("To fix: ", 1)[-1]
        elif t.startswith("  done:"):
            self.action = None
        elif self.step == "open":
            if "answers" in t:
                self.action = None
            elif re.search(r"on the phone|unlock|trust|open the", t, re.I) and "waiting" not in t:
                self.action = t.strip()
        elif t.startswith("stopped: "):
            if not self.error:
                self.error = t[9:]
            self.needs_download = "iOS platform" in t
        elif "failed: " in t:
            self.error = t.strip()
        elif self.step == "test" and "FAIL" in t:
            self.error = "The app is installed, but part of its test failed. Details are in the log."
        if self.action:
            self.action = self.action[:1].upper() + self.action[1:]

    def _kill(self):
        p = self.proc
        if p and p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:
                pass

    def cancel(self):
        with self.lock:
            if self.state == "running":
                self.state = "stopped"
        self._kill()

    def public(self):
        ids = [s for s, _ in STEPS]
        at = ids.index(self.step) if self.step in ids else -1
        return dict(state=self.state, action=self.action, detail=self.detail, error=self.error,
                    steps=[dict(name=n, state="done" if self.state == "done" or i < at else
                                "now" if i == at and self.state == "running" else
                                "bad" if i == at and self.state == "failed" else "todo")
                           for i, (_, n) in enumerate(STEPS)])

    def status(self):
        return {**self.public(), "url": self.url, "no_network": self.no_network, "svg": self.svg, "teams": self.teams, "wifi": self.wifi,
                "needs_download": self.needs_download, "log": list(self.log)[-60:]}

    def close(self):
        self.cancel()
        self.close_page()
