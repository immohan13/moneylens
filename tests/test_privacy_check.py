from pipeline import privacy_check


def test_terms_come_from_private_files_and_skip_samples(tmp_path):
    (tmp_path / "holdings.csv").write_text(
        "portfolio,symbol,exchange,name,quantity,avg_cost,yf_symbol\n"
        "Family Fund,ZZQX,US,Zebra Quartz Inc,5,10,\n"
        "Family Fund,AAPL,US,Apple Inc,1,1,\n",
        encoding="utf-8",
    )
    (tmp_path / "personal.yaml").write_text("home:\n  address: 12 Elm Street\n  value: 500000\n", encoding="utf-8")
    (tmp_path / "holdings.example.csv").write_text("Brokerage,AAPL,US,Apple Inc,10,180\n", encoding="utf-8")

    terms = privacy_check.private_terms(tmp_path)

    assert {"Family Fund", "ZZQX", "Zebra Quartz Inc", "12 Elm Street"} <= terms
    assert "AAPL" not in terms and "Apple Inc" not in terms  # already public in the samples


def test_find_leaks_matches_whole_words_case_insensitively():
    terms = {"ZZQX", "Family Fund"}
    assert privacy_check.find_leaks("buy zzqx in family fund", terms) == ["family fund", "zzqx"]
    assert privacy_check.find_leaks("ZZQXY and Family Funds", terms) == []
