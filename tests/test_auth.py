"""Sign-in, sessions and, above all, that nobody can reach anyone else's data."""

import base64
import http.client
import json
from datetime import datetime, timedelta, timezone
import threading
import time
import urllib.parse
from types import SimpleNamespace

import pytest

from pipeline import accounts, google_login, privacy_check, serve

SECRET = "OWNER-ONLY-FUND"
PASSWORD = "violet kettle orbit"


@pytest.fixture
def server(tmp_path, monkeypatch):
    """A running server whose first account owns a marker string that must never reach anyone else."""
    web, home = tmp_path / "web", tmp_path / "home"
    for page in ("", "signin", "manage", "account", "import"):
        (web / page).mkdir(parents=True, exist_ok=True)
        (web / page / "index.html").write_text(f"page {page}", encoding="utf-8")
    (web / "_next").mkdir()
    (web / "_next" / "app.js").write_text("code", encoding="utf-8")
    (web / "data" / "companies").mkdir(parents=True)
    for f in ("portfolio.json", "companies/US-AAPL.json", "notes.txt"):
        (web / "data" / f).write_text(SECRET, encoding="utf-8")
    home.mkdir()
    (home / "holdings.csv").write_text(f"portfolio,symbol,exchange,name,quantity,avg_cost\n{SECRET},AAPL,US,{SECRET},1,1\n", encoding="utf-8")
    monkeypatch.setattr(serve, "MAIN", serve.Site("", web, home, tmp_path / "out"))
    monkeypatch.setattr(serve, "ACCOUNTS", accounts.Accounts(tmp_path / "users"))
    monkeypatch.setattr(serve, "PEOPLE", {})
    monkeypatch.setattr(serve.kite.CONNECTION, "status", lambda: {"accounts": [{"id": SECRET}], "error": ""})
    started = []
    monkeypatch.setattr(serve, "_start_refresh", lambda site, symbols, prices=False: started.append(site) or True)
    httpd = serve.Server(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]

    class Browser:
        """Just enough of a browser: keeps cookies and doesn't follow redirects."""

        def __init__(self):
            self.cookies = {}

        def __call__(self, path, body=None, method=None, **headers):
            c = http.client.HTTPConnection("127.0.0.1", port)
            headers = {"Host": f"127.0.0.1:{port}", "X-MoneyLens": "1", "Content-Type": "application/json", "Cookie": "; ".join(f"{k}={v}" for k, v in self.cookies.items()), **headers}
            c.request(method or ("GET" if body is None else "POST"), path, None if body is None else json.dumps(body), headers)
            r = c.getresponse()
            text = r.read().decode()
            for h in r.headers.get_all("Set-Cookie") or []:
                name, _, rest = h.partition("=")
                self.cookies[name] = rest.split(";")[0]
            c.close()
            return SimpleNamespace(status=r.status, text=text, headers=r.headers, json=lambda: json.loads(text))

        def sign_up(self, email):
            invite = serve.ACCOUNTS.invite("Guest") if serve.ACCOUNTS.any() else ""
            r = self("/api/auth/signup", {"email": email, "password": PASSWORD, "invite": invite})
            assert r.status == 200, r.text
            return self

    yield SimpleNamespace(browser=Browser, web=web, home=home, users=tmp_path / "users", started=started, port=port)
    httpd.shutdown()
    httpd.server_close()


# Spellings that some file systems or servers treat as the same file.
DATA_URLS = ["/data/portfolio.json", "/data/companies/US-AAPL.json", "/data/notes.txt", "/DATA/portfolio.json", "/data./portfolio.json", "/data//portfolio.json", "//data/portfolio.json",
             "/%64ata/portfolio.json", "/data%2fportfolio.json", "/data%5cportfolio.json", "/x/../data/portfolio.json", "/x/%2e%2e/data/portfolio.json", "/data::$INDEX_ALLOCATION/portfolio.json",
             "/data/portfolio.json::$DATA", "/data/portfolio.json?x=1", "/data/companies/../portfolio.json", "/data", "/data/", "/../home/holdings.csv", "/..%5chome%5choldings.csv", "/signin/../data/portfolio.json",
             "/signin/%2e%2e/data/portfolio.json", "/_next/../data/portfolio.json", "/demo/../data/portfolio.json", "/demo/%2e%2e/data/portfolio.json"]


