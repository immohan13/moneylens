"""AI insights via any OpenAI-compatible endpoint, with a keyword-ranked fallback when no LLM is configured.

Configure with env vars (in .env locally, or Actions secrets/variables):
  LLM_PROVIDER  "foundry" for Microsoft Foundry Local (endpoint and model id are discovered automatically)
  LLM_MODEL     e.g. phi-4-mini (Foundry alias), gemini-2.5-flash, gpt-4.1-mini, llama3.1
  LLM_API_KEY   provider key (not needed for local models)
  LLM_BASE_URL  e.g. https://generativelanguage.googleapis.com/v1beta/openai/ , http://localhost:11434/v1
                (omit for api.openai.com or Foundry Local)
  LLM_CONCURRENCY  max parallel LLM calls (default 1 for local providers, 4 otherwise)
"""

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from .config import cache_get, cache_put, sha

log = logging.getLogger(__name__)

SOURCE_KINDS = ["transcript", "results", "presentation", "annual", "quarterly", "earnings", "news", "filing"]


def _foundry_exe() -> str | None:
    found = shutil.which("foundry")
    if found:
        return found
    candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps" / "foundry.exe"
    return str(candidate) if candidate.exists() else None


def _foundry(exe: str, *args: str, timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def foundry_endpoint(alias: str) -> tuple[str, str] | None:
    """Start Foundry Local if needed, load the model, and return (base_url, model_id)."""
    exe = _foundry_exe()
    if not exe:
        log.warning("LLM_PROVIDER=foundry but the foundry CLI isn't installed (winget install Microsoft.FoundryLocal)")
        return None
    status = _foundry(exe, "server", "status", "-o", "json", timeout=60)
    info = json.loads(status.stdout or "{}") if status.returncode == 0 else {}
    if not info.get("running"):
        _foundry(exe, "server", "start", timeout=180)
        info = json.loads(_foundry(exe, "server", "status", "-o", "json", timeout=60).stdout or "{}")
    urls = info.get("webUrls") or []
    if not urls:
        log.warning("Foundry Local service didn't report a URL")
        return None
    loaded = _foundry(exe, "model", "load", alias)
    if loaded.returncode != 0:
        log.warning("foundry model load %s failed: %s", alias, (loaded.stderr or loaded.stdout)[-300:])
        return None
    base = urls[0].rstrip("/") + "/v1"
    ids = [m["id"] for m in requests.get(base + "/models", timeout=30).json().get("data", [])]
    # Loaded variant reported by the CLI, e.g. "Loaded 'phi-4-mini' (GPU variant 'Phi-4-mini-instruct-generic-gpu:5')".
    m = re.search(r"variant '([^']+)'", loaded.stdout or "")
    model_id = m.group(1) if m and m.group(1) in ids else next((i for i in ids if i.lower().startswith(alias.lower())), None)
    if not model_id:
        log.warning("Foundry Local has no model matching %r", alias)
        return None
    return base, model_id


class LLM:
    def __init__(self, disabled: bool = False):
        self.provider = os.getenv("LLM_PROVIDER", "").strip().lower()
        # Several models may be listed, separated by commas: the next one takes over when one is busy or its daily free limit is used up.
        self.models = [m.strip() for m in os.getenv("LLM_MODEL", "").split(",") if m.strip()]
        self.model = self.models[0] if self.models else ""
        self._usable = list(self.models)
        self.base_url = os.getenv("LLM_BASE_URL", "").strip() or None
        api_key = os.getenv("LLM_API_KEY", "").strip()
        self.min_interval = float(os.getenv("LLM_MIN_INTERVAL", "0"))
        self.alias = self.model
        if not disabled and self.provider == "foundry" and self.model:
            resolved = foundry_endpoint(self.model)
            if resolved:
                self.base_url, self.model = resolved
            else:
                self.model = ""
        local = self.provider == "foundry" or bool(self.base_url and re.search(r"//(localhost|127\.0\.0\.1)", self.base_url))
        self.local, self._secret = local, api_key
        self.enabled = not disabled and bool(self.model and (api_key or self.base_url))
        self._lock = threading.Lock()
        self._slots = threading.Semaphore(int(os.getenv("LLM_CONCURRENCY", "1" if local else "4")))
        self._last = 0.0
        self.client = None
        if self.enabled:
            from openai import OpenAI

            self.client = OpenAI(base_url=self.base_url, api_key=api_key or "not-needed", timeout=420 if local else 120, max_retries=0)

    @property
    def label(self) -> str:
        if not self.enabled:
            return "keyword-fallback"
        return f"{self.alias} (local)" if self.provider == "foundry" else self.model

    @property
    def labels(self) -> list[str]:
        """Every name an insight from this setup may carry."""
        return [self.label] if self.provider == "foundry" else self.models

    def _set_aside(self, used: str, for_good: bool) -> bool:
        """Drop a model whose daily limit is used up, or move a busy one to the back. False when none is left."""
        with self._lock:
            if used in self._usable and (for_good or used == self.model):
                self._usable.remove(used)
                if not for_good:
                    self._usable.append(used)
            if not self._usable:
                return False
            if self.model != self._usable[0]:
                self.model = self._usable[0]
                log.info("AI: %s %s; using %s", used, "has reached its daily limit" if for_good else "is busy", self.model)
            return True

    def json(self, system: str, user: str, cache_on: str | None = None, max_tokens: int | None = None) -> dict | None:
        """Call the model for a JSON object. `cache_on` keys the cache on stable inputs (e.g. excluding live prices)."""
        if not self.enabled:
            return None
        key = sha(self.models[0] if self.models else self.model, system, cache_on if cache_on is not None else user)
        hit = cache_get("llm", key)
        if hit is not None:
            return hit
        with self._slots:
            # Hosted models spend part of this on reasoning before they answer; small local ones just get slow.
            return self._call(key, system, user, max_tokens or (900 if self.local else 8000))

    def _call(self, key: str, system: str, user: str, max_tokens: int) -> dict | None:
        from openai import APIConnectionError, InternalServerError, RateLimitError

        json_mode, busy = True, 0
        while True:
            model = self.model
            try:
                if self.min_interval:
                    with self._lock:
                        wait = self.min_interval - (time.time() - self._last)
                        if wait > 0:
                            time.sleep(wait)
                        self._last = time.time()
                extra = {"response_format": {"type": "json_object"}} if json_mode else {}
                r = self.client.chat.completions.create(
                    model=model,
                    temperature=0.2,
                    max_tokens=max_tokens,
                    messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                    **extra,
                )
                data = _parse_json(r.choices[0].message.content or "")
                if data is not None:
                    data["_model"] = model
                    cache_put("llm", key, data)
                    return data
            except (APIConnectionError, InternalServerError, RateLimitError) as e:  # includes timeouts
                if self.local:
                    log.warning("LLM call failed: %s", type(e).__name__)
                    return None
                used_up = isinstance(e, RateLimitError) and _DAILY_LIMIT.search(e.response.text)
                if not self._set_aside(model, for_good=bool(used_up)):
                    log.warning("AI: the daily limit of every configured model is used up")
                    return None
                if not used_up:
                    # Busy replies count towards a free plan's daily limit, so only a few tries, with a pause after each round.
                    busy += 1
                    if busy >= 2 * len(self.models):
                        log.warning("AI: every configured model is busy")
                        return None
                    if busy % len(self._usable) == 0:
                        time.sleep(20)
                continue
            except Exception as e:  # noqa: BLE001
                log.warning("LLM call failed (%s): %s", "json mode" if json_mode else "plain", (str(e).replace(self._secret, "***") if self._secret else str(e))[:300])
            if not json_mode:
                return None
            json_mode = False


_DAILY_LIMIT = re.compile(r"per ?day|insufficient_quota", re.I)


def _parse_json(text: str) -> dict | None:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    for candidate in (text, text[text.find("{"): text.rfind("}") + 1]):
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except (json.JSONDecodeError, ValueError):
            continue
    return None


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9%]+", " ", s.lower()).strip()


