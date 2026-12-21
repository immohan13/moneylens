import hashlib
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache"
OUT = ROOT / "web" / "public" / "data"

load_dotenv(ROOT / ".env")


def _personal_or_example(env: str, name: str) -> Path:
    """Your own file (git-ignored) if present, otherwise the committed sample, e.g. holdings.example.csv."""
    if os.getenv(env):
        return Path(os.environ[env])
    own = ROOT / name
    stem, dot, ext = name.rpartition(".")
    return own if own.exists() else ROOT / f"{stem}.example{dot}{ext}"


HOLDINGS_FILE = _personal_or_example("HOLDINGS_FILE", "holdings.csv")
TRANSACTIONS_FILE = _personal_or_example("TRANSACTIONS_FILE", "transactions.csv")
TASTE_FILE = _personal_or_example("TASTE_FILE", "taste.yaml")
PERSONAL_FILE = _personal_or_example("PERSONAL_FILE", "personal.yaml")
SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "moneylens personal-research admin@example.com")
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


def sha(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:24]


def cache_get(namespace: str, key: str, max_age_hours: float | None = None):
    path = CACHE / namespace / f"{key}.json"
    if not path.exists():
        return None
    if max_age_hours is not None and time.time() - path.stat().st_mtime > max_age_hours * 3600:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def cache_put(namespace: str, key: str, value) -> None:
    path = CACHE / namespace / f"{key}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8")