def test_nothing_private_without_signing_in(server):
    server.browser().sign_up("owner@example.com")
    stranger = server.browser()
    for path in DATA_URLS + ["/api/manage/state", "/api/kite/status", "/api/status", "/api/manage/search?q=a", "/api/import/status", "/api/ping"]:
        for method in ("GET", "HEAD"):
            r = stranger(path, method=method)
            assert SECRET not in r.text and r.status != 200, (method, path, r.status)
    for path in ("/api/manage", "/api/refresh", "/api/import/preview", "/api/import/commit", "/api/kite/login", "/api/kite/preview", "/api/auth/password"):
        assert stranger(path, {"action": "portfolio.create", "name": "x"}).status == 401, path
    assert not server.started
    for cookie in ("", "x", "' OR 1=1 --", "a" * 5000):
        assert stranger("/data/portfolio.json", Cookie=f"ml_session={cookie}").status == 401


def test_pages_send_you_to_sign_in_and_back(server):
    stranger = server.browser()
    assert stranger("/").headers["Location"] == "/signin/"
    r = stranger("/company/?id=US-AAPL")
    assert (r.status, r.headers["Location"]) == (303, "/signin/?next=/company/%3Fid%3DUS-AAPL")
    assert stranger("/signin/").status == 200 and stranger("/_next/app.js").status == 200
    r = stranger("/api/auth/signup", {"email": "a@example.com", "password": PASSWORD, "next": "/company/?id=US-AAPL"})
    assert r.json()["next"] == "/company/?id=US-AAPL"
    assert stranger("/").status == 200 and stranger("/signin/").headers["Location"] == "/"
    for bad in ("//evil.example", "https://evil.example", "/\\evil.example", "javascript:alert(1)"):
        assert stranger("/api/auth/signin", {"email": "a@example.com", "password": PASSWORD, "next": bad}).json()["next"] == "/", bad


def test_first_account_owns_the_existing_portfolio_and_others_start_empty(server):
    owner, other = server.browser().sign_up("owner@example.com"), server.browser().sign_up("other@example.com")
    assert owner("/data/portfolio.json").text == SECRET and owner("/data/companies/US-AAPL.json").text == SECRET
    assert SECRET in owner("/api/manage/state").text and SECRET in owner("/api/kite/status").text
    for path in DATA_URLS:
        r = other(path)
        assert SECRET not in r.text and r.status in (301, 303, 400, 404), (path, r.status)
    state = other("/api/manage/state").json()
    assert (state["portfolios"], state["using_samples"], state["personal"]) == ([], False, {})
    assert other("/api/kite/status").json()["accounts"] == []


def test_edits_and_refreshes_stay_with_the_person_who_made_them(server):
    owner, other = server.browser().sign_up("owner@example.com"), server.browser().sign_up("other@example.com")
    before = (server.home / "holdings.csv").read_bytes()
    holding = {"symbol": "MSFT", "exchange": "US", "name": "Microsoft Corp", "quantity": "2", "avg_cost": "300"}
    assert other("/api/manage", {"action": "holding.upsert", "portfolio": "Mine", "holding": holding}).status == 200
    assert other("/api/manage", {"action": "portfolio.delete", "name": SECRET}).status in (200, 400)
    assert other("/api/refresh", {}).status == 200
    assert (server.home / "holdings.csv").read_bytes() == before and "Mine" not in owner("/api/manage/state").text
    site = server.started[-1]
    assert server.users in site.home.parents and str(server.users) in site.env["MONEYLENS_OUT"] and server.users in site.data.parents
    site.data.mkdir(parents=True)
    (site.data / "portfolio.json").write_text("other's own", encoding="utf-8")
    assert other("/data/portfolio.json").text == "other's own" and owner("/data/portfolio.json").text == SECRET