def _system(taste: dict) -> str:
    topics = ", ".join(f"{k} ({t['label']})" for k, t in taste["topics"].items())
    return (
        "You are an equity research assistant writing for one investor. Their profile:\n"
        f"{taste['profile']}\n\n"
        f"Topic keys you may use: {topics}.\n"
        "Rules: use ONLY the material provided; never add outside facts, prices or estimates. "
        "Quotes must be copied verbatim from the provided snippets (or omitted). "
        "Prefer specific numbers and management statements over generic commentary. Respond with JSON only."
    )


def company_insight(llm: LLM, taste: dict, company: dict, docs: list[dict], filings: list[dict], news: list[dict]) -> dict:
    if llm.enabled:
        ai = _llm_company(llm, taste, company, docs, filings, news)
        if ai:
            return ai
    return _fallback_company(taste, docs, filings, news, company)


def _public(context: dict) -> dict:
    """Market figures only: what you hold, paid or gained is never sent to an AI service."""
    return {k: v for k, v in context.items() if k in ("price", "day_change_pct", "high_52w", "low_52w", "change_1m_pct", "change_ytd_pct")}


def _reports(docs: list[dict]) -> list[dict]:
    return [d for d in docs if d.get("kind") != "annual"]


def ai_priority(asset_type: str, prev: dict | None, docs: list[dict], models: list[str]) -> int | None:
    """Whether a stock's AI insight should be written now: 0 new results since the last one, 1 none yet, 2 written by
    a model no longer in use, None not needed. Funds, gold and companies without readable documents are never sent."""
    if asset_type != "equity" or not any(d.get("snippets") for d in docs):
        return None
    if not prev or prev.get("mode") != "ai":
        return 1
    covered = prev.get("covered")
    if any(d["url"] not in covered if covered is not None else (d.get("date") or "") > prev.get("as_of", "") for d in _reports(docs)):
        return 0
    return 2 if prev.get("model") not in models else None


