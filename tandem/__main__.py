"""Local server and window. Listens on this Mac only, and every request needs a one-time key,
because the page can run Python code."""
from __future__ import annotations

import argparse
import hmac
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .engine import Engine, UserError
from .install import Installer, PageServer

WEB = Path(__file__).parent / "web"


def make_handler(engine, installer, key):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def reply(self, code, body=b"", ctype="application/json; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def allowed(self, given):
            host = self.headers.get("Host", "")
            return host in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}") \
                and hmac.compare_digest((given or "").encode(), key.encode())

        def do_GET(self):
            u = urlsplit(self.path)
            q = parse_qs(u.query)
            if u.path == "/icon.png":
                return self.reply(200, (WEB / "icon.png").read_bytes(), "image/png")
            if not self.allowed(q.get("key", [""])[0]):
                return self.reply(403, b'{"error":"forbidden"}')
            if u.path == "/":
                return self.reply(200, (WEB / "index.html").read_bytes(), "text/html; charset=utf-8")
            if u.path != "/events":
                return self.reply(404, b"{}")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            seen, job = 0, None
            try:
                while True:
                    s = engine.snapshot(seen, job)
                    s["install"] = installer.status()
                    seen, job = s["tiles"]["n"], s["tiles"]["job"]
                    self.wfile.write(b"data: " + json.dumps(s).encode() + b"\n\n")
                    self.wfile.flush()
                    time.sleep(0.4)
            except OSError:
                pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > 200_000:
                self.close_connection = True
                return self.reply(413, b"{}")
            raw = self.rfile.read(n)
            if not self.allowed(self.headers.get("X-Key")):
                return self.reply(403, b'{"error":"forbidden"}')
            try:
                d = json.loads(raw or b"{}")
                act = self.path
                if act.startswith("/install") or act == "/connect":
                    if installer.state == "running" and act not in ("/install/cancel", "/install/close", "/install/open"):
                        raise UserError("The iPhone app is being installed. Wait for it or cancel it first.")
                if act == "/connect":
                    engine.connect(d.get("mode"))
                elif act == "/run":
                    engine.run(d["kind"], d["count"], d["size"], d["policy"], d.get("code", ""))
                elif act == "/compare":
                    engine.start_compare(d["kind"], d["count"], d["size"], d.get("code", ""))
                elif act == "/cancel":
                    engine.cancel()
                elif act == "/limits":
                    engine.set_limits(d)
                elif act == "/preset":
                    engine.preset(d.get("name"))
                elif act == "/safeguard":
                    engine.apply_safeguard()
                elif act == "/reset-data":
                    engine.reset_data()
                elif act == "/heat":
                    engine.set_heat(d.get("level"))
                elif act == "/install/open":
                    installer.opts = {"wifi": bool(d.get("wifi"))}
                    installer.open_page()
                elif act == "/install/close":
                    installer.close_page()
                elif act == "/install/start":
                    installer.start(bool(d.get("wifi")), bool(d.get("downloads")), d.get("team"))
                elif act == "/install/cancel":
                    installer.cancel()
                else:
                    return self.reply(404, b"{}")
                self.reply(200, b'{"ok":true}')
            except UserError as e:
                self.reply(400, json.dumps({"error": str(e)}).encode())
            except Exception as e:  # noqa: BLE001
                self.reply(500, json.dumps({"error": f"{type(e).__name__}: {e}"}).encode())

    return Handler


def stay_awake():
    """macOS slows apps whose window is covered (App Nap), which would stall running jobs. The
    returned object keeps that off for as long as it is held; the Mac itself can still sleep."""
    try:
        from Foundation import NSProcessInfo
        return NSProcessInfo.processInfo().beginActivityWithOptions_reason_(0x00EFFFFF, "Sharing work with the iPhone")
    except Exception:  # noqa: BLE001 - not a Mac
        return None


def dress():
    """The window belongs to Python, so give the menu bar and Dock this app's name and icon."""
    try:
        from AppKit import NSApplication, NSImage
        from Foundation import NSBundle
        info = NSBundle.mainBundle().localizedInfoDictionary() or NSBundle.mainBundle().infoDictionary()
        info["CFBundleName"] = "Tandem"
        icon = NSImage.alloc().initWithContentsOfFile_(str(WEB / "icon.png"))
        NSApplication.sharedApplication().setApplicationIconImage_(icon)
    except Exception as e:  # noqa: BLE001 - looks only
        print(f"name and icon: {e}", flush=True)


def main():
    awake = stay_awake()  # noqa: F841 - held until the app quits
    ap = argparse.ArgumentParser(prog="tandem")
    ap.add_argument("--browser", action="store_true", help="open in the browser instead of a window")
    ap.add_argument("--no-open", action="store_true", help="only print the address")
    ap.add_argument("--demo", action="store_true", help="start with a demo iPhone that runs on this Mac")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--mac-workers", type=int)
    a = ap.parse_args()
    key = secrets.token_urlsafe(24)
    engine = Engine(a.mac_workers)
    installer = Installer(engine)
    srv = PageServer(("127.0.0.1", a.port), make_handler(engine, installer, key))
    url = f"http://127.0.0.1:{srv.server_port}/?key={key}"
    engine.connect("demo" if a.demo else "phone")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"Tandem: {url}", flush=True)
    try:
        if not (a.browser or a.no_open):
            try:
                import webview
                dress()
                webview.create_window("Tandem", url, width=1180, height=840, min_size=(400, 600))
                webview.start()
                return
            except ImportError:
                pass
        if not a.no_open:
            import webbrowser
            webbrowser.open(url)
        print("Ctrl+C to quit", flush=True)
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        installer.close()
        engine.close()


if __name__ == "__main__":
    main()