def test_watchlists_are_private(server, monkeypatch):
    monkeypatch.setattr(serve.watchlist, "quick_row", lambda row: {"price": 5.0})
    owner, other, stranger = server.browser().sign_up("owner@example.com"), server.browser().sign_up("other@example.com"), server.browser()
    r = owner("/api/watchlist", {"add": {"symbol": "AMZN", "exchange": "US", "name": SECRET}}).json()
    assert [s["id"] for s in r["stocks"]] == ["US-AMZN"] and server.started[-1] is serve.MAIN
    assert owner("/api/watchlist").json()["stocks"][0]["name"] == SECRET and (server.home / "watchlist.csv").exists()
    assert other("/api/watchlist").json() == {"stocks": []}
    assert owner("/api/watchlist/quote?id=US-AMZN").json() == {"quote": {"price": 5.0}}
    assert other("/api/watchlist/quote?id=US-AMZN").json() == {"quote": None} and stranger("/api/watchlist/quote?id=US-AMZN").status == 401
    assert other("/api/watchlist", {"remove": "US-AMZN"}).status == 400
    assert stranger("/api/watchlist").status == 401 and stranger("/api/watchlist", {"remove": "US-AMZN"}).status == 401
    assert owner("/api/watchlist", {"remove": "US-AMZN"}).json() == {"stocks": []}


def test_opening_a_page_fetches_prices_only_when_they_are_old(server):
    owner, stranger = server.browser().sign_up("owner@example.com"), server.browser()
    data = server.web / "data" / "portfolio.json"

    def ask(seconds_old):
        data.write_text(json.dumps({"generated_at": (datetime.now(timezone.utc) - timedelta(seconds=seconds_old)).isoformat()}), encoding="utf-8")
        server.started.clear()
        return owner("/api/refresh", {"prices": True}).json()["state"], len(server.started)

    assert ask(3600) == ("running", 1)
    assert ask(30) == ("fresh", 0)
    serve.MAIN.job["state"] = "running"
    assert ask(30)[0] == "running"  # the page waits for the one that's under way
    serve.MAIN.job["state"] = "idle"
    data.unlink()
    server.started.clear()
    assert owner("/api/refresh", {"prices": True}).json()["state"] == "running" and len(server.started) == 1  # a new person's first dashboard
    assert stranger("/api/refresh", {"prices": True}).status == 401 and len(server.started) == 1


def test_price_update_keeps_new_holdings_waiting_for_their_research(monkeypatch, tmp_path):
    ran = []
    monkeypatch.setattr(serve, "_refresh", lambda site, symbols: ran.append(symbols))
    site = serve.Site("", tmp_path, tmp_path, tmp_path)
    site.job["pending"] = ["NEW"]
    assert serve._start_refresh(site, [], prices=True) and site.job["pending"] == ["NEW"]
    site.job["state"] = "idle"
    assert serve._start_refresh(site, ["NEW"]) and site.job["pending"] == []


def test_publishing_never_leaves_the_page_without_data(tmp_path):
    built, target = tmp_path / "built", tmp_path / "served"
    for folder, names in ((built, ("portfolio.json", "companies/A.json")), (target, ("portfolio.json", "companies/A.json", "companies/SOLD.json"))):
        for n in names:
            (folder / n).parent.mkdir(parents=True, exist_ok=True)
            (folder / n).write_text(json.dumps({"from": folder.name, "filler": "x" * 200_000}), encoding="utf-8")
    stop, bad = threading.Event(), []

    def read():
        while not stop.is_set():
            try:
                json.loads((target / "portfolio.json").read_text(encoding="utf-8"))
            except PermissionError:
                pass
            except Exception as e:  # noqa: BLE001
                bad.append(repr(e))

    reader = threading.Thread(target=read)
    reader.start()
    for _ in range(20):
        serve._publish(built, target)
    stop.set()
    reader.join()
    assert bad == []
    assert sorted(p.name for p in target.rglob("*") if p.is_file()) == ["A.json", "portfolio.json"]
    assert json.loads((target / "portfolio.json").read_text(encoding="utf-8"))["from"] == "built"


def test_sign_out_and_password_change_end_sessions(server):
    phone, laptop = server.browser().sign_up("a@example.com"), server.browser()
    assert laptop("/api/auth/signin", {"email": " A@example.com ", "password": PASSWORD}).status == 200
    stolen = dict(phone.cookies)
    assert phone("/api/auth/signout", {}).status == 200
    phone.cookies = stolen
    assert phone("/data/portfolio.json").status == 401 and laptop("/data/portfolio.json").status == 200

    phone("/api/auth/signin", {"email": "a@example.com", "password": PASSWORD})
    assert laptop("/api/auth/password", {"current": "wrong", "new": "maple ladder 88"}).status == 403
    assert laptop("/api/auth/password", {"current": PASSWORD, "new": "maple ladder 88"}).status == 200
    assert phone("/data/portfolio.json").status == 401 and laptop("/data/portfolio.json").status == 200  # this device stays signed in
    assert phone("/api/auth/signin", {"email": "a@example.com", "password": PASSWORD}).status == 401