def write_insights(llm: LLM, taste: dict, waiting: list[tuple[dict, dict]], limit: int, today: str, workers: int = 3) -> dict[str, dict]:
    """New insights by company id for up to `limit` of `waiting`, a list of (company, its documents/filings/news).

    Stops after two failures in a row (usually a free plan's limit); the rest wait for the next run. Answers are cached
    as they arrive, so an interrupted run continues where it left off."""
    out: dict[str, dict] = {}
    failures, lock = 0, threading.Lock()

    def one(item: tuple[dict, dict]) -> None:
        nonlocal failures
        company, r = item
        if failures >= 2:
            return
        found = _llm_company(llm, taste, company, r["docs"], r["filings"], r["news"])
        with lock:
            failures = 0 if found else failures + 1
            if found:
                out[company["id"]] = {**found, "as_of": today, "covered": [d["url"] for d in _reports(r["docs"])]}
                log.info("AI insight %d: %s", len(out), company.get("symbol", company["id"]))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(one, waiting[:limit]))
    if failures >= 2:
        log.warning("AI stopped after two failures; keeping earlier insights")
    log.info("AI insights written: %d of %d waiting", len(out), len(waiting))
    return out


def _llm_company(llm: LLM, taste: dict, company: dict, docs: list[dict], filings: list[dict], news: list[dict]) -> dict | None:
    parts = [f"Company: {company['name']} ({company['symbol']}, {company['exchange']})", f"Market context: {json.dumps(_public(company['context']))}"]
    for d in docs:
        if d.get("snippets"):
            lines = "\n".join(f"- {s['text']}" for s in d["snippets"][:12])
            parts.append(f"\n[{d['kind']}] {d['title']} ({d['date']}):\n{lines}")
    if filings:
        parts.append("\n[filing] Recent exchange filings:\n" + "\n".join(f"- {f['date']} {f['subcategory']}: {f['title']}" for f in filings[:12]))
    if news:
        parts.append("\n[news] Recent headlines:\n" + "\n".join(f"- {n['published'][:10] if n.get('published') else ''} {n['title']} ({n.get('source', '')})" for n in news[:12]))
    parts.append(
        "\nReturn JSON: {\"headline\": str (<=20 words, the single most important takeaway), "
        "\"sentiment\": \"positive\"|\"neutral\"|\"negative\"|\"mixed\", "
        "\"thesis_change\": bool (true only if something materially changes the investment case), \"thesis_note\": str, "
        "\"key_points\": [{\"topic\": topic key, \"point\": str, \"source\": one of " + json.dumps(SOURCE_KINDS) + ", \"quote\": verbatim excerpt or \"\"}] (3-6 items), "
        "\"red_flags\": [str], \"watch\": [str] (what to monitor next quarter)}"
    )
    # Cache on everything except live price context, so unchanged filings/news reuse the previous insight.
    data = llm.json(_system(taste), "\n".join(parts), cache_on="\n".join(parts[:1] + parts[2:]))
    if not data:
        return None

    corpus = _norm(" ".join(s["text"] for d in docs for s in d.get("snippets", [])))
    points = []
    for p in data.get("key_points") or []:
        if not isinstance(p, dict) or not p.get("point"):
            continue
        quote = (p.get("quote") or "").strip()
        if quote and _norm(quote) not in corpus:
            quote = ""
        points.append({"topic": p.get("topic") if p.get("topic") in taste["topics"] else None, "point": p["point"], "source": p.get("source"), "quote": quote})
    return {
        "mode": "ai",
        "model": llm.label if getattr(llm, "provider", "") == "foundry" else data.get("_model") or llm.label,
        "headline": str(data.get("headline") or "").strip(),
        "sentiment": data.get("sentiment") if data.get("sentiment") in {"positive", "neutral", "negative", "mixed"} else "neutral",
        "thesis_change": bool(data.get("thesis_change")),
        "thesis_note": str(data.get("thesis_note") or "").strip(),
        "key_points": points[:6],
        "red_flags": [str(x) for x in data.get("red_flags") or []][:5],
        "watch": [str(x) for x in data.get("watch") or []][:5],
    }


