"""The real pages in a real browser. Each test guards something that was once broken or asked for."""

import json
import re

import pytest

from offline import TABS

PERIODS = ("1D", "5D", "1M", "6M", "YTD", "1Y", "5Y", "MAX")
ALL_TABS = ["Markets", "Watchlist", "Feed", "All", *TABS, "CDs", "Home", "Net worth"]


def dollars(text: str) -> float:
    m = re.search(r"([+-]?)\$([\d,]+(?:\.\d+)?)", text)
    return float(m[2].replace(",", "")) * (-1 if m[1] == "-" else 1)


def card(page, label: str):
    """The value under a small caption, e.g. "Total gain/loss"."""
    return page.locator(f"xpath=//main//div[translate(normalize-space(text()), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz') = '{label.lower()}']/following-sibling::div[1]").first


def invested(data, tab=None):
    return sum(h["value_usd"] for h in data["holdings"] if tab in (None, h["portfolio"]))


def test_header(app):
    page = app.open()
    header = page.locator("header")
    assert page.title() == "Money Lens"
    assert "insights:" not in header.inner_text().lower()
    rate = header.get_by_text("USD/INR 90.00")
    assert int(rate.evaluate("e => getComputedStyle(e).fontWeight")) >= 700
    assert "+0.50% 1D" in header.inner_text().replace("\n", " ") and "+12.50% 1Y" in header.inner_text().replace("\n", " ")
    manage = header.get_by_role("link", name="Manage").bounding_box()
    assert rate.bounding_box()["y"] > manage["y"] + manage["height"]  # below the buttons, on the right
    assert rate.bounding_box()["x"] > 640
    name, logo = header.get_by_text("Money Lens", exact=True), header.locator("svg").first
    assert float(name.evaluate("e => parseFloat(getComputedStyle(e).fontSize)")) >= 0.7 * logo.bounding_box()["height"]


def test_totals_agree_everywhere_and_include_cds(app):
    page = app.open()
    cd = app.data["networth"]["deposits"][0]
    total = invested(app.data) + cd["value"]
    assert dollars(page.locator("header .text-4xl").inner_text()) == round(total)
    assert dollars(card(page, "Value").inner_text()) == round(total)
    gain = sum(h["gain_usd"] for h in app.data["holdings"]) + cd["interest_earned"]
    assert dollars(card(page, "Total gain/loss").inner_text()) == pytest.approx(gain, abs=0.02)
    assert card(page, "Holdings").inner_text() == "7"  # 6 different holdings (one is on two tabs) and a CD
    assert page.locator("main").inner_text().count(f"${round(total):,}") >= 4  # banner, card, chart and allocation


def test_chart_ends_at_the_total_when_cd_interest_came_after_the_last_session(app):
    data = json.loads(json.dumps(app.data))
    data["value_history"]["All"] = data["value_history"]["All"][:-6] + [{**data["value_history"]["All"][-1], "date": data["value_history"]["All"][-6]["date"]}]
    (app.web / "data" / "portfolio.json").write_text(json.dumps(data), encoding="utf-8")
    total = f"${round(invested(data) + data['networth']['deposits'][0]['value']):,}"
    chart = app.open().locator(".card", has=app.page.locator(".chart-panel"))
    assert total in chart.inner_text()


def test_portfolio_chart_for_every_period(app):
    page = app.open()
    chart = page.locator(".card", has=page.locator(".chart-panel"))
    total = f"${round(invested(app.data) + app.data['networth']['deposits'][0]['value']):,}"
    assert [b.inner_text() for b in chart.get_by_role("button").all()] == list(PERIODS)
    assert chart.get_by_role("button", name="1D", exact=True).get_attribute("aria-pressed") == "true"  # the default
    assert dollars(chart.locator(".text-sm.num").inner_text()) == pytest.approx(dollars(card(page, "Day change").inner_text()), abs=0.01)
    for label in PERIODS:
        chart.get_by_role("button", name=label, exact=True).click()
        assert total in chart.inner_text() and not re.search("NaN|undefined|Infinity|Invalid", chart.inner_text())
        axis = chart.locator(".recharts-yAxis-tick-labels text").all_text_contents()
        # Not every purchase has a date, so the past is shown in percent: dollars would be money that was never there.
        assert all(("$" in t) == (label == "1D") and ("%" in t) == (label != "1D") for t in axis), (label, axis)
        assert ("how today's shares have performed" in chart.inner_text()) == (label != "1D")
        for side, least in (("x", 3 if label != "1D" else 1), ("y", 3)):
            labels = chart.locator(f".recharts-{side}Axis-tick-labels text").all_text_contents()
            assert len(labels) >= least and len(labels) == len(set(labels)), (label, labels)
    page.get_by_role("tab", name="India", exact=True).click()
    page.get_by_text("no prices that far back").wait_for()  # one of its stocks has no past prices; the period stays chosen
    page.get_by_role("tab", name="Retirement", exact=True).click()
    page.get_by_role("heading", name="Retirement balance").wait_for()
    assert page.get_by_role("button", name="1D", exact=True).count() == 0  # one price a day


@pytest.mark.parametrize("tab", TABS)
def test_portfolio_tab_matches_its_holdings(app, tab):
    page = app.open(tab=tab)
    mine = [h for h in app.data["holdings"] if h["portfolio"] == tab]
    assert dollars(card(page, "Value").inner_text()) == round(invested(app.data, tab))
    assert dollars(card(page, "Day change").inner_text()) == pytest.approx(sum(h["day_change_usd"] for h in mine), abs=0.01)
    assert dollars(card(page, "Total gain/loss").inner_text()) == pytest.approx(sum(h["gain_usd"] for h in mine), abs=0.01)
    assert page.locator("tbody tr").count() == len(mine)
    for h in mine:
        assert page.locator("tbody tr", has_text=h["symbol"]).count() == 1


