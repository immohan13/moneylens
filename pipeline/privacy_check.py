"""Block personal data from reaching git: python -m pipeline.privacy_check [--staged | --history]

Terms are read at check time from your own (git-ignored) data files, so this script never contains them:
portfolio names, symbols, company names, yf symbols from holdings.csv / transactions.csv / portfolios.json,
account ids from accounts.json, and text values from personal.yaml. Words that already appear in the committed *.example.* samples are skipped.
Anything shaped like a login token, API key, password or private key is blocked too, whatever its source.

  --staged   (default, used by the pre-commit hook) checks staged file paths and added lines
  --outgoing (used by the pre-push hook) checks local commits not yet on any remote
  --history  checks every commit reachable from any ref
"""

import argparse
import csv
import json
import re
import subprocess
import sys

from .config import ROOT

PRIVATE_PATHS = re.compile(
    r"(^|/)(holdings\.csv|transactions\.csv|dividends\.csv|personal\.yaml|taste\.yaml|portfolios\.json|accounts\.json(\.tmp)?|\.env)$"
    r"|^web/public/data/|^web/out(-demo)?/|^\.cache/"
)
SECRETS = {
    "login token (JWT)": r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}",
    "GitHub token": r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}",
    "API key": r"(?<![A-Za-z0-9])(?:sk-[\w-]{20,}|AIza[\w-]{30,}|AKIA[A-Z0-9]{16})",
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "credential value": r"(?i)(?:access_token|refresh_token|api_key|api_secret|jwt_secret|client_secret|password)[\"']?\s*[:=]\s*[\"']?(?=[\w./+-]*\d)[\w./+-]{16,}",
}
EXAMPLES = ["holdings.example.csv", "transactions.example.csv", "personal.example.yaml", "taste.example.yaml"]
# Too generic to flag on their own (column names, exchanges, asset kinds).
COMMON = {
    "usa", "us", "nse", "bse", "fund", "cash", "gold", "commodity", "stock", "etf", "buy", "sell", "untracked",
    "home", "mortgage", "vehicle", "auto", "loan", "car", "now", "true", "false", "none", "null", "india",
}


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace").stdout


def private_terms(root=ROOT) -> set[str]:
    terms: set[str] = set()

    def add(v) -> None:
        v = str(v or "").strip()
        if len(v) >= 3 and v.lower() not in COMMON and re.search(r"[A-Za-z0-9]{3}", v):
            terms.add(v)

    for name, cols in (("holdings.csv", ("portfolio", "symbol", "name", "yf_symbol")), ("transactions.csv", ("Portfolio", "Asset Name", "Ticker"))):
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

    samples = " ".join((root / e).read_text(encoding="utf-8").lower() for e in EXAMPLES if (root / e).exists())
    return {t for t in terms if t.lower() not in samples}


def find_leaks(text: str, terms: set[str]) -> list[str]:
    if not terms:
        return []
    pattern = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)) + r")(?![A-Za-z0-9])", re.I)
    return sorted({m.group(1) for m in pattern.finditer(text)}, key=str.lower)


def find_secrets(text: str) -> list[str]:
    """Kinds of secrets found; never the values, so the report itself doesn't leak them."""
    return [kind for kind, rx in SECRETS.items() if re.search(rx, text)]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", action="store_true")
    ap.add_argument("--outgoing", action="store_true")
    ap.add_argument("--staged", action="store_true")
    a = ap.parse_args(argv)
    problems: list[str] = []

    if a.history or a.outgoing:
        rng = ["--all"] if a.history else ["--branches", "--not", "--remotes"]
        paths = set(_git("log", *rng, "--name-only", "--format=").split())
        text = _git("log", *rng, "-p", "-U0", "--format=%an %ae%n%B")
        # Removed lines are fine (they delete data); keep added lines, headers and commit messages.
        text = "\n".join(l for l in text.splitlines() if not l.startswith(("-", "@@", "diff --git", "index ")))
    else:
        paths = set(_git("diff", "--cached", "--name-only", "--diff-filter=ACMR").split())
        text = "\n".join(l[1:] for l in _git("diff", "--cached", "-U0").splitlines() if l.startswith("+") and not l.startswith("+++"))

    problems += [f"personal file: {p}" for p in sorted(paths) if PRIVATE_PATHS.search(p.replace("\\", "/"))]
    leaks = find_leaks(text, private_terms())
    problems += [f"personal term: {t}" for t in leaks]
    problems += [f"secret: {kind}" for kind in find_secrets(text)]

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