def _fallback_company(taste: dict, docs: list[dict], filings: list[dict], news: list[dict], company: dict) -> dict:
    ranked = sorted(
        ((s, d) for d in docs for s in d.get("snippets", [])),
        key=lambda x: -x[0]["score"],
    )
    points, seen_topics = [], set()
    for s, d in ranked:
        lead = max(s["tags"], key=lambda k: taste["topics"][k]["weight"])
        if lead in seen_topics:
            continue
        seen_topics.add(lead)
        points.append({"topic": lead, "point": s["text"][:280], "source": d["kind"], "quote": ""})
        if len(points) == 5:
            break
    flags = [s["text"][:220] for s, _ in ranked if "red_flags" in s["tags"]][:3]
    insider = [f"{f['date']}: {_short_filing(f['title'])}" for f in filings if f["kind"] == "insider"][:3]
    ctx = company["context"]
    headline = ""
    if ctx.get("day_change_pct") is not None and abs(ctx["day_change_pct"]) >= 4:
        headline = f"Moved {ctx['day_change_pct']:+.1f}% today"
    elif news:
        headline = news[0]["title"]
    elif points:
        headline = points[0]["point"][:120]
    return {
        "mode": "keywords",
        "model": "keyword-fallback",
        "headline": headline,
        "sentiment": None,
        "thesis_change": False,
        "thesis_note": "",
        "key_points": points,
        "red_flags": flags,
        "watch": insider,
    }


def _short_filing(title: str) -> str:
    """Condense boilerplate SEBI disclosure titles into a readable label."""
    if re.search(r"Reg(?:ulation)?\.?\s*31", title, re.I):
        return "Promoter pledge / encumbrance (SAST 31)"
    if re.search(r"Regulation\s*29", title, re.I):
        return "Stake buy/sell disclosure (SAST 29)"
    if re.search(r"Reg(?:ulation)?\.?\s*7\(?2\)?|insider trading", title, re.I):
        return "Insider trade disclosure (PIT 7)"
    return title if len(title) <= 110 else title[:107].rsplit(" ", 1)[0] + "…"