def test_no_broken_values_or_repeated_axis_labels_on_any_tab(app):
    page = app.open()
    assert page.get_by_role("tab").all_inner_texts() == ALL_TABS
    assert page.get_by_role("tab", name="All", exact=True).get_attribute("aria-selected") == "true"  # opens on your totals
    for tab in ALL_TABS:
        page.get_by_role("tab", name=tab, exact=True).click()
        text = page.locator("main").inner_text()
        assert not re.search(r"\b(NaN|undefined|Infinity|null|Invalid Date)\b", text), tab
        for chart in page.locator(".recharts-wrapper").all():
            chart.locator(".recharts-yAxis-tick-labels text").first.wait_for()
            labels = chart.locator(".recharts-yAxis-tick-labels text").all_text_contents()
            assert len(labels) == len(set(labels)), (tab, labels)
            months = chart.locator(".recharts-xAxis-tick-labels text").all_text_contents()
            assert len(months) >= 3 and len(months) == len(set(months)), (tab, months)  # weekly points used to give "Jan Jan Feb Mar Mar"


def test_digits_in_amounts_do_not_touch(app):
    # Tight letter spacing used to push "7,1" together in the big numbers.
    page = app.open()
    for tab in ALL_TABS:
        page.get_by_role("tab", name=tab, exact=True).click()
        tight = page.evaluate("""() => [...document.querySelectorAll('main *')].filter(e => {
            const own = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('');
            const s = getComputedStyle(e);
            return /[$₹][\\d,]*\\d,\\d/.test(own) && !e.closest('.recharts-wrapper, .muted') && parseFloat(s.fontSize) >= 16
                && (parseFloat(s.letterSpacing) < 0 || !s.fontVariantNumeric.includes('tabular-nums'));
        }).map(e => e.textContent)""")
        assert tight == [], tab


def _height(locator) -> float:
    locator.wait_for(state="attached")
    return locator.evaluate("e => e.getBBox().height")


def test_retirement_chart_shows_growth_and_money_paid_in(app):
    page = app.open(tab="Retirement")
    text = page.locator("main").inner_text()
    assert page.get_by_text("since ").last.bounding_box()["x"] > 640  # the total stays on the right
    assert "Retirement balance" in text and "Paid in $4,450" in text and "estimated from SPY" in text
    assert _height(page.locator(".recharts-area-curve")) > 40  # used to be a flat line
    assert _height(page.locator(".recharts-line-curve")) > 10
    page.get_by_role("button", name="5D", exact=True).click()
    assert page.locator(".recharts-line-curve").count() == 0 and "Paid in $4,450" in page.locator("main").inner_text()  # it would flatten the balance


def test_balance_with_sold_stocks_does_not_call_reinvested_money_added(app):
    data = json.loads(json.dumps(app.data))
    data["chart_ranges"]["sold"] = ["Retirement"]
    (app.web / "data" / "portfolio.json").write_text(json.dumps(data), encoding="utf-8")
    page = app.open(tab="Retirement")
    page.get_by_text("including everything you've sold since").wait_for()
    text = page.locator("main .card", has=page.locator(".chart-panel")).inner_text()
    gain = invested(data, "Retirement") - 4450
    assert "Cost $4,450" in text and f"+${round(gain):,} on what you hold now" in text and "added" not in text


def test_home_tab_has_value_equity_and_interest_lines(app):
    page = app.open(tab="Home")
    page.locator(".recharts-wrapper path.recharts-curve").first.wait_for()
    assert page.locator(".recharts-wrapper path.recharts-line-curve").count() == 3
    text = page.locator("main").inner_text()
    assert all(label in text for label in ("House value", "Equity you've paid in", "Interest paid"))
    assert "$475,000" in text


def test_cd_tab(app):
    text = app.open(tab="CDs").locator("main").inner_text()
    cd = app.data["networth"]["deposits"][0]
    for v in (cd["value"], cd["interest_earned"], cd["maturity_value"]):
        assert f"{v:,.2f}" in text


def test_market_strip_opens_the_markets_tab(app):
    page = app.open()
    strip = page.get_by_label("Market prices")
    assert [b.split("\n")[0] for b in strip.get_by_role("button").all_inner_texts()] == ["S&P 500", "Nasdaq", "Nifty 50", "Sensex", "Gold", "Brent oil", "WTI oil"]
    sensex = strip.get_by_role("button", name="Sensex").inner_text()
    assert "1,20,000.00" in sensex and "-0.99%" in sensex and "(-1,200.00)" in sensex  # Indian digit grouping
    assert strip.locator("polyline").count() == 7
    assert strip.get_by_role("button", name="Sensex").locator("polyline").get_attribute("stroke") == "var(--down)"
    strip.get_by_role("button", name="Brent oil").click()
    assert page.get_by_role("tab", name="Markets", exact=True).get_attribute("aria-selected") == "true"
    brent = page.get_by_role("region", name="Brent oil", exact=True)
    assert "$87.00" in brent.inner_text() and "-$1.00 (-1.14%)" in brent.inner_text()
    page.wait_for_function("(e => e.top >= 0 && e.top < innerHeight)(document.getElementById('market-brent').getBoundingClientRect())")
    assert "₹86,807 per 10 grams" in page.get_by_role("region", name="Gold", exact=True).inner_text()


def test_exchange_rate_chart_is_last_and_agrees_with_the_header(app):
    page = app.open(tab="Markets")
    assert page.locator("main section[id^=market-]").last.get_attribute("aria-label") == "USD/INR"
    card_text = page.get_by_role("region", name="USD/INR", exact=True).inner_text()
    assert "₹90.00 per US dollar" in card_text and "(+0.50%)" in card_text and "London time" in card_text
    page.get_by_label("Period for all charts").get_by_role("button", name="1Y", exact=True).click()
    page.get_by_role("region", name="USD/INR", exact=True).get_by_text("+12.5%").wait_for()
    assert "+12.50% 1Y" in page.locator("header").inner_text().replace("\n", " ")
    assert "USD/INR" not in page.get_by_label("Market prices").inner_text()


