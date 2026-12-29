"""Accounts: sign-up, passwords, sessions and each person's own data folder.

Stored in users/ (git-ignored). Passwords are kept only as salted scrypt hashes and sessions only as SHA-256 hashes, so
reading accounts.db doesn't let anyone sign in. The first account created is the owner: it uses the files already in this
folder. Every other account needs an invite from the owner and gets its own, empty, users/<id>/ folder.

  python -m pipeline.accounts list                     accounts on this computer
  python -m pipeline.accounts reset-password <email>   set a new password and sign that account out everywhere
  python -m pipeline.accounts refresh [--no-docs]      rebuild every other account's dashboard (run.ps1 does this)
"""

import argparse
import getpass
import hashlib
import hmac
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from collections import deque
from contextlib import closing
from pathlib import Path

import yaml

from .config import ROOT, replace_file

SESSION_DAYS = 30
INVITE_DAYS = 7
NO_INVITE = "Money Lens is invite-only. This invite link has expired, was cancelled or was already used; ask for a new one"
MIN_PASSWORD, MAX_PASSWORD = 10, 128
SCRYPT = {"n": 2**15, "r": 8, "p": 1}
EMAIL = re.compile(r"[^\s@<>\"',;:\\]+@[^\s@<>\"',;:\\]+\.[^\s@<>\"',;:\\.]{2,}")
COMMON = {"password", "passw0rd", "qwerty", "qwertyuiop", "letmein", "welcome", "iloveyou", "moneylens", "admin", "administrator"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL, password TEXT, google_sub TEXT UNIQUE,
  owner INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS one_owner ON users(owner) WHERE owner = 1;
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS invites (token TEXT PRIMARY KEY, id TEXT NOT NULL UNIQUE, name TEXT NOT NULL, expires REAL NOT NULL);
"""


class AccountError(ValueError):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=2**26, dklen=32).hex()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${SCRYPT['n']}${SCRYPT['r']}${SCRYPT['p']}${salt.hex()}${_scrypt(password, salt, **SCRYPT)}"


def password_matches(password: str, stored: str) -> bool:
    _, n, r, p, salt, digest = stored.split("$")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt), int(n), int(r), int(p)), digest)


# Checked when an email is unknown, so a wrong email takes as long to answer as a wrong password.
_NO_ACCOUNT = hash_password(secrets.token_hex(16))


def clean_email(email) -> str:
    email = str(email or "").strip().lower()
    if len(email) > 254 or not EMAIL.fullmatch(email):
        raise AccountError("Enter a valid email address")
    return email


def check_new_password(password, email: str) -> str:
    password = password if isinstance(password, str) else ""
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"Use at least {MIN_PASSWORD} characters for your password")
    if len(password) > MAX_PASSWORD:
        raise AccountError(f"Use at most {MAX_PASSWORD} characters for your password")
    lower = password.lower()
    without_ending = re.sub(r"[\d\W_]+$", "", lower)  # "Password123!" is still "password"
    if lower in (email, email.split("@")[0]) or without_ending in COMMON or len(set(lower)) < 4 or lower in "01234567890123456789":
        raise AccountError("That password is too easy to guess; try a few unrelated words")
    return password


class Limiter:
    """At most `limit` events per key in `window` seconds."""

    def __init__(self, limit: int, window: int) -> None:
        self.limit, self.window, self.events, self.lock = limit, window, {}, threading.Lock()

    def _recent(self, key: str) -> deque:
        now = time.time()
        if len(self.events) > 10_000:
            self.events = {k: q for k, q in self.events.items() if q and q[-1] > now - self.window}
        q = self.events.setdefault(key, deque())
        while q and q[0] <= now - self.window:
            q.popleft()
        return q

    def check(self, key: str) -> None:
        with self.lock:
            q = self._recent(key)
            if len(q) >= self.limit:
                minutes = max(1, round((q[0] + self.window - time.time()) / 60))
                raise AccountError(f"Too many attempts. Try again in {minutes} minute{'s' if minutes > 1 else ''}", 429)

    def add(self, key: str) -> None:
        with self.lock:
            self._recent(key).append(time.time())

    def clear(self, key: str) -> None:
        with self.lock:
            self.events.pop(key, None)


def _clean_name(name) -> str:
    return re.sub(r"[\x00-\x1f<>]", "", str(name or "")).strip()[:60]


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Accounts:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.failures, self.signups = Limiter(5, 15 * 60), Limiter(20, 60 * 60)

    @property
    def _file(self) -> Path:
        return self.folder / "accounts.db"

    def _db(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self._file, timeout=10)
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        return closing(db)

    # ---------- people ----------

    def any(self) -> bool:
        return bool(self.all())

    def all(self) -> list[dict]:
        if not self._file.exists():
            return []
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM users ORDER BY created")]

    def find(self, column: str, value: str) -> dict | None:
        assert column in ("id", "email", "google_sub")
        with self._db() as db:
            row = db.execute(f"SELECT * FROM users WHERE {column} = ?", (value,)).fetchone()
            return dict(row) if row else None

    # ---------- invites ----------

    def invite(self, name) -> str:
        """A token that lets one person create one account. Only its hash is kept, so it can't be shown again."""
        name = _clean_name(name)
        if not name:
            raise AccountError("Enter the name of the person you're inviting")
        token = secrets.token_urlsafe(32)
        with self._db() as db, db:
            db.execute("INSERT INTO invites VALUES (?, ?, ?, ?)", (_digest(token), secrets.token_hex(8), name, time.time() + INVITE_DAYS * 86400))
        return token

    def invites(self) -> list[dict]:
        with self._db() as db, db:
            db.execute("DELETE FROM invites WHERE expires <= ?", (time.time(),))
            return [dict(r) for r in db.execute("SELECT id, name, expires FROM invites ORDER BY expires")]

    def cancel_invite(self, invite_id) -> None:
        with self._db() as db, db:
            db.execute("DELETE FROM invites WHERE id = ?", (str(invite_id),))

    def invited(self, token) -> dict | None:
        """The unused invite behind a link, if it's still good."""
        if not isinstance(token, str) or not token:
            return None
        with self._db() as db:
            row = db.execute("SELECT id, name FROM invites WHERE token = ? AND expires > ?", (_digest(token), time.time())).fetchone()
            return dict(row) if row else None

    def _may_join(self, invite) -> bool:
        return bool(self.invited(invite)) or not self.any()

    def _create(self, email: str, name, password: str | None, google_sub: str | None, invite) -> dict:
        self.signups.check("all")
        self.signups.add("all")
        user_id = secrets.token_hex(8)
        name = _clean_name(name) or email.split("@")[0]
        with self._db() as db, db:
            db.execute("BEGIN IMMEDIATE")
            owner = db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
            # Used up in the same transaction that adds the account, so one link can never make two.
            if not owner and not db.execute("DELETE FROM invites WHERE token = ? AND expires > ?", (_digest(str(invite)), time.time())).rowcount:
                raise AccountError(NO_INVITE, 403)
            try:
                db.execute("INSERT INTO users VALUES (?, ?, ?, ?, ?, ?, ?)", (user_id, email, name, password, google_sub, int(owner), time.time()))
            except sqlite3.IntegrityError:
                raise AccountError("There's already an account with this email; sign in instead", 409) from None
        user = self.find("id", user_id)
        if not owner:
            self._new_home(user)
        return user

    def sign_up(self, email, password, name="", invite="") -> dict:
        if not self._may_join(invite):  # before anything else, so strangers can't learn who has an account
            raise AccountError(NO_INVITE, 403)
        email = clean_email(email)
        return self._create(email, name, hash_password(check_new_password(password, email)), None, invite)

    def sign_in(self, email, password) -> dict:
        email = clean_email(email)
        self.failures.check(email)
        user = self.find("email", email)
        password = password if isinstance(password, str) else ""
        ok = len(password) <= MAX_PASSWORD and password_matches(password, (user or {}).get("password") or _NO_ACCOUNT)
        if not (ok and user and user["password"]):
            self.failures.add(email)
            raise AccountError("Wrong email or password", 401)
        self.failures.clear(email)
        return user

    def google(self, sub: str, email: str, name: str, link_to: dict | None = None, invite="") -> dict:
        """The account for a verified Google identity, creating it on first use if the person was invited.

        An existing password account with the same email is never joined automatically: anyone could have created it with
        someone else's address. Its owner signs in with the password first, then connects Google (`link_to`).
        """
        user = self.find("google_sub", sub)
        if link_to:
            if user and user["id"] != link_to["id"]:
                raise AccountError("google-taken")
            with self._db() as db, db:
                db.execute("UPDATE users SET google_sub = ? WHERE id = ?", (sub, link_to["id"]))
            return self.find("id", link_to["id"])
        if user:
            return user
        if self.find("email", clean_email(email)):
            raise AccountError("use-password")
        if not self._may_join(invite):
            raise AccountError("invite-needed", 403)
        return self._create(clean_email(email), name, None, sub, invite)

    def change_password(self, user: dict, current, new) -> None:
        """Change the password, or add one to a Google-only account, and sign out every device."""
        if user["password"]:
            self.failures.check(user["email"])
            if not isinstance(current, str) or len(current) > MAX_PASSWORD or not password_matches(current, user["password"]):
                self.failures.add(user["email"])
                raise AccountError("Your current password isn't right", 403)
        self.set_password(user, new)

    def set_password(self, user: dict, new) -> None:
        stored = hash_password(check_new_password(new, user["email"]))
        with self._db() as db, db:
            db.execute("UPDATE users SET password = ? WHERE id = ?", (stored, user["id"]))
            db.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
        self.failures.clear(user["email"])

    # ---------- sessions ----------

    def start_session(self, user: dict) -> str:
        token = secrets.token_urlsafe(32)
        with self._db() as db, db:
            db.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
            db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (_digest(token), user["id"], time.time() + SESSION_DAYS * 86400))
        return token

    def session_user(self, token: str) -> dict | None:
        if not token or not self._file.exists():
            return None
        with self._db() as db:
            row = db.execute("SELECT users.* FROM sessions JOIN users ON users.id = user_id WHERE token = ? AND expires > ?", (_digest(token), time.time())).fetchone()
            return dict(row) if row else None

    def end_session(self, token: str, everywhere: bool = False) -> None:
        user = self.session_user(token)
        if not user:
            return
        with self._db() as db, db:
            if everywhere:
                db.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
            else:
                db.execute("DELETE FROM sessions WHERE token = ?", (_digest(token),))

    # ---------- each person's files ----------

    def home(self, user: dict) -> Path:
        return self.folder / user["id"] / "home"

    def build_dir(self, user: dict) -> Path:
        return self.folder / user["id"] / "build"

    def data_dir(self, user: dict) -> Path:
        return self.folder / user["id"] / "data"

    def _new_home(self, user: dict) -> None:
        home = self.home(user)
        home.mkdir(parents=True)
        # Empty files rather than none: with none, the app falls back to the sample portfolio.
        (home / "holdings.csv").write_text("portfolio,symbol,exchange,name,quantity,avg_cost,cost_basis_usd\n", encoding="utf-8")
        (home / "personal.yaml").write_text("{}\n", encoding="utf-8")

    def env(self, user: dict) -> dict[str, str]:
        """Environment that points the pipeline at this person's files."""
        return {**os.environ, "MONEYLENS_HOME": str(self.home(user)), "MONEYLENS_OUT": str(self.build_dir(user))}