def test_session_cookie_and_page_headers(server):
    b = server.browser()
    cookie = b("/api/auth/signup", {"email": "a@example.com", "password": PASSWORD}).headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    for path in ("/", "/data/portfolio.json"):
        r = b(path)
        assert r.headers["Cache-Control"] == "no-store" and r.headers["X-Frame-Options"] == "DENY", path


def test_other_websites_cannot_drive_sign_in(server):
    b, body = server.browser(), {"email": "a@example.com", "password": PASSWORD}
    assert b("/api/auth/signup", body, **{"X-MoneyLens": ""}).status == 403
    assert b("/api/auth/signup", body, Host="evil.example").status == 403
    assert b("/api/auth/signup", body, **{"Content-Type": "text/plain"}).status == 415
    assert not serve.ACCOUNTS.any()


def test_localhost_moves_to_the_address_sign_ins_return_to(server):
    r = server.browser()("/manage/", Host=f"localhost:{server.port}")
    assert r.headers["Location"] == f"http://127.0.0.1:{server.port}/manage/"


# ---------- passwords ----------

def test_password_rules_and_storage(tmp_path):
    a = accounts.Accounts(tmp_path)
    for bad in ("short", "Password123!", "qwerty12345", "aaaaaaaaaaaa", "1234567890", "me@example.com", "x" * 129, None):
        with pytest.raises(accounts.AccountError):
            a.sign_up("me@example.com", bad)
    for bad in ("", "nope", "a@b", "a b@example.com", "<x>@example.com", None):
        with pytest.raises(accounts.AccountError):
            a.sign_up(bad, PASSWORD)
    a.sign_up("me@example.com", PASSWORD)
    token = a.start_session(a.find("email", "me@example.com"))
    stored = (tmp_path / "accounts.db").read_bytes()
    assert PASSWORD.encode() not in stored and token.encode() not in stored
    invite = a.invite("Me again")
    with pytest.raises(accounts.AccountError, match="already an account"):
        a.sign_up("ME@example.com", PASSWORD, invite=invite)
    assert a.invited(invite)  # a mistake doesn't use up the link


def test_guessing_is_slowed_down_and_does_not_reveal_who_has_an_account(tmp_path, monkeypatch):
    a = accounts.Accounts(tmp_path)
    a.sign_up("me@example.com", PASSWORD)
    messages = set()
    for email in ("me@example.com", "nobody@example.com"):
        for _ in range(5):
            with pytest.raises(accounts.AccountError) as e:
                a.sign_in(email, "wrong guess here")
            messages.add(str(e.value))
    assert messages == {"Wrong email or password"}
    with pytest.raises(accounts.AccountError, match="Too many attempts"):
        a.sign_in("me@example.com", PASSWORD)
    now = time.time()
    monkeypatch.setattr(accounts.time, "time", lambda: now + 16 * 60)
    assert a.sign_in("me@example.com", PASSWORD)


def test_sessions_expire(tmp_path, monkeypatch):
    a = accounts.Accounts(tmp_path)
    token = a.start_session(a.sign_up("me@example.com", PASSWORD))
    assert a.session_user(token)["email"] == "me@example.com"
    now = time.time()
    monkeypatch.setattr(accounts.time, "time", lambda: now + 31 * 86400)
    assert a.session_user(token) is None


# ---------- invites ----------

def test_nobody_joins_without_an_invite(server):
    server.browser().sign_up("owner@example.com")
    stranger, answers = server.browser(), set()
    for email in ("new@example.com", "owner@example.com", "not an email"):
        for invite in (None, "", "guess", 1, ["x"], {"x": 1}):
            r = stranger("/api/auth/signup", {"email": email, "password": PASSWORD, "invite": invite})
            answers.add((r.status, r.text))
    assert len(answers) == 1 and answers.pop()[0] == 403  # the same for everyone, so it doesn't reveal who has an account
    assert len(serve.ACCOUNTS.all()) == 1 and stranger("/data/portfolio.json").status == 401