def test_market_charts_for_every_range(app):
    page = app.open(tab="Markets")
    sp = page.get_by_role("region", name="S&P 500", exact=True)
    m = next(m for m in app.data["markets"] if m["id"] == "sp500")
    assert page.get_by_label("Period for all charts").get_by_role("button", name="1D", exact=True).get_attribute("aria-pressed") == "true"  # the default
    for label in PERIODS:
        page.get_by_label("Period for all charts").get_by_role("button", name=label, exact=True).click()
        assert page.locator(".recharts-reference-line-line").count() == (8 if label == "1D" else 0)
        assert page.locator(".recharts-area-curve").count() == 8
        change = float(re.search({"MAX": r"Since \d{4}"}.get(label, label) + r"\s+([+-][\d.,]+)%", sp.inner_text())[1].replace(",", ""))
        if label == "1D":
            text = sp.inner_text()
            assert change == 1.01 and "Prev. close 5,940.00" in text and "New York time (ET)" in text and "10 AM" in text
            assert "India time (IST)" in page.get_by_role("region", name="Sensex", exact=True).inner_text()
        if label == "MAX":
            assert change == pytest.approx((m["values"][-1] / m["values"][0] - 1) * 100, abs=0.06)
        for chart in page.locator(".recharts-wrapper").all():
            for side in ("x", "y"):
                labels = chart.locator(f".recharts-{side}Axis-tick-labels text").all_text_contents()
                assert len(labels) >= (1 if side == "x" else 3) and len(labels) == len(set(labels)), (label, labels)


def test_market_without_prices_within_the_day_says_so(app):
    data = json.loads(json.dumps(app.data))
    for m in data["markets"][:2]:
        m["intraday"] = None
    del data["markets"][1]["intraday"]  # saved before 1D charts existed
    (app.web / "data" / "portfolio.json").write_text(json.dumps(data), encoding="utf-8")
    page = app.open(tab="Markets")
    assert page.get_by_text("No prices within this day").count() == 2
    page.get_by_role("region", name="Gold", exact=True).get_by_role("button", name="1Y", exact=True).click()  # just this one
    assert page.locator("main section button[aria-pressed=true]", has_text="1D").count() == 5
    page.get_by_label("Period for all charts").get_by_role("button", name="1M", exact=True).click()
    assert page.locator(".recharts-area-curve").count() == 8


def test_net_worth_lists_every_tab_and_adds_up(app):
    page = app.open(tab="Net worth")
    nw, assets = app.data["networth"], page.locator(".card", has=page.get_by_role("heading", name="Assets"))
    for tab in TABS:
        assert dollars(assets.locator("tr", has_text=re.compile(rf"^{tab}\d")).locator("td").last.inner_text()) == round(invested(app.data, tab))
    total = invested(app.data) + nw["assets"]
    assert dollars(card(page, "Total assets").inner_text()) == round(total)
    assert dollars(card(page, "Net worth").inner_text()) == round(total - nw["liabilities"])
    assert "₹" in card(page, "Net worth (INR)").inner_text() and "crore" in page.locator("main").inner_text()


def test_net_worth_text_is_not_cut_off(app):
    page = app.open(tab="Net worth")
    page.locator("table").first.wait_for()
    cut = page.evaluate("""() => [...document.querySelectorAll('main table *')]
        .filter(e => getComputedStyle(e).overflow !== 'visible' && e.scrollWidth > e.clientWidth + 1).map(e => e.textContent)""")
    assert cut == []


def test_dividends_card_says_where_its_numbers_come_from(app):
    page = app.open(tab="US Stocks")
    box = page.get_by_label("Dividends")
    assert "$34" in box.inner_text() and "from statements" in box.inner_text() and "Not in value or gain" in box.inner_text()
    page.get_by_role("tab", name="India", exact=True).click()
    assert "$11" in box.inner_text() and "estimated, before tax" in box.inner_text()
    page.get_by_role("tab", name="Gold", exact=True).click()
    assert box.count() == 0


def test_day_change_says_when_a_fund_is_still_waiting_for_its_price(app):
    data = json.loads(json.dumps(app.data))
    page = app.open(tab="Retirement")
    assert "not out yet" not in page.locator("main").inner_text()
    for h in data["holdings"]:
        if h["portfolio"] == "Retirement":
            h.update(price_late=True, day_change_usd=0, day_change_pct=0)
    (app.web / "data" / "portfolio.json").write_text(json.dumps(data), encoding="utf-8")
    page.reload()
    page.get_by_role("tab", name="All", exact=True).click()
    page.get_by_text("Today's price not out yet: Retirement").wait_for()
    page.get_by_role("tab", name="Gold", exact=True).click()
    assert "not out yet" not in page.locator("main").inner_text()


def test_open_page_picks_up_new_data_and_keeps_the_tab(app):
    page = app.open(tab="Gold")
    data = json.loads(json.dumps(app.data))
    data["generated_at"] = "2099-01-01T00:00:00+00:00"
    for h in data["holdings"]:
        if h["symbol"] == "GOLD":
            h["value_usd"] = 7777.0
    (app.web / "data" / "portfolio.json").write_text(json.dumps(data), encoding="utf-8")
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_function("document.querySelector('main').innerText.includes('$7,777')")
    assert page.get_by_role("tab", name="Gold", exact=True).get_attribute("aria-selected") == "true"


