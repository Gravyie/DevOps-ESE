"""Plumb console: a local web UI on 127.0.0.1. There is no public endpoint to secure.

    python console/server.py          # live: reads terraform outputs + your AWS credentials
    python console/server.py --demo   # simulated data, clearly labelled, works offline
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backend import AwsBackend, DemoBackend  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"


def make_handler(backend):
    class H(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(STATIC), **kw)

        def log_message(self, fmt, *args):
            if not self.path.startswith("/api/overview") and not self.path.startswith("/api/incidents"):
                sys.stderr.write("  %s\n" % (fmt % args))

        def _json(self, code, obj):
            body = json.dumps(obj, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def _guard(self, fn):
            try:
                self._json(200, fn())
            except KeyError as e:
                self._json(404, {"error": f"not found: {e}"})
            except Exception as e:  # surface AWS errors to the operator instead of a blank page
                traceback.print_exc()
                self._json(500, {"error": str(e)})

        def do_GET(self):
            p = urlparse(self.path).path
            if p == "/api/overview":
                return self._guard(backend.overview)
            if p == "/api/incidents":
                return self._guard(backend.incidents)
            if p.startswith("/api/incidents/"):
                iid = p.rsplit("/", 1)[-1]

                def one():
                    inc = backend.incident(iid)
                    if not inc:
                        raise KeyError(iid)
                    return inc
                return self._guard(one)
            return super().do_GET()

        def do_POST(self):
            # Same-origin check: the console only accepts actions from its own page.
            origin = self.headers.get("Origin", "")
            if origin and not origin.startswith(("http://127.0.0.1", "http://localhost")):
                return self._json(403, {"error": "cross-origin request refused"})
            p = urlparse(self.path).path
            b = self._body()
            if p.startswith("/api/incidents/") and p.count("/") == 4:
                _, _, _, iid, action = p.split("/")
                if action not in ("revert", "accept"):
                    return self._json(400, {"error": "unknown action"})
                return self._guard(lambda: backend.act(iid, action))
            if p == "/api/sweep":
                return self._guard(backend.sweep)
            if p == "/api/mode":
                if b.get("mode") not in ("enforce", "dry-run"):
                    return self._json(400, {"error": "mode must be enforce or dry-run"})
                return self._guard(lambda: backend.set_mode(b["mode"]))
            if p == "/api/exempt":
                return self._guard(lambda: backend.exempt(b["physical_id"], int(b.get("hours", 24)), b.get("reason", "maintenance")))
            if p == "/api/simulate" and backend.demo:
                return self._guard(lambda: backend.simulate(b.get("scenario", "public-bucket")))
            return self._json(404, {"error": "no such route"})

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="simulated data, no AWS calls")
    ap.add_argument("--port", type=int, default=8710)
    a = ap.parse_args()
    backend = DemoBackend() if a.demo else AwsBackend()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(backend))
    print(f"\n  plumb console  →  http://127.0.0.1:{a.port}   ({'DEMO DATA' if a.demo else 'live AWS'})\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
