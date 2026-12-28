"""Block personal data from reaching git: python -m pipeline.privacy_check [--staged | --outgoing | --history]

Terms are read at check time from your own (git-ignored) data files, so this script never contains them:
portfolio names, symbols, company names, yf symbols from holdings.csv / transactions.csv / portfolios.json,
account ids from accounts.json, and text values from personal.yaml. Words that already appear in the committed *.example.* samples are skipped.
Exact amounts (share counts, costs, balances, portfolio totals) from the same files are blocked as well.
Anything shaped like a login token, API key, password, private key, email address, phone number, tax id or account
number is blocked too, whatever its source. Those rules, and the file rules, need none of your files, so they also
run on GitHub for every push and pull request.

  --staged   (default, used by the pre-commit hook) checks staged file paths and added lines
  --outgoing (used by the pre-push hook) checks local commits not yet on any remote
  --history  checks every commit reachable from any ref
"""

import argparse
import csv
import json
import os
import re
import subprocess
import sys

from .config import ROOT

PRIVATE_PATHS = re.compile(
    r"(^|/)(holdings\.csv|transactions\.csv|dividends\.csv|past_trades\.csv|watchlist\.csv|personal\.yaml|taste\.yaml|portfolios\.json|accounts\.json(\.tmp)?|\.env)$"
    r"|^web/public/data/|^web/out(-demo|-test)?/|^\.cache/|^users/"
    # Broker exports, statements, keys and screenshots. Images are allowed only if the path says they show the demo.
    r"|^(?!.*\.example\.csv$).*\.(csv|xlsx?|pdf|ofx|qfx|pem|key|pfx)$"
    r"|^(?!.*demo).*\.(png|jpe?g|gif|webp|webm|mp4)$",
    re.I,
)
SECRETS = {
    "login token (JWT)": r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}",
    "GitHub token": r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}",
    "API key": r"(?<![A-Za-z0-9])(?:sk-[\w-]{20,}|AIza[\w-]{30,}|AQ\.[\w-]{30,}|GOCSPX-[\w-]{20,}|AKIA[A-Z0-9]{16})",
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "credential value": r"(?i)(?:access_token|refresh_token|api_key|api_secret|jwt_secret|client_secret|password)[\"']?\s*[:=]\s*[\"']?(?=[\w./+-]*\d)[\w./+-]{16,}",
}
PII = {
    "email address": r"(?<![\w.+-])[A-Za-z0-9][\w.+-]*@(?!(?:[\w-]+\.)*(?:example\.(?:com|org)|noreply\.github\.com)\b)(?:[\w-]+\.)+[A-Za-z]{2,}\b",
    "US phone number": r"(?<![\w.])\(?[2-9]\d{2}\)?[-. ][2-9]\d{2}[-. ]\d{4}(?![\w.])",
    "US tax id (SSN)": r"(?<![\w-])\d{3}-\d{2}-\d{4}(?![\w-])",
    "Indian tax id (PAN)": r"\b[A-Z]{3}[PCHFATBLJG][A-Z]\d{4}[A-Z]\b",
    "brokerage account number": r"\b[XYZ](?!12345678)\d{8}\b",
    "Windows user folder": r"(?i)\b[A-Z]:[\\/]+Users[\\/]+(?!you\b|name\b|public\b)\w+",
}
EXAMPLES = ["holdings.example.csv", "watchlist.example.csv", "transactions.example.csv", "personal.example.yaml", "taste.example.yaml"]
# Too generic to flag on their own (column names, exchanges, asset kinds).
COMMON = {
    "usa", "us", "nse", "bse", "fund", "cash", "gold", "commodity", "stock", "etf", "buy", "sell", "untracked",
    "home", "mortgage", "vehicle", "auto", "loan", "car", "now", "true", "false", "none", "null", "india",
}


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace").stdout


def _samples(root) -> str:
    # Other accounts' folders (users/<id>/home) hold no samples of their own.
    return " ".join((d / e).read_text(encoding="utf-8") for d in {root, ROOT} for e in EXAMPLES if (d / e).exists())


def private_terms(root=ROOT) -> set[str]:
    terms: set[str] = set()

    def add(v) -> None:
        v = str(v or "").strip()
        if len(v) >= 3 and v.lower() not in COMMON and re.search(r"[A-Za-z0-9]{3}", v):
            terms.add(v)

    for name, cols in (("holdings.csv", ("portfolio", "symbol", "name", "yf_symbol")), ("transactions.csv", ("Portfolio", "Asset Name", "Ticker")), ("past_trades.csv", ("Asset Name", "Ticker")), ("watchlist.csv", ("symbol", "name"))):
        p = root / name
        if p.exists():
            with p.open(encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    for c in cols:
                        v = row.get(c) or ""
                        add(v.split(":", 1)[-1] if c == "Ticker" else v)
    p = root / "portfolios.json"
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            for v in data if isinstance(data, list) else data.get("order", []):
                add(v)
        except ValueError:
            pass
    p = root / "accounts.json"
    if p.exists():
        try:
            for account_id, a in json.loads(p.read_text(encoding="utf-8")).items():
                if a.get("source") != "file":
                    add(account_id)
        except ValueError:
            pass
    p = root / "personal.yaml"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*-?\s*[\w ]+:\s*['\"]?([^'\"#]+)", line)
            if m and re.search(r"[A-Za-z]", m.group(1)):
                add(m.group(1))

    samples = _samples(root).lower()
    return {t for t in terms if t.lower() not in samples}


NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?!\w)")