def test_opening_a_page_brings_in_the_latest_prices(app, monkeypatch):
    from pipeline import serve

    path = app.web / "data" / "portfolio.json"
    data = json.loads(json.dumps(app.data))
    data["generated_at"] = "2026-01-02T03:04:05+00:00"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(serve, "_start_refresh", lambda site, symbols, prices=False: site.job.update(state="running") or True)
    page = app.open(tab="Gold")
    page.get_by_text("getting the latest").wait_for()
    assert "$6,000" in page.locator("main").inner_text()  # the saved prices show meanwhile
    for h in data["holdings"]:
        if h["symbol"] == "GOLD":
            h["value_usd"] = 7777.0
    path.write_text(json.dumps(data), encoding="utf-8")
    serve.MAIN.job["state"] = "done"
    page.wait_for_function("document.querySelector('main').innerText.includes('$7,777')")
    assert page.get_by_text("getting the latest").count() == 0
    assert page.get_by_role("tab", name="Gold", exact=True).get_attribute("aria-selected") == "true"

    serve.MAIN.job["state"] = "idle"
    page.reload()
    page.get_by_text("getting the latest").wait_for()
    serve.MAIN.job["state"] = "error"
    page.get_by_text("couldn't get newer ones").wait_for()
    assert page.get_by_role("tab").count() > 3  # the saved dashboard stays

    app.open("/company/?id=US-AAPL")
    serve.MAIN.job["state"] = "idle"
    page.reload()
    page.get_by_text("getting the latest").wait_for()
    company = app.web / "data" / "companies" / "US-AAPL.json"
    company.write_text(company.read_text(encoding="utf-8").replace('"price": 200.0', '"price": 222.0', 1), encoding="utf-8")
    serve.MAIN.job["state"] = "done"
    page.get_by_text("$222.00").first.wait_for()


def test_an_open_page_updates_itself_and_says_when(app, monkeypatch):
    from datetime import datetime

    from pipeline import serve

    asked = []
    monkeypatch.setattr(serve, "_start_refresh", lambda site, symbols, prices=False: asked.append(1) or site.job.update(state="done") or True)
    path = app.web / "data" / "portfolio.json"

    def save(generated_at, gold):
        data = json.loads(json.dumps(app.data))
        data["generated_at"] = generated_at
        next(h for h in data["holdings"] if h["symbol"] == "GOLD")["value_usd"] = gold
        path.write_text(json.dumps(data), encoding="utf-8")

    def shown(iso):
        zone = page.evaluate("new Intl.DateTimeFormat('en-US', {timeZoneName: 'shortGeneric'}).formatToParts().find(p => p.type === 'timeZoneName').value")
        return f"{datetime.fromisoformat(iso).astimezone().strftime('%I:%M %p').lstrip('0')} {zone}"

    def settle():
        """Let replies arrive (real time) and the page's own timers run (its clock) until it has stopped updating."""
        for _ in range(20):
            page.wait_for_timeout(100)
            page.clock.run_for(500)
        assert "getting the latest" not in status.inner_text()

    page = app.page
    status = page.get_by_role("status").first
    page.clock.install(time="2026-06-10T15:00:00Z")  # a Wednesday, 11 AM in New York
    save("2026-06-10T14:58:00+00:00", 7001.0)
    app.open(tab="Gold")
    settle()
    assert status.inner_text() == f"Prices updated {shown('2026-06-10T14:58:00+00:00')}" and len(asked) == 1
    page.clock.run_for(4 * 60_000)
    assert len(asked) == 1
    save("2026-06-10T15:05:00+00:00", 7002.0)
    page.clock.run_for(70_000)  # five minutes since the last time
    settle()
    page.wait_for_function("document.querySelector('main').innerText.includes('$7,002')")
    assert len(asked) == 2 and status.inner_text() == f"Prices updated {shown('2026-06-10T15:05:00+00:00')}"

    page.clock.set_system_time("2026-06-13T15:00:00Z")  # Saturday: only once an hour
    page.reload()
    page.wait_for_selector("[role=tab]")
    settle()
    assert len(asked) == 3 and "Jun 10, " in status.inner_text()
    page.clock.run_for(50 * 60_000)
    assert len(asked) == 3
    page.clock.run_for(11 * 60_000)
    settle()
    assert len(asked) == 4


def test_watchlist_add_open_and_remove(app, monkeypatch):
    from pipeline import serve

    hit = {"symbol": "PEP", "exchange": "US", "name": "PepsiCo, Inc.", "type": "EQUITY"}
    monkeypatch.setattr(serve.manage, "search", lambda q: [hit])
    monkeypatch.setattr(serve.watchlist, "quick_row", lambda row: {"price": 55.5, "prev_close": 50.0, "day_change_pct": 11.0, "spark": [1, 2], "since_added_pct": 0})
    monkeypatch.setattr(serve, "_start_refresh", lambda site, symbols, prices=False: site.job.update(state="running") or True)
    page = app.open(tab="Watchlist")
    rows = page.locator("tbody tr")
    assert rows.count() == 2 and "$121.00" in rows.first.inner_text() and "+10.00%" in rows.first.inner_text()
    assert "You own this" in rows.nth(1).inner_text() and "You own this" not in rows.first.inner_text()

    page.get_by_label("Add a stock to your watchlist").fill("pepsi")
    page.get_by_role("button", name="PepsiCo").click()
    row = page.locator("tbody tr", has_text="PEP")
    row.get_by_text("Getting its charts and news").wait_for()
    assert "$55.50" in row.inner_text() and "+11.00%" in row.inner_text()  # its numbers don't wait for the refresh
    row.click()
    assert "/company/" not in page.url  # its page isn't there yet
    data = json.loads(json.dumps(app.data))
    data["watchlist"].append({**data["watchlist"][0], "id": "US-PEP", "symbol": "PEP", "name": hit["name"], "price": 56.0, "prev_close": 50.0, "day_change_pct": 12.0})
    (app.web / "data" / "portfolio.json").write_text(json.dumps(data), encoding="utf-8")
    serve.MAIN.job["state"] = "done"
    row.get_by_text("+12.00%").wait_for()

    page.get_by_label("Add a stock to your watchlist").fill("pepsi")
    page.get_by_role("button", name="PepsiCo").click()
    page.get_by_role("alert").filter(has_text="already on your watchlist").wait_for()
    page.locator("th", has_text="Day change").click()
    assert "PEP" in rows.first.inner_text()
    page.get_by_label("Remove PEP from your watchlist").click()
    row.wait_for(state="detached")
    page.reload()
    page.locator("tbody tr").first.wait_for()
    page.wait_for_timeout(300)
    assert page.locator("tbody tr", has_text="PEP").count() == 0  # even though the data still has it
    app.problems[:] = [p for p in app.problems if "400" not in p]  # the browser logs the refused duplicate

    page.locator("tbody tr", has_text="AMZN").click()
    page.wait_for_url("**/company/**")
    page.get_by_role("heading", name="On your watchlist").wait_for()
    text = page.locator("main").inner_text()
    assert "You don't own this stock" in text and "Your position" not in text and page.locator(".chart-panel").count() == 1
    page.get_by_role("link", name="Portfolio").click()
    page.get_by_role("heading", name="Watchlist").wait_for()


