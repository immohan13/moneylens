"""Serve the built dashboard and the local API: python -m pipeline.serve [--port 3000]

Everyone signs in (see pipeline.accounts). Without a session, pages redirect to /signin/ and data and API calls answer 401;
with one, they all act on the signed-in person's own files only.

API (localhost only; requests need the X-MoneyLens: 1 header):
  GET  /api/auth/me                                                                    -> who is signed in, sign-in options
  POST /api/auth/signup     {email, password, name?, next?, invite?}                   -> create an account and sign in; only the first needs no invite
  POST /api/auth/signin     {email, password, next?}                                   -> sign in
  POST /api/auth/signout    {everywhere?}                                              -> end this session, or all of them
  POST /api/auth/password   {current?, new}                                            -> change or add a password
  POST /api/auth/google     {next?, link?, invite?}                                    -> Google sign-in URL
  POST /api/auth/invited    {invite}                                                   -> who an invite link is for
  GET  /api/auth/invites                                                               -> unused invites and who has an account (owner only)
  POST /api/auth/invites    {name} or {cancel: id}                                     -> make or cancel an invite (owner only)
  GET  /callback/google                                                                -> Google sign-in redirect
  POST /api/import/preview  {filename, data(base64), portal?, kind?, mapping?}        -> parsed preview
  POST /api/import/commit   {filename, data(base64), portal?, kind?, mapping?, portfolio} -> writes CSVs, starts refresh
  GET  /api/manage/state                                                               -> portfolios, holdings, transactions, personal
  GET  /api/manage/search?q=                                                           -> symbol search (US / NSE / BSE)
  POST /api/manage          {action, ...}                                              -> edit (see pipeline.manage.ACTIONS)
  GET  /api/watchlist                                                                  -> the stocks on the watchlist
  GET  /api/watchlist/quote?id=                                                        -> one stock's numbers, before its refresh is done
  POST /api/watchlist       {add: {symbol, exchange, name}} or {remove: id}            -> change it; an added stock gets its data
  POST /api/refresh         {prices?}                                                  -> rebuild dashboard data; with prices, only
                                                                                          prices, and only if they're not fresh
  GET  /api/status                                                                     -> refresh progress
  POST /api/kite/login      {}                                                         -> Zerodha sign-in URL
  GET  /api/kite/status                                                                -> saved accounts
  POST /api/kite/preview    {portfolio, accounts: [id]}                                -> accounts' combined holdings vs portfolio
  POST /api/kite/commit     {portfolio, remove: [symbol]}                              -> save the previewed changes, start refresh
  POST /api/kite/file       {account, filename, data(base64)}                          -> add an account from a holdings file
  POST /api/kite/logout     {account, forget?}                                         -> end the session; forget also deletes saved holdings
  GET  /callback/kite                                                                  -> Zerodha sign-in redirect (checked by OAuth state)

/demo serves a separate copy with sample data (see pipeline.demo). The same API under /demo/api works on the demo's own
files only and needs no sign-in; Zerodha is turned off there.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from datetime import datetime
from dataclasses import dataclass, field
from http.cookies import CookieError, SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import demo, importer, kite, manage, watchlist
from .accounts import ACCOUNTS, NO_INVITE, SESSION_DAYS, AccountError
from .accounts import publish as _publish
from .config import OUT, ROOT
from .google_login import GOOGLE, GoogleError

MAX_BODY = 22 * 1024 * 1024  # 15 MB file, base64-encoded
ALLOWED_HOSTS = {"localhost", "127.0.0.1"}
SESSION_COOKIE, OAUTH_COOKIE = "ml_session", "ml_oauth"
DATA_FILE = re.compile(r"/data/(portfolio|feed|companies/[A-Za-z0-9_-]+)\.json")
SAFE_NEXT = re.compile(r"/(?!/)[A-Za-z0-9/_?=&%.-]*")

FRESH_SECONDS = 120  # opening a page doesn't fetch prices again if they're newer than this

JOB_LOCK = threading.Lock()


@dataclass
class Site:
    """One copy of the app: its URL prefix, built pages, the files it edits and its generated data."""

    prefix: str
    web: Path
    home: Path
    out: Path
    env: dict[str, str] | None = None
    data: Path | None = None  # published data; web/data unless set
    broker: kite.Connection | None = None
    job: dict = field(default_factory=lambda: {"state": "idle", "message": "", "started": None, "finished": None, "pending": []})


MAIN = Site("", ROOT / "web" / "out", ROOT, OUT)  # the owner's
DEMO = Site(demo.BASE_PATH, demo.SITE, demo.HOME, demo.DATA, demo.env())
PEOPLE: dict[str, Site] = {}  # everyone else's, by account id


def site_for(user: dict) -> Site:
    if user["owner"]:
        return MAIN
    with JOB_LOCK:
        if user["id"] not in PEOPLE:
            home = ACCOUNTS.home(user)
            PEOPLE[user["id"]] = Site("", MAIN.web, home, ACCOUNTS.build_dir(user), ACCOUNTS.env(user), ACCOUNTS.data_dir(user), kite.Connection(home / "accounts.json"))
        return PEOPLE[user["id"]]


def _broker(site: Site) -> kite.Connection:
    return site.broker or kite.CONNECTION


_PAGES: dict[Path, tuple[int, set[str]]] = {}


def _pages(web: Path) -> set[str]:
    """Every file of the built app except its data folder. Only these exact names are ever served."""
    index = web / "index.html"
    built = index.stat().st_mtime_ns if index.exists() else 0
    if web not in _PAGES or _PAGES[web][0] != built:
        names = (p.relative_to(web).as_posix() for p in web.rglob("*") if p.is_file())
        _PAGES[web] = (built, {n for n in names if n.split("/")[0].lower() != "data"})
    return _PAGES[web][1]


def _data_dir(site: Site) -> Path:
    return site.data or site.web / "data"


def _prices_age(site: Site) -> float | None:
    """Seconds since the shown prices were fetched; None if there is no readable dashboard yet."""
    try:
        made = json.loads((_data_dir(site) / "portfolio.json").read_text(encoding="utf-8"))["generated_at"]
        return time.time() - datetime.fromisoformat(made).timestamp()
    except (OSError, ValueError, KeyError):
        return None


def _start_refresh(site: Site, symbols: list[str], prices: bool = False) -> bool:
    """Start a background rebuild unless one is running. Symbols get fresh filings/news; everything gets new prices.

    With `prices`, edits still waiting for their filings and news keep waiting for a full refresh."""
    with JOB_LOCK:
        if site.job["state"] == "running":
            return False
        message = "Updating prices…" if prices else f"Refreshing dashboard ({len(symbols)} new/changed symbols)…"
        site.job.update(state="running", message=message, started=time.time(), finished=None)
        if not prices:
            site.job["pending"] = []
    threading.Thread(target=_refresh, args=(site, symbols), daemon=True).start()
    return True


def _start_or_queue(site: Site, symbols: list[str]) -> None:
    """Refresh these symbols now, or right after the refresh that's under way."""
    with JOB_LOCK:
        if site.job["state"] == "running":
            site.job["queued"] = [*site.job.get("queued", []), *symbols]
            return
        waiting = list(site.job["pending"])
    _start_refresh(site, list(dict.fromkeys([*waiting, *symbols])))


