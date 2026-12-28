import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import offline

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


@pytest.fixture(scope="session")
def world(tmp_path_factory):
    """Dashboard data built by the real pipeline from the made-up household in offline.py."""
    base = tmp_path_factory.mktemp("world")
    home, out = base / "home", base / "out"
    offline.write_home(home)
    run = subprocess.run([sys.executable, str(ROOT / "tests" / "offline.py"), str(home), str(out), str(base / "cache")], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert run.returncode == 0, run.stderr[-3000:]
    env = {**os.environ, "MONEYLENS_HOME": str(home), "MONEYLENS_OUT": str(out)}
    return SimpleNamespace(home=home, out=out, env=env, data=json.loads((out / "portfolio.json").read_text(encoding="utf-8")))


def _unavailable(reason: str):
    # On GitHub a missing browser or build is a failure, so these tests can never be skipped unnoticed.
    (pytest.fail if os.environ.get("REQUIRE_UI") else pytest.skip)(reason)


@pytest.fixture(scope="session")
def built_web():
    """The current web code, built once per version of the source and kept in .cache."""
    files = [p for d in ("app", "components", "lib", "public") for p in (WEB / d).rglob("*") if p.is_file() and (WEB / "public" / "data") not in p.parents]
    files += [WEB / f for f in ("package-lock.json", "next.config.mjs", "tsconfig.json", "postcss.config.mjs") if (WEB / f).exists()]
    digest = hashlib.sha256()
    for p in sorted(files):
        digest.update(p.relative_to(WEB).as_posix().encode() + p.read_bytes().replace(b"\r\n", b"\n"))
    site = ROOT / ".cache" / "ui-test" / digest.hexdigest()[:16]
    if not (site / "index.html").exists():
        next_bin = WEB / "node_modules" / "next" / "dist" / "bin" / "next"
        if not next_bin.exists():
            _unavailable("web/node_modules is missing; run `npm ci` in web/")
        built = WEB / "out-test"
        shutil.rmtree(built, ignore_errors=True)
        run = subprocess.run(["node", str(next_bin), "build"], cwd=WEB, env={**os.environ, "DIST_DIR": "out-test", "NEXT_TELEMETRY_DISABLED": "1"}, capture_output=True, text=True, encoding="utf-8")
        assert run.returncode == 0, (run.stdout + run.stderr)[-3000:]
        shutil.rmtree(built / "data", ignore_errors=True)  # copied from web/public: your own data
        shutil.rmtree(site.parent, ignore_errors=True)
        site.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(built), site)
    return site


@pytest.fixture(scope="session")
def browser():
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        _unavailable("playwright is missing; run `pip install -r requirements.txt`")
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(channel=os.environ.get("UI_BROWSER") or ("msedge" if sys.platform == "win32" else "chrome"))
        except Error as e:
            _unavailable(f"no browser for the page tests: {str(e).splitlines()[0]}")
        yield b
        b.close()


@pytest.fixture
def app(world, built_web, browser, tmp_path, monkeypatch):
    """The app in a real browser, signed in, served by the real server from the made-up data. Fails on any page error or outside request."""
    from pipeline import accounts, serve

    web, home = tmp_path / "web", tmp_path / "home"
    shutil.copytree(built_web, web)
    shutil.copytree(world.out, web / "data")
    shutil.copytree(world.home, home)
    monkeypatch.setattr(serve, "MAIN", serve.Site("", web, home, tmp_path / "out"))
    monkeypatch.setattr(serve, "ACCOUNTS", accounts.Accounts(tmp_path / "users"))
    monkeypatch.setattr(serve, "PEOPLE", {})
    monkeypatch.setattr(serve, "_start_refresh", lambda site, symbols, prices=False: True)
    monkeypatch.setattr(serve, "_quick_quote", lambda symbol, exchange: None)
    monkeypatch.setattr(serve.kite.CONNECTION, "status", lambda: {"accounts": [], "error": ""})
    httpd = serve.Server(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}"

    context = browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    owner = serve.ACCOUNTS.sign_up("owner@example.com", "violet kettle orbit", "Olive Owner")
    context.add_cookies([{"name": serve.SESSION_COOKIE, "value": serve.ACCOUNTS.start_session(owner), "url": url, "httpOnly": True, "sameSite": "Lax"}])
    page = context.new_page()
    problems = []
    page.on("pageerror", lambda e: problems.append(f"error: {e}"))
    page.on("console", lambda m: m.type == "error" and problems.append(f"console: {m.text}"))
    page.on("request", lambda r: r.url.startswith((url, "data:", "blob:")) or problems.append(f"outside request: {r.url}"))

    def open_page(path="/", tab=None):
        page.goto(url + path)
        if path == "/":
            page.wait_for_selector("[role=tab]")
        if tab:
            page.get_by_role("tab", name=tab, exact=True).click()
        return page

    yield SimpleNamespace(page=page, open=open_page, url=url, web=web, home=home, data=world.data, context=context, problems=problems)
    context.close()
    httpd.shutdown()
    httpd.server_close()
    assert not problems, problems