def test_feed_filters(app):
    page = app.open(tab="Feed")
    titles = page.get_by_label("Headlines").locator("a[target=_blank]")
    titles.first.wait_for()

    def pick(name):
        page.get_by_role("group", name="Which companies").get_by_role("button", name=name, exact=True).click()
        return titles.all_inner_texts()

    everything = ["Apple opens a store", "Amazon and Apple agree", "PepsiCo raises prices", "Exxon Mobil filing: Results of Operations"]
    assert titles.all_inner_texts() == everything
    assert pick("My companies") == everything[:2] and pick("Watchlist") == everything[:2]  # Amazon is watched, Apple both
    assert pick("S&P 500") == [everything[0], everything[1], everything[3]] and pick("Nasdaq-100") == everything[:3]
    pick("My companies")
    page.get_by_label("Which portfolio").select_option("India")
    page.get_by_text("Nothing matches").wait_for()
    page.get_by_label("Which portfolio").select_option("US Stocks")
    assert titles.count() == 2
    pick("All")
    page.get_by_label("News or filings").select_option("filing")
    assert titles.all_inner_texts() == everything[3:]
    page.get_by_label("News or filings").select_option("")
    page.get_by_label("Search the feed").fill("pepsi")
    assert titles.all_inner_texts() == [everything[2]]
    page.get_by_label("Search the feed").fill("AAPL")
    assert titles.count() == 2 and page.get_by_text("You own this").count() == 2
    page.get_by_label("Headlines").get_by_role("link", name="Open Apple").first.click()
    page.wait_for_url("**/company/?id=US-AAPL")
    page.go_back()
    titles.first.wait_for()
    assert page.locator("[role=tab][aria-selected=true]").inner_text() == "Feed"


def test_someone_with_only_a_home_sees_their_net_worth(app):
    data = json.loads(json.dumps(app.data))
    data.update(holdings=[], portfolios=[], watchlist=[], value_history={}, balance_history={}, dividends={}, portfolio_returns={}, chart_ranges={"value": {}, "balance": {}, "coverage": {}})
    data["digest"]["items"] = []
    (app.web / "data" / "portfolio.json").write_text(json.dumps(data), encoding="utf-8")
    page = app.open()
    nw = data["networth"]
    assert dollars(page.locator("header .text-4xl").inner_text()) == round(nw["assets"] - nw["liabilities"]) and "Net worth" in page.locator("header").inner_text()
    page.get_by_role("heading", name="No investments yet").wait_for()
    assert page.get_by_role("tab").all_inner_texts() == ["Markets", "Watchlist", "Feed", "All", "CDs", "Home", "Net worth"]
    for tab in page.get_by_role("tab").all():
        tab.click()
        assert not re.search(r"\b(NaN|undefined|Infinity|null)\b", page.locator("main").inner_text()), tab.inner_text()


def test_a_new_persons_first_dashboard_replaces_the_welcome_page(app, monkeypatch):
    from pipeline import serve

    path = app.web / "data" / "portfolio.json"
    saved = path.read_text(encoding="utf-8")
    path.unlink()
    monkeypatch.setattr(serve, "_start_refresh", lambda site, symbols, prices=False: site.job.update(state="running") or True)
    page = app.page
    page.goto(app.url)
    page.get_by_role("heading", name="Welcome").wait_for()
    page.get_by_text("Getting the latest markets and news ready").wait_for()
    path.write_text(saved, encoding="utf-8")
    serve.MAIN.job["state"] = "done"
    page.wait_for_selector("[role=tab]")
    app.problems[:] = [p for p in app.problems if "404" not in p]


def test_reloading_stays_on_the_same_tab(app):
    def selected():
        page.wait_for_selector("[role=tab]")
        return page.locator("[role=tab][aria-selected=true]").inner_text()

    page = app.open()
    assert selected() == "All"
    for tab in ("Net worth", "Markets", "US Stocks"):
        page.get_by_role("tab", name=tab, exact=True).click()
        page.reload()
        assert selected() == tab
    page.locator("tbody tr", has_text="AAPL").click()
    page.wait_for_url("**/company/**")
    page.get_by_role("link", name="Portfolio").click()
    assert selected() == "US Stocks"
    path = app.web / "data" / "portfolio.json"  # the tab is gone: back to All rather than an empty page
    data = json.loads(json.dumps(app.data))
    data["portfolios"].remove("US Stocks")
    path.write_text(json.dumps(data), encoding="utf-8")
    page.reload()
    assert selected() == "All"


def test_filter_and_sort(app):
    page = app.open()
    page.get_by_placeholder("Filter symbol or name").fill("reliance")
    assert page.locator("tbody tr").count() == 1
    assert dollars(card(page, "Value").inner_text()) == round(150 * 2500 / 90)  # both tabs' shares together
    page.get_by_placeholder("Filter symbol or name").fill("")
    page.locator("th", has_text="Value").click()
    first = page.locator("tbody tr").first.inner_text()
    page.locator("th", has_text="Value").click()
    assert "GOLD" in first and "INFY" in page.locator("tbody tr").first.inner_text()