def _amounts(text: str) -> set[str]:
    """Distinctive numbers (5+ significant digits), without thousands separators or trailing zeros."""
    out = set()
    for m in NUMBER.finditer(re.sub(r"\d{4}-\d\d-\d\d", " ", text)):
        v = m.group(0).replace(",", "")
        v = v.rstrip("0").rstrip(".") if "." in v else v
        if len(v.replace(".", "").strip("0")) >= 5:
            out.add(v)
    return out


def private_amounts(root=ROOT) -> set[str]:
    found: set[str] = set()
    for name in ("holdings.csv", "transactions.csv", "dividends.csv", "past_trades.csv"):
        p = root / name
        if p.exists():
            with p.open(encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    # A fund's published price isn't personal; everything else numeric is.
                    found |= _amounts(" ".join(str(v or "") for k, v in row.items() if k not in ("price", "prev_close")))
    p = root / "personal.yaml"
    if p.exists():
        found |= _amounts(p.read_text(encoding="utf-8"))
    p = root / "web" / "public" / "data" / "portfolio.json"
    if p.exists():
        d = json.loads(p.read_text(encoding="utf-8"))
        totals: dict[str, float] = {}
        for h in d.get("holdings", []):
            for k in (h["portfolio"], "All"):
                totals[k] = totals.get(k, 0) + (h.get("value_usd") or 0)
        nw = d.get("networth") or {}
        assets, owed, cds = nw.get("assets", 0), nw.get("liabilities", 0), sum(x["value"] for x in nw.get("deposits", []))
        every = totals.get("All", 0)
        for v in [*totals.values(), assets, owed, every + cds, every + assets, every + assets - owed]:
            found |= _amounts(f"{v:.0f} {v:.2f}")
    samples = _samples(root)
    return found - _amounts(samples.replace(",", " "))


def find_leaks(text: str, terms: set[str]) -> list[str]:
    if not terms:
        return []
    # Three-letter tickers are often ordinary words in code, such as "len", so they only count in capitals.
    words = "|".join(f"(?-i:{t})" if re.fullmatch(r"[A-Z]{3}", t) else re.escape(t) for t in sorted(terms, key=len, reverse=True))
    pattern = re.compile(rf"(?<![A-Za-z0-9])({words})(?![A-Za-z0-9])", re.I)
    return sorted({m.group(1) for m in pattern.finditer(text)}, key=str.lower)


def env_secrets(root=ROOT) -> dict[str, str]:
    """Your own keys and passwords from .env, {name: value}, so they are caught whatever they look like."""
    p = root / ".env"
    if not p.exists():
        return {}
    pairs = (line.partition("=") for line in p.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#"))
    values = {name.strip(): value.strip().strip("\"'") for name, _, value in pairs}
    return {n: v for n, v in values.items() if re.search(r"KEY|SECRET|TOKEN|PASSWORD", n, re.I) and len(v) >= 8}


def find_secrets(text: str) -> list[str]:
    """Kinds of secrets and personal details found; never the values, so the report itself doesn't leak them."""
    return [kind for kind, rx in {**SECRETS, **PII}.items() if re.search(rx, text)]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", action="store_true")
    ap.add_argument("--outgoing", action="store_true")
    ap.add_argument("--staged", action="store_true")
    a = ap.parse_args(argv)
    problems: list[str] = []

    if a.history or a.outgoing:
        rng = ["--all"] if a.history else ["--branches", "--not", "--remotes"]
        paths = set(_git("log", *rng, "--name-only", "--format=").splitlines()) - {""}
        # On GitHub, a contributor's own commit email is theirs to publish, so only check it on your machine.
        who = "" if os.environ.get("GITHUB_ACTIONS") else "%an %ae%n"
        text = _git("log", *rng, "-p", "-U0", f"--format={who}%B")
        # Removed lines are fine (they delete data); keep added lines, headers and commit messages.
        text = "\n".join(l for l in text.splitlines() if not l.startswith(("-", "@@", "diff --git", "index ")))
    else:
        paths = set(_git("diff", "--cached", "--name-only", "--diff-filter=ACMR").splitlines())
        text = "\n".join(l[1:] for l in _git("diff", "--cached", "-U0").splitlines() if l.startswith("+") and not l.startswith("+++"))

    problems += [f"personal file: {p}" for p in sorted(paths) if PRIVATE_PATHS.search(p.replace("\\", "/"))]
    homes = [ROOT, *ROOT.glob("users/*/home")]
    leaks = find_leaks(text, set().union(*map(private_terms, homes)))
    problems += [f"personal term: {t}" for t in leaks]
    problems += [f"personal amount: {n}" for n in sorted(_amounts(text) & set().union(*map(private_amounts, homes)))]
    problems += [f"the value of {name} from your .env" for name, value in env_secrets().items() if value in text]
    problems += [f"secret or personal detail: {kind}" for kind in find_secrets(text)]

    if problems:
        print("Privacy check FAILED - personal data would reach git:", file=sys.stderr)
        for p in problems:
            print("  " + p, file=sys.stderr)
        print("Remove it (use synthetic values in tests/samples). Bypass only if certain: git commit --no-verify", file=sys.stderr)
        return 1
    print("Privacy check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