def test_an_invite_makes_one_account_which_cannot_invite_or_see_others(server):
    owner = server.browser().sign_up("owner@example.com")
    made = owner("/api/auth/invites", {"name": " Nina "}).json()
    assert [i["name"] for i in made["invites"]] == ["Nina"] and made["invite"] not in json.dumps(made["invites"])
    assert made["invite"].encode() not in (server.users / "accounts.db").read_bytes()

    nina, body = server.browser(), {"email": "nina@example.com", "password": PASSWORD, "invite": made["invite"]}
    assert nina("/api/auth/invited", {"invite": made["invite"]}).json() == {"name": "Nina"}
    assert nina("/api/auth/signup", body).status == 200
    assert nina("/api/auth/me").json()["user"]["owner"] is False and SECRET not in nina("/api/manage/state").text
    assert server.browser()("/api/auth/signup", {**body, "email": "friend@example.com"}).status == 403  # the link was passed on
    assert server.browser()("/api/auth/invited", {"invite": made["invite"]}).status == 404

    now = owner("/api/auth/invites").json()
    assert now["invites"] == [] and [p["email"] for p in now["people"]] == ["owner@example.com", "nina@example.com"]
    for who, status in ((nina, 403), (server.browser(), 401)):
        assert who("/api/auth/invites").status == status
        for body in ({"name": "Someone"}, {"cancel": "x"}):
            r = who("/api/auth/invites", body)
            assert r.status == status and "owner@example.com" not in r.text
    assert serve.ACCOUNTS.invites() == []


def test_invites_expire_and_can_be_cancelled(tmp_path, monkeypatch):
    a = accounts.Accounts(tmp_path)
    a.sign_up("owner@example.com", PASSWORD)
    cancelled, kept = a.invite("One"), a.invite("Two")
    a.cancel_invite(a.invited(cancelled)["id"])
    assert not a.invited(cancelled) and a.invited(kept)
    now = time.time()
    monkeypatch.setattr(accounts.time, "time", lambda: now + 8 * 86400)
    assert not a.invited(kept) and a.invites() == []
    for token in (cancelled, kept):
        with pytest.raises(accounts.AccountError, match="invite"):
            a.sign_up("late@example.com", PASSWORD, invite=token)
    with pytest.raises(accounts.AccountError, match="name"):
        a.invite("  ")


def test_one_link_used_by_many_people_at_once_makes_one_account(tmp_path):
    a = accounts.Accounts(tmp_path)
    a.sign_up("owner@example.com", PASSWORD)
    token, gate = a.invite("One"), threading.Barrier(6)
    # Past the first check, so only the one inside the transaction is left to stop them.
    def join(n):
        gate.wait()
        try:
            a._create(f"p{n}@example.com", "", None, None, token)
        except accounts.AccountError:
            pass
    people = [threading.Thread(target=join, args=(n,)) for n in range(6)]
    for t in people:
        t.start()
    for t in people:
        t.join()
    assert len(a.all()) == 2


# ---------- Google ----------

@pytest.fixture
def google(server, monkeypatch):
    """Google's side of the sign-in. Set `claims` to change what it says about the person."""
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test")
    g = SimpleNamespace(claims={}, form=None, nonce="")

    def post(url, data, timeout):
        assert url == google_login.TOKEN
        g.form = data
        claims = {"iss": "https://accounts.google.com", "aud": "client", "exp": time.time() + 60, "nonce": g.nonce, "sub": "g-1", "email": "me@example.com", "email_verified": True, "name": "Me", **g.claims}
        body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"id_token": f"h.{body}.s"})

    monkeypatch.setattr(google_login.requests, "post", post)

    def sign_in(browser, finish_in=None, **options):
        url = browser("/api/auth/google", options).json()["url"]
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        g.nonce = q["nonce"]
        assert q["code_challenge_method"] == "S256" and q["redirect_uri"] == f"http://127.0.0.1:{server.port}/callback/google"
        g.callback = f"/callback/google?state={q['state']}&code=abc"
        return (finish_in or browser)(g.callback).headers["Location"]

    g.sign_in = sign_in
    return g


