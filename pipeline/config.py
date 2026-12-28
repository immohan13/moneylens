import hashlib
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache"
# Where the user's own files live. The demo (pipeline.demo) points both of these at its own folder of sample data.
_DEMO_HOME = os.getenv("MONEYLENS_HOME")
HOME = Path(_DEMO_HOME) if _DEMO_HOME else ROOT
OUT = Path(os.environ["MONEYLENS_OUT"]) if os.getenv("MONEYLENS_OUT") else ROOT / "web" / "public" / "data"

load_dotenv(ROOT / ".env")


def _personal_or_example(env: str, name: str, group: tuple[str, ...] = ()) -> Path:
    """Your own file (git-ignored) if present, otherwise the committed sample, e.g. holdings.example.csv.

    Files in `group` are treated as one data set: once you have any of them, samples aren't mixed in.
    """
    if os.getenv(env) and not _DEMO_HOME:
        return Path(os.environ[env])
    own = HOME / name
    stem, dot, ext = name.rpartition(".")
    if own.exists() or any((HOME / g).exists() for g in group):
        return own
    return ROOT / f"{stem}.example{dot}{ext}"


_DATA = ("holdings.csv", "transactions.csv")
HOLDINGS_FILE = _personal_or_example("HOLDINGS_FILE", "holdings.csv", _DATA)
TRANSACTIONS_FILE = _personal_or_example("TRANSACTIONS_FILE", "transactions.csv", _DATA)
PAST_TRADES_FILE = HOME / "past_trades.csv"  # optional; no sample
TASTE_FILE = _personal_or_example("TASTE_FILE", "taste.yaml")
PERSONAL_FILE = _personal_or_example("PERSONAL_FILE", "personal.yaml")
SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "moneylens personal-research admin@example.com")
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


def sha(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:24]


def replace_file(new: Path, path: Path) -> None:
    """Put `new` in place of `path` in one step, so nobody can read a half-written file."""
    for attempt in range(40):
        try:
            os.replace(new, path)
            return
        except PermissionError:  # on Windows, while someone is reading it
            if attempt == 39:
                raise
            time.sleep(0.05)


def write_json(path: Path, value) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    replace_file(tmp, path)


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