def test_company_page_has_a_chart_for_every_period(app):
    page = app.open("/company/?id=US-AAPL")
    chart = page.locator(".chart-panel")
    chart.wait_for()
    assert [b.inner_text() for b in chart.get_by_role("button").all()] == list(PERIODS)
    assert chart.get_by_role("button", name="1D", exact=True).get_attribute("aria-pressed") == "true"
    text = page.locator("main").inner_text()
    assert "$200.00" in text and "+1.01% (+$2.00)" in text and "Prev. close $198.00" in text and "New York time" in text
    for label in PERIODS:
        chart.get_by_role("button", name=label, exact=True).click()
        assert chart.locator(".recharts-area-curve").count() == 1 and chart.locator(".recharts-reference-dot").count() == 1
        assert (chart.locator(".recharts-bar-rectangle").count() > 0) == (label not in ("5Y", "MAX")), label  # volume
        for side in ("x", "y"):
            labels = chart.locator(f".recharts-{side}Axis-tick-labels text").all_text_contents()
            assert labels and len(labels) == len(set(labels)), (label, labels)
    assert not re.search("NaN|undefined|Infinity|Invalid", page.locator("main").inner_text())
    assert page.evaluate(CONTRAST) == []
    page.set_viewport_size({"width": 390, "height": 800})
    assert page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0
    buttons = [b.bounding_box() for b in chart.get_by_role("button").all()]
    assert len({b["y"] for b in buttons}) == 1 and buttons[-1]["x"] + buttons[-1]["width"] <= 390  # one row on a phone


def test_company_pages_without_a_full_history(app):
    page = app.open("/company/?id=FUND-PLAN_2050")
    page.get_by_text("past prices are estimated from SPY").wait_for()
    assert page.get_by_role("button", name="1D", exact=True).count() == 0  # one price a day
    path = app.web / "data" / "companies" / "US-AAPL.json"
    company = json.loads(path.read_text(encoding="utf-8"))
    company["chart"] = None
    path.write_text(json.dumps(company), encoding="utf-8")
    page = app.open("/company/?id=US-AAPL")
    page.get_by_text("No price history is available").wait_for()
    assert "$200.00" in page.locator("main").inner_text()


def test_axis_covers_the_whole_trading_day_while_the_market_is_open(app):
    path = app.web / "data" / "companies" / "US-AAPL.json"
    company = json.loads(path.read_text(encoding="utf-8"))
    day = company["chart"]["intraday"]
    end = day["times"][-1]
    for k in ("times", "values", "volumes"):
        day[k] = day[k][:13]  # an hour after opening
    day["until"] = end
    path.write_text(json.dumps(company), encoding="utf-8")
    page = app.open("/company/?id=US-AAPL")
    page.get_by_text("market was open at the last update").wait_for()
    chart = page.locator(".chart-panel")
    dot, box = chart.locator(".recharts-reference-dot").bounding_box(), chart.bounding_box()
    assert dot["x"] < box["x"] + box["width"] * 0.35
    assert {"3 PM", "4 PM"} & set(chart.locator(".recharts-xAxis-tick-labels text").all_text_contents())


def _point_at(page, chart, share: float) -> str:
    """The text of the box shown when pointing at a chart, this far along it."""
    box = chart.locator(".recharts-cartesian-grid").bounding_box()
    page.mouse.move(box["x"] + box["width"] * share, box["y"] + box["height"] / 2)
    page.mouse.move(box["x"] + box["width"] * share + 1, box["y"] + box["height"] / 2)
    page.wait_for_timeout(150)
    return chart.locator(".recharts-tooltip-wrapper").inner_text()


def test_pointing_at_a_chart_shows_the_value_and_that_days_own_change(app):
    data = json.loads(json.dumps(app.data))
    # Up a lot, then a day down: still up since the start, but that day was a loss.
    days = ["2026-06-08", "2026-06-09", "2026-06-10", "2026-06-11", "2026-06-12"]
    data["chart_ranges"]["value"]["India"]["1M"] = [{"date": d, "value": v} for d, v in zip(days, (1000, 1100, 1200, 1080, 1090))]
    (app.web / "data" / "portfolio.json").write_text(json.dumps(data), encoding="utf-8")
    page = app.open(tab="India")
    chart = page.locator(".chart-panel")
    chart.get_by_role("button", name="1M", exact=True).click()
    text = re.sub(r"\s+", " ", _point_at(page, chart, 0.75))
    assert "Jun 11, 2026" in text and "Today's shares $1,080" in text
    assert "1 day -10.00% (-$120)" in text and "Since Jun 8 +8.00% (+$80)" in text
    red, green = (chart.locator(f".recharts-tooltip-wrapper .text-{c}").inner_text() for c in ("down", "up"))
    assert "-10.00%" in red and "+8.00%" in green

    chart.get_by_role("button", name="1D", exact=True).click()
    assert re.search(r"Value \$[\d,]+ Since prev\. close [+-][\d.]+% \([+-]\$[\d,]+\)", re.sub(r"\s+", " ", _point_at(page, chart, 0.5)))
    page.get_by_role("tab", name="Retirement", exact=True).click()
    page.locator(".chart-panel").get_by_role("button", name="1Y", exact=True).click()
    assert re.search(r"Balance \$[\d,]+ Paid in \$[\d,]+ Gain [+-][\d.]+% \([+-]\$[\d,]+\)", re.sub(r"\s+", " ", _point_at(page, page.locator(".chart-panel"), 0.9)))
    page = app.open("/company/?id=US-AAPL")
    page.locator(".chart-panel").get_by_role("button", name="5Y", exact=True).click()
    text = re.sub(r"\s+", " ", _point_at(page, page.locator(".chart-panel"), 0.95))
    assert re.search(r"Price \$[\d.]+ 1 week [+-][\d.]+% \([+-]\$[\d.]+\) Since \w+ \d+, \d{4} [+-]", text), text