def test_google_creates_an_account_then_finds_it_again(server, google):
    first, again = server.browser(), server.browser()
    assert google.sign_in(first, next="/manage/") == "/manage/"
    assert first("/api/auth/me").json()["user"] == {"email": "me@example.com", "name": "Me", "owner": True, "password": False, "google": True}
    assert google.form["code_verifier"]
    google.claims = {"email": "new-address@example.com"}  # Google's id decides, not the email
    assert google.sign_in(again) == "/" and again("/api/auth/me").json()["user"]["email"] == "me@example.com"
    assert len(serve.ACCOUNTS.all()) == 1
    assert first(google.callback).headers["Location"].endswith("?error=google-expired")  # each link works once


@pytest.mark.parametrize("claims", [{"aud": "another-app"}, {"iss": "https://evil.example"}, {"exp": 1}, {"nonce": "other"}, {"email_verified": False}, {"email_verified": "true"}, {"sub": ""}])
def test_google_answers_that_do_not_check_out_are_refused(server, google, claims):
    google.claims = claims
    b = server.browser()
    assert google.sign_in(b) == "/signin/?error=google-failed"
    assert b("/data/portfolio.json").status == 401 and not serve.ACCOUNTS.any()


def test_google_sign_in_must_finish_in_the_browser_that_started_it(server, google):
    victim = server.browser()
    assert google.sign_in(server.browser(), finish_in=victim) == "/signin/?error=google-expired"
    assert victim("/data/portfolio.json").status == 401


def test_google_never_takes_over_a_password_account_with_the_same_email(server, google):
    squatter = server.browser().sign_up("me@example.com")
    b = server.browser()
    assert google.sign_in(b) == "/signin/?error=use-password"
    assert b("/data/portfolio.json").status == 401
    assert google.sign_in(squatter, link=True) == "/account/?connected=google"  # the account's own user may connect it
    assert google.sign_in(b) == "/"
    other = server.browser().sign_up("other@example.com")
    assert google.sign_in(other, link=True) == "/account/?error=google-taken"


def test_google_needs_an_invite_too(server, google):
    server.browser().sign_up("owner@example.com")
    b = server.browser()
    assert google.sign_in(b) == "/signin/?error=invite-needed"
    assert google.sign_in(b, invite="guess") == "/signin/?error=invite-needed"
    assert b("/data/portfolio.json").status == 401 and len(serve.ACCOUNTS.all()) == 1
    assert google.sign_in(b, invite=serve.ACCOUNTS.invite("Me")) == "/"
    assert google.sign_in(server.browser()) == "/"  # a member signs in without one
    assert serve.ACCOUNTS.invites() == []


def test_google_button_is_off_until_it_is_set_up(server, monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    b = server.browser()
    assert b("/api/auth/me").json() == {"user": None, "google": False, "first": True}
    assert b("/api/auth/google", {}).status == 400


# ---------- files ----------

def test_daily_refresh_covers_other_accounts(tmp_path, monkeypatch):
    a = accounts.Accounts(tmp_path)
    a.sign_up("owner@example.com", PASSWORD)
    busy, empty = a.sign_up("b@example.com", PASSWORD, invite=a.invite("B")), a.sign_up("c@example.com", PASSWORD, invite=a.invite("C"))
    with (a.home(busy) / "holdings.csv").open("a", encoding="utf-8") as f:
        f.write("Mine,MSFT,US,Microsoft Corp,1,1,\n")
    built = []

    def run(cmd, env, **_):
        built.append(env["MONEYLENS_HOME"])
        a.build_dir(busy).mkdir()
        (a.build_dir(busy) / "portfolio.json").write_text("{}", encoding="utf-8")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(accounts.subprocess, "run", run)
    assert accounts.refresh_others(a, []) == 0
    assert built == [str(a.home(busy))]  # the owner's is refreshed by run.ps1 itself, and there's nothing to do for an empty one
    assert (a.data_dir(busy) / "portfolio.json").exists() and not a.data_dir(empty).exists()


def test_account_files_can_never_be_committed():
    for path in ("users/accounts.db", "users/ab12/home/holdings.csv", "users/ab12/data/portfolio.json"):
        assert privacy_check.PRIVATE_PATHS.search(path), path
