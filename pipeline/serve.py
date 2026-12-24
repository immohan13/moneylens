"""Serve the built dashboard and the local import API: python -m pipeline.serve [--port 3000]

API (localhost only; requests need the X-MoneyLens: 1 header):
  POST /api/import/preview  {filename, data(base64), portal?, kind?, mapping?}        -> parsed preview
  POST /api/import/commit   {filename, data(base64), portal?, kind?, mapping?, portfolio} -> writes CSVs, starts refresh
  GET  /api/manage/state                                                               -> portfolios, holdings, transactions, personal
  GET  /api/manage/search?q=                                                           -> symbol search (US / NSE / BSE)
  POST /api/manage          {action, ...}                                              -> edit (see pipeline.manage.ACTIONS)
  POST /api/refresh                                                                    -> rebuild dashboard data
  GET  /api/status                                                                     -> refresh progress
  POST /api/kite/login      {}                                                         -> Zerodha sign-in URL
  GET  /api/kite/status                                                                -> saved accounts
  POST /api/kite/preview    {portfolio, accounts: [id]}                                -> accounts' combined holdings vs portfolio
  POST /api/kite/commit     {portfolio, remove: [symbol]}                              -> save the previewed changes, start refresh
  POST /api/kite/file       {account, filename, data(base64)}                          -> add an account from a holdings file
  POST /api/kite/logout     {account, forget?}                                         -> end the session; forget also deletes saved holdings
  GET  /callback/kite                                                                  -> Zerodha sign-in redirect (checked by OAuth state)

/demo serves a separate copy with sample data (see pipeline.demo). The same API under /demo/api works on the demo's own
files only; Zerodha sign-in is turned off there.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import demo, importer, kite, manage
from .config import OUT, ROOT

MAX_BODY = 22 * 1024 * 1024  # 15 MB file, base64-encoded
ALLOWED_HOSTS = {"localhost", "127.0.0.1"}

JOB_LOCK = threading.Lock()


@dataclass
class Site:
    """One copy of the app: its URL prefix, built pages, the files it edits and its generated data."""

    prefix: str
    web: Path
    home: Path
    out: Path
    env: dict[str, str] | None = None
    job: dict = field(default_factory=lambda: {"state": "idle", "message": "", "started": None, "finished": None, "pending": []})


MAIN = Site("", ROOT / "web" / "out", ROOT, OUT)
DEMO = Site(demo.BASE_PATH, demo.SITE, demo.HOME, demo.DATA, demo.env())


def _start_refresh(site: Site, symbols: list[str]) -> bool:
    """Start a background rebuild unless one is running. Symbols get fresh filings/news; everything gets new prices."""
    with JOB_LOCK:
        if site.job["state"] == "running":
            return False
        site.job.update(state="running", message=f"Refreshing dashboard ({len(symbols)} new/changed symbols)…", started=time.time(), finished=None, pending=[])
    threading.Thread(target=_refresh, args=(site, symbols), daemon=True).start()
    return True


def _refresh(site: Site, symbols: list[str]) -> None:
    """Rebuild data for the given symbols (prices for everything), then publish it to the served site."""
    # "--only" with no real symbol recomputes prices/metrics for all holdings and keeps existing research.
    cmd = [sys.executable, "-m", "pipeline.build", "--no-ai", "--only", *(symbols or ["__NONE__"])]
    try:
        proc = subprocess.run(cmd, cwd=ROOT, env=site.env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout)[-600:])
        target = site.web / "data"
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(site.out, target)
        site.job.update(state="done", message="Dashboard updated.", finished=time.time())
    except Exception as e:  # noqa: BLE001
        site.job.update(state="error", message=str(e)[-600:], finished=time.time())


class Handler(SimpleHTTPRequestHandler):
    # Per-request stderr logging blocks forever when the parent shell doesn't drain stderr.
    def log_message(self, format, *args):  # noqa: A002
        pass

    def _json(self, code: int, obj) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _api_allowed(self) -> bool:
        # Host check blocks DNS-rebinding; the custom header forces a CORS preflight that we never approve,
        # so other websites can't drive this API from the user's browser.
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        if host not in ALLOWED_HOSTS or self.headers.get("X-MoneyLens") != "1":
            self._json(403, {"error": "forbidden"})
            return False
        return True

    @property
    def site(self) -> Site:
        path = self.path.partition("?")[0]
        return DEMO if path == DEMO.prefix or path.startswith(DEMO.prefix + "/") else MAIN

    @property
    def route(self) -> str:
        """Request path within the site, e.g. /demo/api/status -> /api/status."""
        return self.path.removeprefix(self.site.prefix) or "/"

    def translate_path(self, path):
        # self.path keeps its prefix, so directory redirects ("/demo/manage" -> "/demo/manage/") stay inside the demo.
        self.directory = str(self.site.web)
        path = path.removeprefix(self.site.prefix) or "/"
        # Next.js requests prefetch segments as "__next.a.b.txt" but the static export writes "__next.a/b.txt".
        fs = super().translate_path(path)
        head, _, name = fs.replace("\\", "/").rpartition("/")
        if name.startswith("__next.") and name.endswith(".txt") and not os.path.exists(fs):
            parts = name[: -len(".txt")].split(".")
            alt = os.path.join(head, "__next." + "/".join(parts[1:]) + ".txt")
            if os.path.isfile(alt):
                return alt
        return fs

    def do_OPTIONS(self):  # noqa: N802
        self.send_response(405)
        self.end_headers()

    def _kite_callback(self) -> None:
        query = {k: v[0] for k, v in urllib.parse.parse_qs(self.path.partition("?")[2]).items()}
        try:
            kite.CONNECTION.finish(query)
            result = "connected"
        except kite.KiteError:
            result = "failed"
        # Redirect so the one-time code doesn't stay in the address bar.
        self.send_response(303)
        self.send_header("Location", f"/import/?zerodha={result}")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _kite_post(self, payload: dict) -> None:
        action = self.path.removeprefix("/api/kite/")
        portfolio = str(payload.get("portfolio") or "").strip()
        try:
            if action == "login":
                return self._json(200, {"url": kite.CONNECTION.start(self.server.server_address[1])})
            if action == "logout":
                kite.CONNECTION.logout(str(payload.get("account") or ""), payload.get("forget") is True)
                return self._json(200, kite.CONNECTION.status())
            if action == "file":
                try:
                    result = importer.parse_file(importer.decode_upload(payload), str(payload.get("filename") or "upload.csv"))
                except Exception as e:  # noqa: BLE001
                    return self._json(400, {"error": f"Couldn't read file: {e}"})
                kite.CONNECTION.add_file(str(payload.get("account") or "").strip(), result)
                return self._json(200, kite.CONNECTION.status())
            if action not in ("preview", "commit"):
                return self._json(404, {"error": "not found"})
            if not importer.VALID_PORTFOLIO.match(portfolio):
                return self._json(400, {"error": "Portfolio name: letters, numbers, spaces and .&()'- only (max 40)"})
            if action == "preview":
                return self._json(200, kite.CONNECTION.preview(portfolio, [str(a) for a in payload.get("accounts") or []]))
            if MAIN.job["state"] == "running":
                return self._json(409, {"error": "A refresh is already running; try again when it finishes"})
            with manage.LOCK:
                symbols = kite.CONNECTION.commit(portfolio, {str(s) for s in payload.get("remove") or []})
        except (kite.KiteError, manage.ManageError) as e:
            return self._json(400, {"error": str(e)})
        if symbols:
            _start_refresh(MAIN, symbols)
        return self._json(200, {"updated": len(symbols)})

    def do_GET(self):  # noqa: N802
        if self.path.partition("?")[0] == "/callback/kite":
            return self._kite_callback()
        if self.route.startswith("/api/"):
            if not self._api_allowed():
                return
            path, _, query = self.route.partition("?")
            if path == "/api/import/status" or path == "/api/status":
                return self._json(200, self.site.job)
            if path == "/api/kite/status":
                return self._json(200, kite.CONNECTION.status() if self.site is MAIN else {"accounts": [], "error": ""})
            if path == "/api/ping":
                return self._json(200, {"ok": True})
            if path == "/api/manage/state":
                return self._json(200, manage.state(self.site.home))
            if path == "/api/manage/search":
                q = urllib.parse.parse_qs(query).get("q", [""])[0]
                return self._json(200, {"results": manage.search(q)})
            return self._json(404, {"error": "not found"})
        return super().do_GET()

    def _read_json(self):
        if (self.headers.get("Content-Type") or "").split(";")[0] != "application/json":
            self._json(415, {"error": "JSON required"})
            return None
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            self._json(413, {"error": "request too large (15 MB max)"})
            return None
        try:
            body = json.loads(self.rfile.read(length))
        except ValueError:
            self._json(400, {"error": "invalid JSON"})
            return None
        if not isinstance(body, dict):
            self._json(400, {"error": "expected a JSON object"})
            return None
        return body

    def do_POST(self):  # noqa: N802
        site, route = self.site, self.route
        if not route.startswith("/api/"):
            return self._json(404, {"error": "not found"})
        if not self._api_allowed():
            return
        payload = self._read_json()
        if payload is None:
            return

        if route.startswith("/api/kite/"):
            if site is not MAIN:
                return self._json(400, {"error": "Broker accounts are turned off in the demo"})
            return self._kite_post(payload)

        if route == "/api/manage":
            try:
                manage.apply(str(payload.get("action") or ""), payload, site.home)
            except manage.ManageError as e:
                return self._json(400, {"error": str(e)})
            sym = (payload.get("holding") or payload.get("txn") or {}).get("symbol")
            with JOB_LOCK:
                if sym and str(sym).upper() not in site.job["pending"]:
                    site.job["pending"].append(str(sym).upper())
                site.job["dirty"] = True
            return self._json(200, {"ok": True, "state": manage.state(site.home)})

        if route == "/api/refresh":
            with JOB_LOCK:
                pending = list(site.job["pending"])
                site.job["dirty"] = False
            if not _start_refresh(site, pending):
                return self._json(409, {"error": "A refresh is already running"})
            return self._json(200, {"ok": True})

        try:
            data = importer.decode_upload(payload)
            mapping = {k: v for k, v in (payload.get("mapping") or {}).items() if isinstance(k, str) and isinstance(v, str) and v}
            result = importer.parse_file(data, str(payload.get("filename") or "upload.csv"), payload.get("portal") or "auto", mapping or None, payload.get("kind"))
        except Exception as e:  # noqa: BLE001
            return self._json(400, {"error": f"Couldn't read file: {e}"})

        if route == "/api/import/preview":
            return self._json(200, result.to_json())

        if route == "/api/import/commit":
            portfolio = str(payload.get("portfolio") or "").strip()
            if not importer.VALID_PORTFOLIO.match(portfolio):
                return self._json(400, {"error": "Portfolio name: letters, numbers, spaces and .&()'- only (max 40)"})
            if result.needs_mapping or not result.records:
                return self._json(400, {"error": "Nothing to import; check the column mapping"})
            if site.job["state"] == "running":
                return self._json(409, {"error": "A refresh is already running; try again when it finishes"})
            holdings, txns, warnings = importer.to_rows(result, portfolio)
            if not holdings and not txns:
                return self._json(400, {"error": "No rows could be converted", "warnings": warnings})
            with manage.LOCK:
                out = importer.commit(holdings, txns, portfolio, site.home)
            symbols = sorted({r["symbol"] for r in holdings} | {r["Ticker"].split(":", 1)[1] for r in txns})
            _start_refresh(site, symbols)
            return self._json(200, {**out, "warnings": warnings, "symbols": len(symbols)})
        return self._json(404, {"error": "not found"})


class Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second server bind the same port and silently steal connections.
    allow_reuse_address = False


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=3000)
    args = ap.parse_args()
    if not (MAIN.web / "index.html").exists():
        raise SystemExit(f"{MAIN.web} has no build yet; run .\\run.ps1 first")
    try:
        httpd = Server(("127.0.0.1", args.port), Handler)
    except OSError:
        raise SystemExit(f"Port {args.port} is already in use; stop the other server or pass -Port <n>")
    with httpd:
        print(f"Dashboard: http://localhost:{args.port}  (Ctrl+C to stop)", flush=True)
        if (DEMO.web / "index.html").exists():
            print(f"Demo:      http://localhost:{args.port}{DEMO.prefix}/", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
