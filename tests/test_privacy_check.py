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

    (tmp_path / "accounts.json").write_text('{"ZX9876": {"source": "zerodha"}, "Some Broker": {"source": "file"}}', encoding="utf-8")

    terms = privacy_check.private_terms(tmp_path)

    assert {"Family Fund", "ZZQX", "Zebra Quartz Inc", "12 Elm Street", "ZX9876"} <= terms
    assert "Some Broker" not in terms
    assert "AAPL" not in terms and "Apple Inc" not in terms  # already public in the samples


def test_find_leaks_matches_whole_words_case_insensitively():
    terms = {"ZZQX", "Family Fund"}
    assert privacy_check.find_leaks("buy zzqx in family fund", terms) == ["family fund", "zzqx"]
    assert privacy_check.find_leaks("ZZQXY and Family Funds", terms) == []


def test_amounts_from_private_files_are_blocked_however_they_are_written(tmp_path):
    (tmp_path / "holdings.csv").write_text("portfolio,symbol,quantity,cost_basis_usd,price\nP,ZZQX,123.4567,98765.40,55.4321\n", encoding="utf-8")
    (tmp_path / "personal.yaml").write_text("loans:\n  - balance: 412345.67\n    since: 2025-01-31\n    term: 180\n", encoding="utf-8")
    private = privacy_check.private_amounts(tmp_path)
    assert private == {"123.4567", "98765.4", "412345.67"}  # not the public price, dates or short numbers
    assert privacy_check._amounts("owed $412,345.67 on 98,765.40") & private == {"412345.67", "98765.4"}


def test_personal_files_are_blocked_but_samples_and_demo_images_are_not():
    blocked = ["holdings.csv", "docs/Accounts_History (3).csv", "tradebook-AB1234.xlsx", "statement.PDF", "my-dashboard.png", "server.pem", ".env", "web/public/data/portfolio.json"]
    allowed = ["holdings.example.csv", "docs/demo-overview.png", "web/app/icon.svg", "pipeline/build.py", ".env.example"]
    assert [p for p in blocked if not privacy_check.PRIVATE_PATHS.search(p)] == []
    assert [p for p in allowed if privacy_check.PRIVATE_PATHS.search(p)] == []


def test_personal_details_are_flagged_without_any_private_files():
    # Built from parts so this file doesn't trip the check itself.
    for text, kind in {
        "jane.doe@" + "mailbox.net": "email address",
        "call 425-" + "555-0188": "US phone number",
        "123-" + "45-6789": "US tax id (SSN)",
        "ABCP" + "K1234F": "Indian tax id (PAN)",
        "Z" + "98765432": "brokerage account number",
        "C:\\Us" + "ers\\jdoe\\file": "Windows user folder",
    }.items():
        assert privacy_check.find_secrets(text) == [kind], text
    assert privacy_check.find_secrets("you@example.com 1+bot@users.noreply.github.com 2026-12-24 @pytest.fixture") == []


def test_find_secrets_flags_credentials_but_not_code():
    # Built from parts so this file doesn't trip the check itself.
    jwt = ".".join(["ey" + "JhbGciOiJIUzI1", "a" * 12, "b" * 12])
    assert privacy_check.find_secrets(f"Authorization: Bearer {jwt}") == ["login token (JWT)"]
    assert privacy_check.find_secrets("KITE_API_" + "SECRET=" + "abc123def456ghi789") == ["credential value"]
    assert privacy_check.find_secrets("gh" + "p_" + "A1" * 18) == ["GitHub token"]
    assert privacy_check.find_secrets('token = r.json()["access_token"]\nLLM_API_KEY: ${{ secrets.LLM_API_KEY }}\npassword=""') == []


def test_the_exact_values_in_env_are_blocked_whatever_they_look_like(tmp_path):
    odd = "zz9." + "plainlooking_value"
    (tmp_path / ".env").write_text(f"# LLM_API_KEY=commented-out\nLLM_MODEL=some-model-name\nLLM_API_KEY={odd}\nGOOGLE_CLIENT_SECRET=\n", encoding="utf-8")
    assert privacy_check.env_secrets(tmp_path) == {"LLM_API_KEY": odd}
    assert privacy_check.find_secrets("AQ" + "." + "Ab1_" * 10) == ["API key"]


def test_short_tickers_are_not_confused_with_code():
    terms = {"MAP", "WXYZ"}
    assert privacy_check.find_leaks("x = map(f, y); holds MAP", terms) == ["MAP"]
    assert privacy_check.find_leaks("x = map(f, y)", terms) == []
    assert privacy_check.find_leaks("a wxyz b", terms) == ["wxyz"]  # longer ones still count either way
