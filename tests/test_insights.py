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
    assert skipped["summary"].startswith("Facts-only briefing (AI skipped")
    assert failed["summary"].startswith("AI briefing didn't complete")
    assert failed["items"] == [{"symbol": "AAA", "kind": "down", "group": "movers", "pct": -3.0, "text": "-3.00% today"}]


def test_movers_are_top_three_gainers_and_losers():
    rows = [{**ROWS[0], "symbol": f"S{i}", "day_change_pct": p} for i, p in enumerate([5, 4, 3, 2, -1, -2, -6, -7, 0])]
    movers = [i for i in portfolio_digest(LLM(disabled=True), TASTE, rows)["items"] if i["group"] == "movers"]
    assert [m["symbol"] for m in movers] == ["S0", "S1", "S2", "S7", "S6", "S5"]
