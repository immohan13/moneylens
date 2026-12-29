"""Sign in with Google (OpenID Connect, authorization code flow with PKCE).

Needs GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env; see docs/sign-in.md. Only the name, email and Google's account id
are requested, and Google's tokens are discarded once those are read.
"""

import base64
import hashlib
import json
import os
import secrets
import threading
import time
import urllib.parse

import requests

AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
ISSUERS = {"https://accounts.google.com", "accounts.google.com"}
TTL = 10 * 60


class GoogleError(RuntimeError):
    """`code` is shown as a message on the sign-in page (web/lib/auth.ts)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _claims(id_token: str) -> dict:
    # Read straight from Google's token endpoint over TLS, which OpenID Connect accepts in place of checking the signature.
    body = id_token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


class Google:
    def __init__(self) -> None:
        self.lock, self.pending = threading.Lock(), {}

    @property
    def configured(self) -> bool:
        return bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET"))

    def start(self, redirect: str, next_path: str, link_user: str | None, invite: str = "") -> tuple[str, str]:
        """(Google's sign-in URL, state). The state also goes in a cookie, so only the browser that started can finish."""
        if not self.configured:
            raise GoogleError("google-off")
        state, verifier, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(64), secrets.token_urlsafe(16)
        with self.lock:
            now = time.time()
            self.pending = {s: p for s, p in self.pending.items() if now - p["at"] < TTL}
            if len(self.pending) >= 1000:
                raise GoogleError("google-failed")
            self.pending[state] = {"verifier": verifier, "nonce": nonce, "redirect": redirect, "next": next_path, "link": link_user, "invite": invite, "at": now}
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return f"{AUTHORIZE}?" + urllib.parse.urlencode({
            "client_id": os.environ["GOOGLE_CLIENT_ID"], "redirect_uri": redirect, "response_type": "code", "scope": "openid email profile",
            "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account",
        }), state

    def finish(self, query: dict[str, str], cookie_state: str) -> tuple[dict, dict]:
        """(verified identity {sub, email, name}, what was passed to `start`)."""
        state = query.get("state", "")
        if not state or not secrets.compare_digest(state.encode(), cookie_state.encode()):
            raise GoogleError("google-expired")
        with self.lock:
            p = self.pending.pop(state, None)
        if not p or time.time() - p["at"] > TTL:
            raise GoogleError("google-expired")
        if query.get("error") or not query.get("code"):
            raise GoogleError("google-cancelled")
        client = os.environ["GOOGLE_CLIENT_ID"]
        try:
            r = requests.post(TOKEN, data={
                "grant_type": "authorization_code", "code": query["code"], "redirect_uri": p["redirect"], "code_verifier": p["verifier"],
                "client_id": client, "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
            }, timeout=20)
            r.raise_for_status()
            c = _claims(r.json()["id_token"])
            valid = c["iss"] in ISSUERS and c["aud"] == client and c["exp"] > time.time() and c["email_verified"] is True
            valid = valid and secrets.compare_digest(str(c["nonce"]).encode(), p["nonce"].encode())
            identity = {"sub": str(c["sub"]), "email": str(c["email"]), "name": str(c.get("name") or "")}
        except (requests.RequestException, KeyError, ValueError, IndexError, TypeError):
            raise GoogleError("google-failed") from None
        if not valid or not identity["sub"]:
            raise GoogleError("google-failed")
        return identity, p


GOOGLE = Google()
