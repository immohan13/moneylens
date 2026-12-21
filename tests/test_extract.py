import re

from pipeline.extract import snippets
from pipeline.insights import _short_filing

TASTE = {
    "topics": {
        "guidance": {"label": "Guidance", "weight": 3, "pattern": re.compile(r"\b(guidance|outlook)\b", re.I)},
        "debt": {"label": "Debt", "weight": 2, "pattern": re.compile(r"\b(net debt|borrowings)\b", re.I)},
    }
}


def test_ranks_taste_matches_and_strips_pdf_glyphs():
    text = (
        "The weather was pleasant during the annual general meeting held in the city this year. "
        "\uf0b7 We are raising our full year revenue guidance to 18% growth on strong demand from customers. "
        "\ufffd Net debt fell to INR 400 crores as borrowings were repaid from internal accruals this quarter. "
        "This presentation contains forward-looking statements and guidance that involve risks and uncertainty."
    )
    out = snippets(text, TASTE, limit=5)
    assert sorted(s["tags"][0] for s in out) == ["debt", "guidance"]
    assert all("\uf0b7" not in s["text"] and "\ufffd" not in s["text"] for s in out)
    assert all("forward-looking" not in s["text"] for s in out)


def test_short_filing_condenses_sebi_boilerplate():
    assert _short_filing("The Exchange has received the Disclosures of reasons for encumbrance by promoter of listed companies under Reg. 31(1) read with Regulation 2") == "Promoter pledge / encumbrance (SAST 31)"
    assert _short_filing("The Exchange has received the disclosure under Regulation 29(2) of SEBI (Substantial Acquisition of Shares & Takeovers) Regulations, 2011 fo") == "Stake buy/sell disclosure (SAST 29)"
    assert _short_filing("Board approves dividend") == "Board approves dividend"


def test_hedged_risk_factor_language_is_demoted():
    text = (
        "Changes in our guidance could adversely affect the trading price of our shares over the long term. "
        "The weather was quite nice for everyone attending the meeting in the city this year. "
        "Management reiterated full year guidance of 12% revenue growth for the current year."
    )
    out = snippets(text, TASTE, limit=5)
    assert out[0]["text"].startswith("Management reiterated")
    assert not any(s["text"].startswith("Changes in our guidance") for s in out)