ACCOUNTS = Accounts(ROOT / "users")


def publish(built: Path, target: Path) -> None:
    """Copy generated data to where it's served from, file by file, so an open page never finds it missing or half-copied."""
    names = {p.relative_to(built) for p in built.rglob("*.json")}
    for name in sorted(names, key=lambda n: n.name == "portfolio.json"):  # the overview last
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        tmp = target / name.with_name(name.name + ".tmp")
        shutil.copyfile(built / name, tmp)
        replace_file(tmp, target / name)
    for old in target.rglob("*.json"):
        if old.relative_to(target) not in names:
            old.unlink(missing_ok=True)


def _has_something(home: Path) -> bool:
    """Whether a person has added anything yet: a holding, a watched stock, or a home, loan, car or CD."""
    rows = any(f.exists() and len(f.read_text(encoding="utf-8").split("\n", 2)) > 2 for f in (home / "holdings.csv", home / "transactions.csv", home / "watchlist.csv"))
    personal = home / "personal.yaml"
    return rows or (personal.exists() and any((yaml.safe_load(personal.read_text(encoding="utf-8")) or {}).get(k) for k in ("home", "loans", "vehicles", "deposits")))


def refresh_others(accounts: Accounts, extra: list[str]) -> int:
    failed = 0
    for user in accounts.all():
        if user["owner"] or not _has_something(accounts.home(user)):
            continue
        run = subprocess.run([sys.executable, "-m", "pipeline.build", "--no-ai", *extra], cwd=ROOT, env=accounts.env(user), capture_output=True)
        if run.returncode:
            failed += 1
            continue
        publish(accounts.build_dir(user), accounts.data_dir(user))
    print(f"Other accounts: {failed} could not be refreshed." if failed else "Other accounts are up to date.")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    sub.add_parser("reset-password").add_argument("email")
    sub.add_parser("refresh").add_argument("--no-docs", action="store_true")
    a = ap.parse_args(argv)
    if a.command == "refresh":
        return refresh_others(ACCOUNTS, ["--no-docs"] if a.no_docs else [])
    if a.command == "list":
        for u in ACCOUNTS.all():
            ways = " + ".join(w for w, on in (("password", u["password"]), ("Google", u["google_sub"])) if on)
            print(f"{u['email']}  {ways}{'  (owner)' if u['owner'] else ''}")
        return 0
    user = ACCOUNTS.find("email", a.email.strip().lower())
    if not user:
        print("No account with that email.")
        return 1
    new = getpass.getpass("New password: ")
    if new != getpass.getpass("Repeat it: "):
        print("The passwords don't match; nothing changed.")
        return 1
    try:
        ACCOUNTS.set_password(user, new)
    except AccountError as e:
        print(e)
        return 1
    print("Password changed. That account is signed out everywhere.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
