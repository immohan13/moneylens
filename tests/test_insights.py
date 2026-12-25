from pipeline.insights import LLM, portfolio_digest

TASTE = {"profile": "", "topics": {}}
ROWS = [{"symbol": "AAA", "day_change_pct": -3.0, "weight_pct": 10.0, "gain_pct": 5.0, "insight": {"headline": "h"}, "new_docs": [], "new_insider": []}]


class FailingLLM:
    enabled = True
    label = "stub"

    def json(self, *args, **kwargs):
        return None


def test_digest_fallback_explains_why_ai_is_missing(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "")
    monkeypatch.setenv("LLM_MODEL", "")
    not_configured = portfolio_digest(LLM(disabled=True), TASTE, ROWS)
    monkeypatch.setenv("LLM_MODEL", "phi-4-mini")
    skipped = portfolio_digest(LLM(disabled=True), TASTE, ROWS)
    failed = portfolio_digest(FailingLLM(), TASTE, ROWS)
    assert not_configured["summary"].startswith("Facts-only briefing. Set LLM_PROVIDER")
    assert skipped["summary"] == "Today's facts. AI insights are on each company's page."
    assert failed["summary"].startswith("AI briefing didn't complete")
    assert failed["items"] == [{"symbol": "AAA", "kind": "down", "group": "movers", "pct": -3.0, "text": "-3.00% today"}]


def test_movers_are_top_three_gainers_and_losers():
    rows = [{**ROWS[0], "symbol": f"S{i}", "day_change_pct": p} for i, p in enumerate([5, 4, 3, 2, -1, -2, -6, -7, 0])]
    movers = [i for i in portfolio_digest(LLM(disabled=True), TASTE, rows)["items"] if i["group"] == "movers"]
    assert [m["symbol"] for m in movers] == ["S0", "S1", "S2", "S7", "S6", "S5"]


def test_ai_service_only_gets_public_information():
    from types import SimpleNamespace

    from pipeline.insights import _llm_company

    sent = []
    llm = SimpleNamespace(label="m", json=lambda system, user, cache_on: sent.append(system + user) or {"headline": "h"})
    context = {"price": 12.5, "day_change_pct": 1.0, "gain_pct": 61.61, "weight_pct": 7.07, "quantity": 333.3, "value_usd": 4166.25, "cost_usd": 2578.5, "avg_cost_local": 7.74}
    _llm_company(llm, TASTE, {"name": "Acme", "symbol": "ACME", "exchange": "US", "context": context}, [], [], [])
    assert "12.5" in sent[0]
    for private in ("61.61", "7.07", "333.3", "4166", "2578", "7.74", "gain", "weight", "quantity", "cost"):
        assert private not in sent[0], private


def test_which_stocks_need_ai():
    from pipeline.insights import ai_priority

    def doc(date, kind="results", text=True):
        return {"kind": kind, "url": f"u-{kind}-{date}", "date": date, "snippets": [{"text": "x"}] if text else []}

    old = {"mode": "ai", "model": "m", "as_of": "2026-12-14"}
    assert ai_priority("equity", old, [doc("2026-12-17")], ["m"]) == 0  # results since
    assert ai_priority("equity", {"mode": "keywords"}, [doc("2026-10-01")], ["m"]) == 1  # none yet
    assert ai_priority("equity", old, [doc("2026-10-01")], ["other"]) == 2  # by another model
    assert ai_priority("equity", old, [doc("2026-10-01"), doc("2026-12-20", "annual")], ["m"]) is None  # up to date
    same_day = {**old, "covered": ["u-results-2026-12-14"]}
    assert ai_priority("equity", same_day, [doc("2026-12-14")], ["m"]) is None
    assert ai_priority("equity", same_day, [doc("2026-12-14"), doc("2026-12-14", "transcript")], ["m"]) == 0  # filed later the same day
    for kind, docs in (("fund", [doc("2026-12-17")]), ("commodity", [doc("2026-12-17")]), ("equity", []), ("equity", [doc("2026-12-17", text=False)])):
        assert ai_priority(kind, None, docs, ["m"]) is None


def test_ai_run_is_capped_and_stops_when_the_service_does(monkeypatch):
    from pipeline import insights

    asked = []

    def answer(llm, taste, company, docs, filings, news):
        asked.append(company["id"])
        return None if company["id"] in broken else {"mode": "ai", "headline": "h"}

    monkeypatch.setattr(insights, "_llm_company", answer)
    waiting = [({"id": str(i)}, {"docs": [{"kind": "results", "url": f"u{i}"}, {"kind": "annual", "url": "a"}], "filings": [], "news": []}) for i in range(8)]
    broken = {"1"}
    out = insights.write_insights(None, TASTE, waiting, 3, "2026-12-24", workers=1)
    assert asked == ["0", "1", "2"] and list(out) == ["0", "2"]
    assert (out["0"]["as_of"], out["0"]["covered"]) == ("2026-12-24", ["u0"])
    asked.clear()
    broken = {"1", "2"}
    assert list(insights.write_insights(None, TASTE, waiting, 8, "2026-12-24", workers=1)) == ["0"] and asked == ["0", "1", "2"]
    asked.clear()
    broken = set()
    assert sorted(insights.write_insights(None, TASTE, waiting, 8, "2026-12-24")) == [str(i) for i in range(8)]


def test_next_model_takes_over_when_a_free_limit_is_used_up(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from openai import RateLimitError

    from pipeline import config

    class Full(RateLimitError):
        def __init__(self):
            Exception.__init__(self, "limit")

    monkeypatch.setattr(config, "CACHE", tmp_path)
    for name, value in {"LLM_PROVIDER": "", "LLM_MODEL": "best, second", "LLM_API_KEY": "test", "LLM_BASE_URL": "https://example.com/v1", "LLM_MIN_INTERVAL": "0"}.items():
        monkeypatch.setenv(name, value)
    llm = LLM()
    asked, full = [], {"best"}

    def create(model, **_):
        asked.append(model)
        if model in full:
            raise Full
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"headline": "h"}'))])

    llm.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    assert llm.json("s", "one")["_model"] == "second" and asked == ["best", "second"]
    assert llm.json("s", "two")["_model"] == "second" and asked[-1:] == ["second"] and len(asked) == 3  # doesn't try the full one again
    assert llm.json("s", "one")["_model"] == "second" and len(asked) == 3  # remembered
    full.add("second")
    assert llm.json("s", "three") is None
    assert llm.labels == ["best", "second"]