def portfolio_digest(llm: LLM, taste: dict, rows: list[dict]) -> dict:
    transcripts, filings_new, insider = [], [], []
    for r in rows:
        for d in r.get("new_docs", []):
            (transcripts if d["kind"] == "transcript" else filings_new).append(
                {"symbol": r["symbol"], "kind": "thesis" if d["kind"] == "transcript" else "watch", "group": "filings", "date": d["date"], "label": d["title"], "text": f"New {d['title']} filed {d['date']}"}
            )
        for f in r.get("new_insider", [])[:1]:
            insider.append({"symbol": r["symbol"], "kind": "watch", "group": "insider", "date": f["date"], "label": _short_filing(f["title"]), "text": f"{f['date']}: {_short_filing(f['title'])}"})
    with_change = [r for r in rows if r.get("day_change_pct") is not None]
    gainers = sorted((r for r in with_change if r["day_change_pct"] > 0), key=lambda r: -r["day_change_pct"])[:3]
    losers = sorted((r for r in with_change if r["day_change_pct"] < 0), key=lambda r: r["day_change_pct"])[:3]
    moves = [{"symbol": r["symbol"], "kind": "up" if r["day_change_pct"] > 0 else "down", "group": "movers", "pct": round(r["day_change_pct"], 2), "text": f"{r['day_change_pct']:+.2f}% today"} for r in gainers + losers]
    insider.sort(key=lambda i: i["date"], reverse=True)
    filings_new.sort(key=lambda i: i["date"], reverse=True)
    facts = transcripts + moves + insider + filings_new

    if llm.enabled:
        # Small local models time out on all holdings at once, so send the ~20 most relevant as compact lines.
        def priority(r: dict) -> tuple:
            ins = r.get("insight") or {}
            return (not ins.get("thesis_change"), not ins.get("red_flags"), -abs(r.get("day_change_pct") or 0), -(r.get("weight_pct") or 0))

        lines = []
        for r in sorted(rows, key=priority)[:20]:
            ins = r.get("insight") or {}
            tags = (" [THESIS CHANGE]" if ins.get("thesis_change") else "") + (f" [flag: {ins['red_flags'][0][:100]}]" if ins.get("red_flags") else "")
            lines.append(f"- {r['symbol']} (weight {r.get('weight_pct') or 0:.1f}%, today {r.get('day_change_pct') or 0:+.1f}%, total {r.get('gain_pct') or 0:+.0f}%): {(ins.get('headline') or '')[:140]}{tags}")
        user = (
            "Most relevant holdings right now:\n" + "\n".join(lines) +
            "\n\nReturn JSON: {\"summary\": str (3 sentences on what matters across the portfolio right now), "
            "\"items\": [{\"symbol\": str, \"kind\": \"red_flag\"|\"thesis\"|\"opportunity\"|\"watch\", \"text\": str (one short sentence)}] (5-8 items, most important first)}"
        )
        data = llm.json(_system(taste), user, max_tokens=700)
        if data and data.get("summary"):
            symbols = {r["symbol"] for r in rows}
            items = [i for i in data.get("items") or [] if isinstance(i, dict) and i.get("symbol") in symbols and i.get("text")][:8]
            return {"mode": "ai", "model": llm.label, "summary": data["summary"], "items": [{**i, "group": "ai"} for i in items] + moves + transcripts + insider + filings_new}
        summary = "AI briefing didn't complete this run; showing facts only."
    elif llm.alias:
        summary = "Today's facts. AI insights are on each company's page."
    else:
        summary = "Facts-only briefing. Set LLM_PROVIDER/LLM_MODEL in .env (see .env.example) for AI summaries."
    return {
        "mode": "keywords",
        "model": "keyword-fallback",
        "summary": summary,
        "items": facts[:30],
    }
