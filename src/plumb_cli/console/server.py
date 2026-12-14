"""`plumb ui`: a small web view on 127.0.0.1 (never exposed to the network).

It reads your AWS account with your own credentials and sends actions through Plumb's Lambda,
exactly like the CLI. Standard library only.
"""
from __future__ import annotations

import json
import sys
import threading
import traceback
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

STATIC = Path(__file__).resolve().parent / "static"


def make_handler(backend):
    class H(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(STATIC), **kw)

        def log_message(self, fmt, *args):
            if self.command == "POST":
                sys.stderr.write("  %s\n" % (fmt % args))

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def _json(self, code, obj):
            body = json.dumps(obj, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _run(self, fn):
            try:
                self._json(200, fn())
            except LookupError as e:
                self._json(404, {"error": str(e).strip("'\"")})
            except Exception as e:  # show AWS errors in the page instead of a blank screen
                traceback.print_exc()
                self._json(500, {"error": str(e)})

        def _local(self) -> bool:
            # The Host header must be this machine: blocks DNS-rebinding pages from reading the API.
            host = self.headers.get("Host", "").rsplit(":", 1)[0]
            if host in ("127.0.0.1", "localhost"):
                return True
            self._json(403, {"error": "only http://127.0.0.1 is allowed"})
            return False

        def do_GET(self):
            p = urlparse(self.path).path
            if p.startswith("/api/") and not self._local():
                return
            if p == "/api/overview":
                return self._run(backend.overview)
            if p == "/api/incidents":
                return self._run(backend.incidents)
            if p.startswith("/api/incidents/"):
                return self._run(lambda: backend.incident(p.rsplit("/", 1)[-1]))
            return super().do_GET()

        def do_POST(self):
            # Only accept actions from this page (blocks other websites from driving your AWS account).
            if not self._local():
                return
            origin = self.headers.get("Origin", "")
            host = self.headers.get("Host", "")
            if origin and origin not in (f"http://{host}",):
                return self._json(403, {"error": "cross-origin request refused"})
            p = urlparse(self.path).path
            n = int(self.headers.get("Content-Length") or 0)
            b = json.loads(self.rfile.read(n) or b"{}")
            parts = p.strip("/").split("/")
            if len(parts) == 4 and parts[:2] == ["api", "incidents"] and parts[3] in ("undo", "keep"):
                fn = backend.undo if parts[3] == "undo" else backend.keep
                return self._run(lambda: fn(parts[2]))
            if p == "/api/check":
                return self._run(backend.check)
            if p == "/api/autofix":
                return self._run(lambda: {"autofix": backend.set_autofix(bool(b.get("on")))})
            if p == "/api/try":
                return self._run(lambda: backend.try_(str(b.get("scenario"))))
            return self._json(404, {"error": "no such route"})

    return H


def serve(port: int = 8710, demo: bool = False, region: str | None = None, open_browser: bool = True):
    if demo:
        from .demo import Demo
        backend = Demo()
    else:
        from ..aws import Plumb
        try:
            backend = Plumb(region=region)
        except Exception as e:
            sys.exit(f"Cannot connect to Plumb: {e}\nTry `plumb ui --demo` for a tour without AWS.")
        if not backend.installed():
            sys.exit(f"Plumb is not installed in {backend.account}/{backend.region}. Run `plumb setup`, or `plumb ui --demo`.")
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(backend))
    except OSError:
        sys.exit(f"Port {port} is busy. Is `plumb ui` already running? Use --port to pick another.")
    url = f"http://127.0.0.1:{port}"
    print(f"\n  plumb ui  →  {url}   ({'demo data' if demo else f'{backend.account} · {backend.region}'})   Ctrl-C to stop\n")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