def test_every_time_says_which_zone_it_is_in(app, browser):
    context = browser.new_context(viewport={"width": 1280, "height": 900}, timezone_id="America/Los_Angeles")
    context.add_cookies(app.context.cookies())
    page = context.new_page()
    try:
        page.goto(app.url)
        page.wait_for_selector(".chart-panel")
        assert re.match(r"Prices updated \d+:\d\d [AP]M PT\b", page.get_by_role("status").first.inner_text())
        assert "in your local time (PT)" in page.locator("main").inner_text()
        assert re.search(r"\d [AP]M PT\n", _point_at(page, page.locator(".chart-panel").first, 0.5))
        page.get_by_role("tab", name="Markets", exact=True).click()
        for name, zone in (("S&P 500", "ET"), ("Sensex", "IST"), ("USD/INR", "London time")):
            card = page.get_by_role("region", name=name, exact=True)
            card.scroll_into_view_if_needed()
            assert re.search(rf"\d [AP]M {zone}\n", _point_at(page, card.locator(".chart-panel"), 0.5)), name
        page.goto(app.url + "/company/?id=US-AAPL")
        page.wait_for_selector(".chart-panel")
        text = page.locator("main").inner_text()
        assert re.search(r"prices updated \d+:\d\d [AP]M PT", text) and "New York time (ET)" in text
    finally:
        context.close()


def test_home_chart_periods(app):
    page = app.open(tab="Home")
    chart = page.locator(".chart-panel")
    assert [b.inner_text() for b in chart.get_by_role("button").all()] == ["6M", "YTD", "1Y", "MAX"]  # bought 500 days ago, one point a month
    for label in ("6M", "YTD", "1Y"):
        chart.get_by_role("button", name=label, exact=True).click()
        assert chart.locator("path.recharts-line-curve").count() == 3
        assert "$475,000" in page.locator("main").inner_text()


def test_company_page_opens_from_the_table(app):
    page = app.open(tab="US Stocks")
    page.locator("tbody tr", has_text="AAPL").click()
    page.wait_for_url("**/company/**")
    page.get_by_text("Apple Inc").first.wait_for()


def test_focus_ring_shows_for_keyboard_only(app):
    page = app.open()
    outline = "() => getComputedStyle(document.activeElement).outlineStyle"
    page.get_by_role("tab", name="India", exact=True).click()
    assert page.evaluate(outline) == "none"
    page.keyboard.press("ArrowRight")
    assert page.evaluate(outline) == "solid"


def test_bundled_font_is_used(app):
    page = app.open()
    page.evaluate("document.fonts.ready")
    loaded = page.evaluate("[...document.fonts].filter(f => f.status === 'loaded').map(f => f.family)")
    family = page.evaluate("getComputedStyle(document.body).fontFamily.split(',')[0].replace(/[\"']/g, '')")
    assert family in [f.strip("\"'") for f in loaded]


def test_theme_choice_is_remembered(app):
    page = app.open()
    page.get_by_role("button", name=re.compile("dark theme")).click()
    page.reload()
    page.wait_for_selector("[role=tab]")
    assert page.evaluate("document.documentElement.classList.contains('dark')")


# Smallest contrast ratio per text element, against the worst color behind it (gradients count every stop).
CONTRAST = r"""() => {
  const parse = s => { const c = document.createElement('canvas').getContext('2d', {willReadFrequently: true}); c.fillStyle = s; c.fillRect(0, 0, 1, 1); const d = c.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (a, b) => [0, 1, 2].map(i => a[i] * a[3] + b[i] * (1 - a[3])).concat(1);
  const lum = c => { const [r, g, b] = c.slice(0, 3).map(v => (v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  const behind = e => {
    const layers = [];
    for (; e; e = e.parentElement) {
      const s = getComputedStyle(e), stops = s.backgroundImage.includes('gradient') ? s.backgroundImage.match(/(rgba?|oklch|oklab|lab|color)\([^()]*\)/g).map(parse) : [];
      const layer = stops.length ? stops : [parse(s.backgroundColor)];
      if (layer.some(c => c[3] > 0)) layers.push(layer);
      if (layer.every(c => c[3] === 1)) break;
    }
    let colors = [[255, 255, 255, 1]];
    for (const layer of layers.reverse()) colors = layer.flatMap(c => colors.map(b => over(c, b)));
    return colors;
  };
  const bad = new Map();
  for (const e of document.querySelectorAll('body *')) {
    const text = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join('');
    if (!text || !e.checkVisibility({opacityProperty: true, visibilityProperty: true}) || e.closest('svg, script, style, option, :disabled')) continue;
    const s = getComputedStyle(e), size = parseFloat(s.fontSize), large = size >= 24 || (size >= 18.66 && +s.fontWeight >= 700);
    const worst = Math.min(...behind(e).map(b => ratio(over(parse(s.color), b), b)));
    if (worst < (large ? 3 : 4.5)) bad.set(text.slice(0, 40), +worst.toFixed(2));
  }
  return [...bad];
}"""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_text_is_readable(app, theme):
    page = app.open()
    if theme == "dark":
        page.get_by_role("button", name=re.compile("dark theme")).click()
    page.add_style_tag(content="*, *::before, *::after { transition: none !important; animation: none !important; }")
    for tab in ALL_TABS:
        page.get_by_role("tab", name=tab, exact=True).click()
        assert page.evaluate(CONTRAST) == [], tab
    for path in ("/manage/", "/import/", "/account/", "/signin/"):
        if path == "/signin/":
            app.context.clear_cookies()
        app.open(path)
        page.get_by_role("heading").first.wait_for()
        page.wait_for_timeout(400)
        assert page.evaluate(CONTRAST) == [], path