def _refresh(site: Site, symbols: list[str]) -> None:
    """Rebuild and publish, then again for anything that was added meanwhile. The job stays "running" until all is done."""
    while True:
        result = _rebuild(site, symbols)
        with JOB_LOCK:
            symbols = site.job.pop("queued", [])
            if not symbols:
                site.job.update(**result, finished=time.time())
                return


def _rebuild(site: Site, symbols: list[str]) -> dict:
    """Rebuild data for the given symbols (prices for everything), then publish it to the served site."""
    # "--only" with no real symbol recomputes prices/metrics for all holdings and keeps existing research.
    cmd = [sys.executable, "-m", "pipeline.build", "--no-ai", "--only", *(symbols or ["__NONE__"])]
    try:
        proc = subprocess.run(cmd, cwd=ROOT, env=site.env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout)[-600:])
        _publish(site.out, _data_dir(site))
        return {"state": "done", "message": "Dashboard updated."}
    except Exception as e:  # noqa: BLE001
        return {"state": "error", "message": str(e)[-600:]}


class Handler(SimpleHTTPRequestHandler):
    # Per-request stderr logging blocks forever when the parent shell doesn't drain stderr.
    def log_message(self, format, *args):  # noqa: A002
        pass

    def _json(self, code: int, obj, *cookies: str) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for c in cookies:
            self.send_header("Set-Cookie", c)
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, location: str, *cookies: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for c in cookies:
            self.send_header("Set-Cookie", c)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        super().end_headers()

    # ---------- who is asking ----------

    def _cookie(self, name: str) -> str:
        try:
            jar = SimpleCookie(self.headers.get("Cookie") or "")
        except CookieError:
            return ""
        return jar[name].value if name in jar else ""

    @staticmethod
    def _set_cookie(name: str, value: str, seconds: int) -> str:
        # Lax, not Strict: the browser must send it on the redirect back from Google.
        return f"{name}={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={seconds}"

    @property
    def user(self) -> dict | None:
        return ACCOUNTS.session_user(self._cookie(SESSION_COOKIE))

    def _sign_in(self, user: dict) -> str:
        """Start a session and return its cookie. Any session this browser already had ends."""
        ACCOUNTS.end_session(self._cookie(SESSION_COOKIE))
        return self._set_cookie(SESSION_COOKIE, ACCOUNTS.start_session(user), SESSION_DAYS * 86400)

    def _me(self) -> dict:
        user = self.user
        shown = user and {"email": user["email"], "name": user["name"], "owner": bool(user["owner"]), "password": bool(user["password"]), "google": bool(user["google_sub"])}
        return {"user": shown, "google": GOOGLE.configured, "first": not ACCOUNTS.any()}

    def _invites(self, payload: dict | None = None) -> None:
        user = self.user
        if not user:
            return self._json(401, {"error": "Sign in first"})
        if not user["owner"]:
            return self._json(403, {"error": "Only the owner can invite people"})
        token = None
        if payload and "cancel" in payload:
            ACCOUNTS.cancel_invite(payload["cancel"])
        elif payload is not None:
            token = ACCOUNTS.invite(payload.get("name"))
        people = [{"email": u["email"], "name": u["name"], "owner": bool(u["owner"])} for u in ACCOUNTS.all()]
        return self._json(200, {"invite": token, "invites": ACCOUNTS.invites(), "people": people})

    def _auth_post(self, action: str, payload: dict) -> None:
        next_path = str(payload.get("next") or "/")
        next_path = next_path if SAFE_NEXT.fullmatch(next_path) else "/"
        try:
            if action in ("signup", "signin"):
                email, password = payload.get("email"), payload.get("password")
                user = ACCOUNTS.sign_up(email, password, payload.get("name"), payload.get("invite")) if action == "signup" else ACCOUNTS.sign_in(email, password)
                return self._json(200, {"next": next_path}, self._sign_in(user))
            if action == "signout":
                ACCOUNTS.end_session(self._cookie(SESSION_COOKIE), payload.get("everywhere") is True)
                return self._json(200, {"ok": True}, self._set_cookie(SESSION_COOKIE, "", 0))
            if action == "invited":
                found = ACCOUNTS.invited(payload.get("invite"))
                return self._json(200, {"name": found["name"]}) if found else self._json(404, {"error": NO_INVITE})
            if action == "invites":
                return self._invites(payload)
            user = self.user
            if action == "google":
                link = payload.get("link") is True
                if link and not user:
                    return self._json(401, {"error": "Sign in first"})
                url, state = GOOGLE.start(f"http://127.0.0.1:{self.server.server_address[1]}/callback/google", next_path, user["id"] if link else None, str(payload.get("invite") or ""))
                return self._json(200, {"url": url}, self._set_cookie(OAUTH_COOKIE, state, 600))
            if action == "password":
                if not user:
                    return self._json(401, {"error": "Sign in first"})
                ACCOUNTS.change_password(user, payload.get("current"), payload.get("new"))
                return self._json(200, {"ok": True}, self._sign_in(user))
        except AccountError as e:
            return self._json(e.status, {"error": str(e)})
        except GoogleError:
            return self._json(400, {"error": "Google sign-in isn't available right now"})
        return self._json(404, {"error": "not found"})

    def _google_callback(self) -> None:
        query = {k: v[0] for k, v in urllib.parse.parse_qs(self.path.partition("?")[2]).items()}
        done = self._set_cookie(OAUTH_COOKIE, "", 0)
        current = self.user
        try:
            identity, started = GOOGLE.finish(query, self._cookie(OAUTH_COOKIE))
            if started["link"] and (not current or current["id"] != started["link"]):
                raise GoogleError("google-expired")
            user = ACCOUNTS.google(identity["sub"], identity["email"], identity["name"], current if started["link"] else None, started["invite"])
        except (GoogleError, AccountError) as e:
            code = str(e) if re.fullmatch("[a-z-]+", str(e)) else "google-failed"
            return self._redirect(f"/{'account' if current else 'signin'}/?error={code}", done)
        if started["link"]:
            return self._redirect("/account/?connected=google", done)
        return self._redirect(started["next"], done, self._sign_in(user))

    def _api_allowed(self) -> bool:
        # Host check blocks DNS-rebinding; the custom header forces a CORS preflight that we never approve,
        # so other websites can't drive this API from the user's browser.
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        if host not in ALLOWED_HOSTS or self.headers.get("X-MoneyLens") != "1":
            self._json(403, {"error": "forbidden"})
            return False
        return True

    @property
    def in_demo(self) -> bool:
        path = self.path.partition("?")[0]
        return path == DEMO.prefix or path.startswith(DEMO.prefix + "/")

    @property
    def site(self) -> Site | None:
        """The demo under /demo, otherwise the signed-in person's own copy; None when nobody is signed in."""
        if self.in_demo:
            return DEMO
        user = self.user
        return site_for(user) if user else None

    @property
    def route(self) -> str:
        """Request path within the site, e.g. /demo/api/status -> /api/status."""
        return (self.path.removeprefix(DEMO.prefix) if self.in_demo else self.path) or "/"

    def translate_path(self, path):
        """The file for a request, or a name that doesn't exist.

        Requests are matched against the list of built files, never turned into a path, so no spelling of a URL can reach
        a data folder or anything outside the app. self.path keeps its prefix, so the base class's folder redirects
        ("/demo/manage" -> "/demo/manage/") stay inside the demo.
        """
        web = DEMO.web if self.in_demo else MAIN.web
        missing = str(web / "__missing__")
        route = urllib.parse.unquote(self.route.partition("?")[0])
        if DATA_FILE.fullmatch(route):
            site = self.site
            return str(_data_dir(site) / route.removeprefix("/data/")) if site else missing
        pages, name = _pages(web), route.strip("/")
        if name in pages and not route.endswith("/"):
            return str(web / name)
        if (f"{name}/index.html" if name else "index.html") in pages:
            return str(web / name)
        # Next.js requests prefetch segments as "__next.a.b.txt" but the static export writes "__next.a/b.txt".
        head, _, last = name.rpartition("/")
        if last.startswith("__next.") and last.endswith(".txt"):
            alt = f"{head}/__next.{last[len('__next.') : -len('.txt')].replace('.', '/')}.txt".lstrip("/")
            if alt in pages:
                return str(web / alt)
        return missing

    def send_head(self):
        """Every GET and HEAD of a page or data file comes through here, so this is where sessions are required."""
        path = self.path.partition("?")[0]
        data = self.route.startswith("/data/")
        page = path.endswith((".html", "/")) or "." not in path.rpartition("/")[2]
        if not self.in_demo:
            if (self.headers.get("Host") or "").rsplit(":", 1)[0] == "localhost":
                # One address for everything: cookies set for "localhost" aren't sent to 127.0.0.1, where sign-ins return.
                return self._redirect(f"http://127.0.0.1:{self.server.server_address[1]}/{self.path.lstrip('/')}")
            if page and path.startswith("/signin"):
                if self.user:
                    return self._redirect("/")
            elif (page or data) and not self.user:
                if data:
                    return self._json(401, {"error": "Sign in first"})
                return self._redirect("/signin/" + (f"?next={urllib.parse.quote(self.path, safe='/')}" if self.path != "/" else ""))
        self.no_store = data or page  # so Back after signing out shows nothing
        return super().send_head()

    def send_response(self, code, message=None):
        super().send_response(code, message)
        if self.__dict__.pop("no_store", False):
            self.send_header("Cache-Control", "no-store")

    def do_OPTIONS(self):  # noqa: N802
        self.send_response(405)
        self.end_headers()

    def _kite_callback(self) -> None:
        query = {k: v[0] for k, v in urllib.parse.parse_qs(self.path.partition("?")[2]).items()}
        site = self.site
        if not site:
            return self._redirect("/signin/")
        try:
            _broker(site).finish(query)
            result = "connected"
        except kite.KiteError:
            result = "failed"
        # Redirect so the one-time code doesn't stay in the address bar.
        self._redirect(f"/import/?zerodha={result}")

    def _kite_post(self, site: Site, payload: dict) -> None:
        broker = _broker(site)
        action = self.path.removeprefix("/api/kite/")
        portfolio = str(payload.get("portfolio") or "").strip()
        try:
            if action == "login":
                return self._json(200, {"url": broker.start(self.server.server_address[1])})
            if action == "logout":
                broker.logout(str(payload.get("account") or ""), payload.get("forget") is True)
                return self._json(200, broker.status())
            if action == "file":
                try:
                    result = importer.parse_file(importer.decode_upload(payload), str(payload.get("filename") or "upload.csv"))
                except Exception as e:  # noqa: BLE001
                    return self._json(400, {"error": f"Couldn't read file: {e}"})
                broker.add_file(str(payload.get("account") or "").strip(), result)
                return self._json(200, broker.status())
            if action not in ("preview", "commit"):
                return self._json(404, {"error": "not found"})
            if not importer.VALID_PORTFOLIO.match(portfolio):
                return self._json(400, {"error": "Portfolio name: letters, numbers, spaces and .&()'- only (max 40)"})
            if action == "preview":
                return self._json(200, broker.preview(portfolio, [str(a) for a in payload.get("accounts") or []], site.home))
            if site.job["state"] == "running":
                return self._json(409, {"error": "A refresh is already running; try again when it finishes"})
            with manage.LOCK:
                symbols = broker.commit(portfolio, {str(s) for s in payload.get("remove") or []}, site.home)
        except (kite.KiteError, manage.ManageError) as e:
            return self._json(400, {"error": str(e)})
        if symbols:
            _start_refresh(site, symbols)
        return self._json(200, {"updated": len(symbols)})

    def do_GET(self):  # noqa: N802
        if self.path.partition("?")[0] == "/callback/kite":
            return self._kite_callback()
        if self.path.partition("?")[0] == "/callback/google":
            return self._google_callback()
        if self.route.startswith("/api/"):
            if not self._api_allowed():
                return
            path, _, query = self.route.partition("?")
            if path == "/api/auth/me":
                return self._json(200, {"user": None, "google": False, "first": False} if self.in_demo else self._me())
            if path == "/api/auth/invites" and not self.in_demo:
                return self._invites()
            site = self.site
            if not site:
                return self._json(401, {"error": "Your session has ended; sign in again"})
            if path == "/api/import/status" or path == "/api/status":
                return self._json(200, site.job)
            if path == "/api/kite/status":
                return self._json(200, _broker(site).status() if site is not DEMO else {"accounts": [], "error": ""})
            if path == "/api/ping":
                return self._json(200, {"ok": True})
            if path == "/api/manage/state":
                return self._json(200, manage.state(site.home))
            if path == "/api/watchlist/quote":
                wanted = urllib.parse.parse_qs(query).get("id", [""])[0]
                row = next((r for r in watchlist.load(site.home) if r["id"] == wanted), None)
                try:
                    return self._json(200, {"quote": watchlist.quick_row(row) if row else None})
                except Exception:  # noqa: BLE001
                    return self._json(200, {"quote": None})  # the full refresh will have it
            if path == "/api/watchlist":
                return self._json(200, {"stocks": watchlist.load(site.home)})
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
        route = self.route
        if not route.startswith("/api/"):
            return self._json(404, {"error": "not found"})
        if not self._api_allowed():
            return
        payload = self._read_json()
        if payload is None:
            return

        if route.startswith("/api/auth/"):
            if self.in_demo:
                return self._json(400, {"error": "The demo has no accounts"})
            return self._auth_post(route.removeprefix("/api/auth/"), payload)
        site = self.site
        if not site:
            return self._json(401, {"error": "Your session has ended; sign in again"})

        if route.startswith("/api/kite/"):
            if site is DEMO:
                return self._json(400, {"error": "Broker accounts are turned off in the demo"})
            return self._kite_post(site, payload)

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

        if route == "/api/watchlist":
            try:
                with manage.LOCK:
                    if isinstance(payload.get("add"), dict):
                        added = watchlist.add(site.home, payload["add"])
                    else:
                        added = watchlist.remove(site.home, str(payload.get("remove") or ""))
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            if added:
                _start_or_queue(site, [added["symbol"]])
            return self._json(200, {"stocks": watchlist.load(site.home)})

        if route == "/api/refresh" and payload.get("prices"):
            age = _prices_age(site)
            if age is not None and age < FRESH_SECONDS and site.job["state"] != "running":
                return self._json(200, {"state": "fresh"})
            # A new person has no dashboard yet; this makes their first one, with markets, a feed and an empty portfolio.
            _start_refresh(site, [], prices=True)  # or one is already running, which is just as good
            return self._json(200, {"state": "running"})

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
        print(f"Dashboard: http://127.0.0.1:{args.port}  (Ctrl+C to stop)", flush=True)
        if (DEMO.web / "index.html").exists():
            print(f"Demo:      http://127.0.0.1:{args.port}{DEMO.prefix}/", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
