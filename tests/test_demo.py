import json
import threading
import urllib.error
import urllib.request

import pytest

from pipeline import accounts, demo, serve

SECRET = "REAL-SECRET-FUND"
HEAD = "portfolio,symbol,exchange,name,quantity,avg_cost\n"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


@pytest.fixture
def server(tmp_path, monkeypatch):
    """A running server whose main site is full of a marker string that must never show up under /demo."""
    for name, owner in (("main", SECRET), ("demo", "Sample")):
        web, home = tmp_path / name / "web", tmp_path / name / "home"
        for d in (web / "manage", web / "data", home):
            d.mkdir(parents=True)
        for f in (web / "index.html", web / "manage" / "index.html", web / "data" / "portfolio.json"):
            f.write_text(owner, encoding="utf-8")
        (home / "holdings.csv").write_text(f"{HEAD}{owner},AAPL,US,{owner},1,1\n", encoding="utf-8")
        monkeypatch.setattr(serve, name.upper(), serve.Site("" if name == "main" else "/demo", web, home, tmp_path / name / "out"))
    monkeypatch.setattr(serve, "ACCOUNTS", accounts.Accounts(tmp_path / "users"))
    session = serve.ACCOUNTS.start_session(serve.ACCOUNTS.sign_up("owner@example.com", "violet kettle orbit"))
    started = []
    monkeypatch.setattr(serve, "_start_refresh", lambda site, symbols, prices=False: started.append(site.prefix) or True)
    monkeypatch.setattr(serve.kite.CONNECTION, "status", lambda: {"accounts": [{"id": SECRET}], "error": ""})
    httpd = serve.Server(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def request(path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}{path}", data=None if body is None else json.dumps(body).encode(), headers={"X-MoneyLens": "1", "Content-Type": "application/json", "Cookie": f"ml_session={session}"})
        try:
            with urllib.request.build_opener(NoRedirect).open(req) as r:
                return r.status, r.read().decode(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), e.headers

    request.started, request.root = started, tmp_path
    yield request
    httpd.shutdown()
    httpd.server_close()


def test_demo_never_serves_real_data(server):
    assert SECRET in server("/")[1] and SECRET in server("/api/manage/state")[1]  # the marker is really there
    for path in ("/demo/", "/demo/manage/", "/demo/data/portfolio.json", "/demo/api/manage/state"):
        status, body, _ = server(path)
        assert status == 200 and "Sample" in body and SECRET not in body, path
    for path in ("/demo/api/kite/status", "/demo/api/status", "/demo/api/ping", "/demo/%2e%2e/index.html", "/demo/..%5c..%5cmain/web/index.html", "/demo/missing", "/demo?x=1"):
        assert SECRET not in server(path)[1], path


def test_demo_redirects_stay_in_the_demo(server):
    for path in ("/demo", "/demo/manage"):
        status, _, headers = server(path)
        assert status == 301 and headers["Location"].startswith("/demo"), path


def test_demo_edits_only_touch_demo_files(server):
    real = (server.root / "main" / "home" / "holdings.csv").read_bytes()
    status, body, _ = server("/demo/api/manage", {"action": "portfolio.rename", "old": "Sample", "new": "Renamed"})
    assert status == 200 and "Renamed" in body and SECRET not in body
    assert server("/demo/api/refresh", {})[0] == 200
    assert (server.root / "main" / "home" / "holdings.csv").read_bytes() == real and server.started == ["/demo"]
    for action in ("login", "preview", "commit", "file", "logout"):
        assert server(f"/demo/api/kite/{action}", {"portfolio": SECRET})[0] == 400


def test_demo_pipeline_ignores_personal_file_overrides(monkeypatch, tmp_path):
    import subprocess
    import sys

    demo.seed(tmp_path / "home")
    env = {**demo.env(), "MONEYLENS_HOME": str(tmp_path / "home"), "HOLDINGS_FILE": "C:/real/holdings.csv", "PERSONAL_FILE": "C:/real/personal.yaml"}
    code = "from pipeline import config as c, dividends as d; print(c.HOLDINGS_FILE, c.TRANSACTIONS_FILE, c.PERSONAL_FILE, c.TASTE_FILE, d.load_recorded.__defaults__[0], sep='\\n')"
    paths = subprocess.run([sys.executable, "-c", code], cwd=demo.ROOT, env=env, capture_output=True, text=True, check=True).stdout.split("\n")[:5]
    assert all(p.startswith(str(tmp_path / "home")) for p in paths), paths