@pytest.mark.parametrize("width", [390, 1280])
def test_page_never_scrolls_sideways(app, width):
    page = app.open()
    page.set_viewport_size({"width": width, "height": 800})
    for tab in ALL_TABS:
        page.get_by_role("tab", name=tab, exact=True).click()
        assert page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0, tab


def test_manage_page_saves_an_edit_without_rounding(app):
    page = app.open("/manage/")
    for tab in TABS:
        page.get_by_role("button", name=re.compile(f"^{tab}")).first.wait_for()
    result = page.evaluate("""async () => {
        const headers = {'Content-Type': 'application/json', 'X-MoneyLens': '1'};
        const holding = {symbol: 'MSFT', exchange: 'US', name: 'Microsoft Corp', quantity: '1234.5678', cost_basis_usd: '98765.43'};
        const r = await fetch('/api/manage', {method: 'POST', headers, body: JSON.stringify({action: 'holding.upsert', portfolio: 'US Stocks', holding, original: {portfolio: 'US Stocks', exchange: 'US', symbol: 'MSFT'}})});
        return [r.status, await r.text()];
    }""")
    assert result[0] == 200, result[1]
    assert ",1234.5678,,98765.43," in (app.home / "holdings.csv").read_text(encoding="utf-8")


def test_import_page_opens(app):
    page = app.open("/import/")
    page.get_by_role("heading").first.wait_for()
    assert "Zerodha" in page.locator("main").inner_text()


def test_sign_out_and_back_in(app):
    page = app.open(tab="Gold")
    page.evaluate("localStorage.setItem('zerodha-accounts', 'ZX9876')")
    page.get_by_role("button", name="Account: owner@example.com").click()
    page.get_by_role("button", name="Sign out").click()
    page.wait_for_url("**/signin/")
    assert page.evaluate("localStorage.getItem('zerodha-accounts')") is None  # nothing left for the next person
    assert page.evaluate("sessionStorage.getItem('tab')") is None
    page.go_back()
    assert "$" not in page.locator("body").inner_text()
    page.goto(app.url)
    page.wait_for_url("**/signin/**")
    assert "$" not in page.locator("main").inner_text()

    page.get_by_label("Email").fill("owner@example.com")
    page.get_by_label("Password", exact=True).fill("not my password")
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("alert").filter(has_text="Wrong email or password").wait_for()
    page.get_by_label("Password", exact=True).fill("violet kettle orbit")
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_selector("[role=tab]")
    assert dollars(card(page, "Value").inner_text()) > 0
    app.problems[:] = [p for p in app.problems if "401" not in p]  # the browser logs the wrong password


def test_new_person_signs_up_to_an_empty_dashboard(app):
    page = app.open("/account/")
    page.get_by_label("Who is it for?").fill("Nina New")
    page.get_by_role("button", name="Create invite link").click()
    link = page.get_by_label("Link for Nina New").input_value()
    page.get_by_role("button", name="Cancel the invite for Nina New").wait_for()

    app.context.clear_cookies()
    app.open("/manage/")
    assert "/signin/?next=" in page.url
    page.get_by_text("invite-only").wait_for()
    assert page.get_by_role("button", name=re.compile("Create")).count() == 0
    app.open("/signin/")
    page.goto(link)  # pasted into a tab that already shows this page
    page.get_by_role("heading", name="Create your account").wait_for()
    assert page.get_by_label("Name").input_value() == "Nina New"
    page.get_by_label("Email").fill("nina@example.com")
    page.get_by_label("Password", exact=True).fill("maple ladder forty")
    page.get_by_role("button", name="Create account").click()
    page.get_by_role("heading", name="Welcome").wait_for()
    text = page.locator("main").inner_text()
    assert "$" not in text and not any(tab in text for tab in TABS)
    page.get_by_role("link", name="Add things by hand").click()
    page.wait_for_url("**/manage/")
    page.get_by_text("Create your first portfolio").wait_for()  # its examples include "India" and "Gold"
    assert not any(tab in page.locator("main").inner_text() for tab in ("US Stocks", "Parents", "Retirement"))
    app.problems[:] = [p for p in app.problems if "404" not in p]  # no data yet


def test_an_invite_link_that_no_longer_works_says_so(app):
    app.context.clear_cookies()
    page = app.open("/signin/#invite=used-up")
    page.get_by_role("alert").filter(has_text="already used").wait_for()
    page.get_by_role("button", name="Sign in").wait_for()
    assert page.get_by_role("button", name=re.compile("Create")).count() == 0
    app.problems[:] = [p for p in app.problems if "404" not in p]


def test_sign_in_page_on_a_phone(app):
    app.context.clear_cookies()
    page = app.open("/signin/")
    page.set_viewport_size({"width": 360, "height": 740})
    page.get_by_role("button", name="Sign in").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0
    assert page.get_by_role("button", name="Continue with Google").count() == 0  # not set up here


def test_ai_insight_shows_its_age_and_what_it_missed(app):
    path = app.web / "data" / "companies" / "US-AAPL.json"
    company = json.loads(path.read_text(encoding="utf-8"))
    company["insight"] = {"mode": "ai", "model": "test model", "as_of": "2026-06-15", "headline": "Solid quarter", "sentiment": "positive", "thesis_change": False, "key_points": [], "red_flags": [], "watch": []}
    doc = {"kind": "earnings", "url": "https://example.com/x", "source": "sec", "snippets": []}
    company["documents"] = [{**doc, "title": "Third quarter results", "date": "2026-07-30"}, {**doc, "title": "Second quarter results", "date": "2026-04-30"}]
    path.write_text(json.dumps(company), encoding="utf-8")
    page = app.open("/company/?id=US-AAPL")
    page.get_by_text("written Jun 15, 2026").wait_for()
    notice = page.locator(".banner").inner_text()
    assert "Third quarter results (Jul 30, 2026)" in notice and "Second quarter" not in notice
