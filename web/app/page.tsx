"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { Sparkline } from "@/components/Charts";
import { Briefing } from "@/components/Briefing";
import { Donut, type Slice } from "@/components/Donut";
import { Heatmap } from "@/components/Heatmap";
import { FEED_TAB, FeedView } from "@/components/Feed";
import { Hero, StatRow } from "@/components/Hero";
import { MARKETS_TAB, MarketStrip, MarketsView } from "@/components/Markets";
import { WATCHLIST_TAB, WatchlistView } from "@/components/Watchlist";
import { GetStarted, Welcome } from "@/components/Welcome";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { BalanceChart, type BalancePoint, ValueChart } from "@/components/ValueChart";
import { CD_TAB, DepositsView, HOME_TAB, HomeView, NET_WORTH_TAB, NetWorthView } from "@/components/NetWorth";
import { loadPortfolio, type Portfolio, type Row } from "@/lib/data";
import { useFreshPrices } from "@/lib/freshPrices";
import { available, type Charts, type RangeLabel, since } from "@/lib/ranges";
import { ago, money, moneyBig, pct, qty, ReturnCell, signedMoney, tone } from "@/lib/format";

type SortKey = "symbol" | "day_change_usd" | "day_change_pct" | "gain_usd" | "gain_pct" | "value_usd" | "weight_pct" | "latest_doc" | "xirr_pct" | "change_1y_pct";


type ViewRow = Row & { portfolios: string[] };

const sumOrNull = (vals: (number | null)[]) => (vals.some((v) => v == null) ? null : vals.reduce<number>((a, v) => a + (v as number), 0));

/** One row per security, summing its positions across portfolios. */
function combineAcrossPortfolios(rows: Row[]): ViewRow[] {
  const groups = new Map<string, Row[]>();
  for (const r of rows) groups.set(r.id, [...(groups.get(r.id) ?? []), r]);
  const grand = rows.reduce((a, r) => a + (r.value_usd ?? 0), 0);
  return [...groups.values()].map((g) => {
    const value = sumOrNull(g.map((r) => r.value_usd));
    const cost = sumOrNull(g.map((r) => r.cost_usd));
    const gain = value != null && cost ? value - cost : null;
    return {
      ...g[0],
      key: g[0].id,
      portfolios: g.map((r) => r.portfolio),
      quantity: g.reduce((a, r) => a + r.quantity, 0),
      value_usd: value,
      day_change_usd: sumOrNull(g.map((r) => r.day_change_usd)),
      cost_usd: cost,
      gain_usd: gain,
      gain_pct: gain != null && cost ? (gain / cost) * 100 : null,
      weight_pct: value != null && grand ? (value / grand) * 100 : null,
      ...g[0].sec_return,
    };
  });
}

/** The open tab, kept for reloads and for coming back from another page. The demo keeps its own. */
const TAB_KEY = `tab${process.env.NEXT_PUBLIC_BASE_PATH || ""}`;

const tabsOf = (d: Portfolio) => [
  ...(d.markets?.length ? [MARKETS_TAB] : []),
  WATCHLIST_TAB,
  FEED_TAB,
  "All",
  ...d.portfolios,
  ...(d.networth?.deposits?.length ? [CD_TAB] : []),
  ...(d.networth?.home ? [HOME_TAB] : []),
  ...(d.networth ? [NET_WORTH_TAB] : []),
];

export default function Home() {
  const router = useRouter();
  const [data, setData] = useState<Portfolio | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [chosenTab, setChosenTab] = useState("All");
  const tab = data && tabsOf(data).includes(chosenTab) ? chosenTab : "All"; // it may have been renamed or deleted
  const setTab = (t: string) => {
    setChosenTab(t);
    sessionStorage.setItem(TAB_KEY, t);
  };
  const [market, setMarket] = useState<{ id: string } | null>(null);
  const [range, setRange] = useState<RangeLabel>("1D");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "day_change_usd", desc: true });
  const [allocBy, setAllocBy] = useState<"portfolio" | "holding">("portfolio");

  useEffect(() => {
    setChosenTab(sessionStorage.getItem(TAB_KEY) ?? "All");
    loadPortfolio().then(setData).catch((e) => setError(String(e)));
    // Pick up refreshed data when returning to a page that was left open.
    const onShow = () => {
      if (document.visibilityState !== "visible") return;
      loadPortfolio()
        .then((next) => setData((cur) => (cur?.generated_at === next.generated_at ? cur : next)))
        .catch(() => {});
    };
    document.addEventListener("visibilitychange", onShow);
    window.addEventListener("focus", onShow);
    return () => {
      document.removeEventListener("visibilitychange", onShow);
      window.removeEventListener("focus", onShow);
    };
  }, []);

  const prices = useFreshPrices(() => {
    loadPortfolio()
      .then((next) => {
        setData(next);
        setError(null); // a new person's first dashboard has just been made
      })
      .catch(() => {});
  });

  const rows = useMemo(() => {
    if (!data) return [];
    const q = query.trim().toLowerCase();
    const scoped: ViewRow[] =
      tab === "All" ? combineAcrossPortfolios(data.holdings) : data.holdings.filter((h) => h.portfolio === tab).map((h) => ({ ...h, portfolios: [h.portfolio] }));
    const list = scoped.filter((h) => !q || h.symbol.toLowerCase().includes(q) || h.name.toLowerCase().includes(q));
    const val = (r: ViewRow) => r[sort.key] ?? (sort.key === "symbol" || sort.key === "latest_doc" ? "" : -Infinity);
    return [...list].sort((a, b) => {
      const x = val(a), y = val(b);
      const c = typeof x === "string" ? String(x).localeCompare(String(y)) : (x as number) - (y as number);
      return sort.desc ? -c : c;
    });
  }, [data, tab, query, sort]);

  const totals = useMemo(() => {
    const t = { value: 0, day: 0, cost: 0, gain: 0 };
    for (const r of rows) {
      t.value += r.value_usd ?? 0;
      t.day += r.day_change_usd ?? 0;
      if (r.gain_usd != null && r.cost_usd != null) {
        t.cost += r.cost_usd;
        t.gain += r.gain_usd;
      }
    }
    return t;
  }, [rows]);

  if (error?.includes("HTTP 404")) return <Welcome preparing={prices === "updating"} />;
  if (error)
    return (
      <div className="card">
        Couldn&apos;t load data ({error}). If the dashboard server stopped, start it with <code>.\run.ps1 -ServeOnly</code>.
      </div>
    );
  if (!data) return <p className="muted">Loading…</p>;

  const header = (key: SortKey, label: string, cls = "") => (
    <th className={cls} onClick={() => setSort((s) => ({ key, desc: s.key === key ? !s.desc : key !== "symbol" }))}>
      {sort.key === key ? (sort.desc ? "↓ " : "↑ ") : ""}
      {label}
    </th>
  );
  const prevValue = totals.value - totals.day;
  const digestItems = data.digest.items.filter((i) => tab === "All" || data.holdings.some((h) => h.symbol === i.symbol && h.portfolio === tab));
  const nw = data.networth ?? null;
  const markets = data.markets ?? [];
  const investmentTotal = data.holdings.reduce((a, h) => a + (h.value_usd ?? 0), 0);
  const deposits = nw?.deposits ?? [];
  const cdTotal = deposits.reduce((a, d) => a + d.value, 0);
  // The All tab counts CDs too, except while a search narrows it to matching stocks.
  const cdShown = tab === "All" && !query.trim() ? cdTotal : 0;
  const gain = totals.gain + (cdShown ? deposits.reduce((a, d) => a + d.interest_earned, 0) : 0);
  const cost = totals.cost + (cdShown ? deposits.reduce((a, d) => a + d.amount, 0) : 0);
  const cdSlices: Slice[] = cdTotal ? [{ label: CD_TAB, value: cdTotal, gainPct: (deposits.reduce((a, d) => a + d.interest_earned, 0) / deposits.reduce((a, d) => a + d.amount, 0)) * 100 }] : [];
  const gainPctOf = (hs: Row[]) => {
    const cost = hs.reduce((a, h) => a + (h.cost_usd ?? 0), 0);
    const gain = hs.reduce((a, h) => a + (h.gain_usd ?? 0), 0);
    return cost ? (gain / cost) * 100 : null;
  };
  const byPortfolio: Slice[] = [...data.portfolios
    .map((p) => {
      const hs = data.holdings.filter((h) => h.portfolio === p);
      return { label: p, value: hs.reduce((a, h) => a + (h.value_usd ?? 0), 0), ret: data.portfolio_returns?.[p], gainPct: gainPctOf(hs) };
    }), ...cdSlices]
    .sort((x, y) => y.value - x.value);
  const holdingSlices: Slice[] = combineAcrossPortfolios(data.holdings)
    .map((h) => ({ label: /^\d/.test(h.symbol) ? h.name.split(/\s+/).slice(0, 3).join(" ") : h.symbol, value: h.value_usd ?? 0, ret: h.sec_return, gainPct: h.gain_pct }))
    .sort((x, y) => y.value - x.value);
  const byHolding: Slice[] = [...holdingSlices.slice(0, 12), { label: `Other (${holdingSlices.length - 12})`, value: holdingSlices.slice(12).reduce((a, s) => a + s.value, 0) }, ...cdSlices];

  const proxy = data.portfolio_returns?.[tab]?.change_1y_proxy ?? undefined;
  const inTab = data.holdings.filter((h) => tab === "All" || h.portfolio === tab);
  const worth = inTab.reduce((a, h) => a + (h.value_usd ?? 0), 0);
  const dayUsd = inTab.reduce((a, h) => a + (h.day_change_usd ?? 0), 0);
  const cdsHere = tab === "All" ? cdTotal : 0;
  const byRange = data.chart_ranges?.value[tab];
  const year = byRange?.["1Y"] ?? data.value_history?.[tab] ?? [];
  const today = byRange?.["1D"]?.map((p) => ({ ...p, value: p.value + cdsHere }));
  const values: Charts = { ...byRange, "1Y": year, "6M": since(year, "6M"), YTD: since(year, "YTD"), ...(today && { "1D": today }) };
  const paid = data.chart_ranges?.balance[tab];
  const paidYear = paid?.["1Y"] ?? data.balance_history?.[tab];
  const balance: Charts<BalancePoint> | null = paidYear ? { ...paid, "1Y": paidYear, "6M": since(paidYear, "6M"), YTD: since(paidYear, "YTD") } : null;
  const ranges = available(balance ? { ...balance, "1D": values["1D"] } : values);
  const picker = { range: ranges.includes(range) ? range : ranges.includes("1Y") ? "1Y" : ranges[0], ranges, onRange: setRange } as const;

  return (
    <>
      <Hero
        // With only a home, loans or CDs, the net worth is the number that matters.
        {...(data.holdings.length || !nw ? { value: investmentTotal, cds: cdTotal } : { value: nw.assets - nw.liabilities, caption: "Net worth" })} generatedAt={data.generated_at} usdInr={data.usd_inr} fxChange={data.usd_inr_change} prices={prices} />

      {markets.length > 0 && (
        <MarketStrip
          markets={markets}
          onSelect={(id) => {
            setMarket({ id }); // a new object each time, so choosing the same one again scrolls back to it
            setTab(MARKETS_TAB);
          }}
        />
      )}

      {data.warnings.length > 0 && (
        <details className="banner">
          <summary>{data.warnings.length} data warning(s)</summary>
          <ul>{data.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
        </details>
      )}

      <Tabs
        value={tab}
        onValueChange={(t) => {
          setMarket(null);
          setTab(t);
        }}
        className="mb-5"
      >
        <TabsList>
          {tabsOf(data).map((p) => (
            <TabsTrigger key={p} value={p}>
              {p}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>

      {markets.length > 0 && tab === MARKETS_TAB ? (
        <MarketsView markets={markets} focus={market} />
      ) : tab === FEED_TAB ? (
        <FeedView holdings={data.holdings} watchlist={data.watchlist ?? []} portfolios={data.portfolios} version={data.generated_at} />
      ) : tab === WATCHLIST_TAB ? (
        <WatchlistView stocks={data.watchlist ?? []} onData={() => loadPortfolio().then(setData).catch(() => {})} />
      ) : nw && tab === HOME_TAB ? (
        <HomeView nw={nw} />
      ) : nw?.deposits?.length && tab === CD_TAB ? (
        <DepositsView nw={nw} />
      ) : nw && tab === NET_WORTH_TAB ? (
        <NetWorthView nw={nw} portfolios={byPortfolio.filter((p) => p.label !== CD_TAB)} usdInr={data.usd_inr} />
      ) : tab === "All" && data.holdings.length === 0 ? (
        <GetStarted begun={!!nw && (nw.assets > 0 || nw.liabilities > 0)} />
      ) : (
        <>
      <StatRow
        value={totals.value + cdShown}
        valueNote={cdShown ? `includes ${moneyBig(cdShown)} in CDs` : undefined}
        day={totals.day}
        dayPct={prevValue ? (totals.day / prevValue) * 100 : null}
        // Only funds: they're priced after the close. A stock that hasn't traded, or a typed-in price, isn't "on its way".
        waiting={rows.filter((r) => r.price_late && r.exchange === "FUND" && (r.value_usd ?? 0) > totals.value / 100).map((r) => (tab === "All" ? r.portfolios[0] : r.symbol))}
        gain={gain}
        gainPct={cost ? (gain / cost) * 100 : null}
        holdings={rows.length + (cdShown ? deposits.length : 0)}
        dividends={data.dividends?.[tab]}
        all={tab === "All"}
      />

      {picker.ranges.length > 0 &&
        (balance && picker.range !== "1D" ? (
          <BalanceChart points={balance[picker.range]!} title={`${tab} balance`} proxy={proxy} sold={data.chart_ranges?.sold?.includes(tab)} {...picker} />
        ) : (
          <ValueChart
            points={values[picker.range]!}
            total={worth + cdsHere}
            title={tab === "All" ? "Portfolio" : tab}
            proxy={proxy}
            day={{ usd: dayUsd, pct: worth - dayUsd ? (dayUsd / (worth - dayUsd)) * 100 : null }}
            covered={data.chart_ranges?.coverage[tab]?.[picker.range as "MAX"]}
            until={data.chart_ranges?.until?.[tab]}
            {...picker}
          />
        ))}

      {tab === "All" && (
        <div className="card">
          <div className="topbar">
            <h2>Allocation</h2>
            <div className="tabs" style={{ marginBottom: 0, borderBottom: 0 }}>
              {(["portfolio", "holding"] as const).map((k) => (
                <button key={k} className={`tab ${allocBy === k ? "active" : ""}`} onClick={() => setAllocBy(k)}>
                  By {k}
                </button>
              ))}
            </div>
          </div>
          <Donut slices={allocBy === "portfolio" ? byPortfolio : byHolding} showReturns />
          <p className="small muted">Investments only; the home and cars are on the Net worth tab.</p>
        </div>
      )}

      <Briefing digest={{ ...data.digest, items: digestItems }} holdings={data.holdings} />

      {rows.length > 1 && (
        <Heatmap
          items={rows.map((r) => ({
            id: r.id,
            label: /^\d/.test(r.symbol) ? r.name.split(/\s+/)[0] : r.symbol,
            value: r.value_usd ?? 0,
            day: r.day_change_pct,
            total: r.gain_pct,
            oneYear: r.change_1y_pct ?? null,
          }))}
        />
      )}

      <div className="card">
        <div className="topbar">
          <h2>Holdings</h2>
          <input className="search" placeholder="Filter symbol or name" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {header("symbol", "Symbol")}
                <th>Price</th>
                <th>Qty</th>
                {header("day_change_usd", "Day change")}
                {header("gain_usd", "Total gain/loss")}
                {header("value_usd", "Value")}
                {header("weight_pct", "Weight")}
                {header("change_1y_pct", "1Y")}
                {header("xirr_pct", "XIRR")}
                <th className="left">3M</th>
                {header("latest_doc", "AI signal", "left")}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.key} onClick={() => router.push(`/company/?id=${encodeURIComponent(r.id)}`)}>
                  <td>
                    <div className="sym">{r.symbol}</div>
                    <div className="name">{r.name}</div>
                    {tab === "All" && r.portfolios.length > 1 && <div className="name">{r.portfolios.join(" · ")}</div>}
                  </td>
                  <td>{money(r.price, r.currency)}</td>
                  <td>{qty(r.quantity)}</td>
                  <td className={tone(r.day_change_usd)}>
                    {signedMoney(r.day_change_usd)}
                    <div className="small">({pct(r.day_change_pct)})</div>
                  </td>
                  <td className={tone(r.gain_usd)}>
                    {signedMoney(r.gain_usd)}
                    <div className="small">({pct(r.gain_pct)})</div>
                  </td>
                  <td>{moneyBig(r.value_usd)}</td>
                  <td>{r.weight_pct == null ? "—" : `${r.weight_pct.toFixed(1)}%`}</td>
                  <td className={tone(r.change_1y_pct)}>{r.change_1y_pct == null ? <span className="muted">—</span> : pct(r.change_1y_pct, 1)}</td>
                  <td>
                    <ReturnCell r={r} gainPct={r.gain_pct} />
                  </td>
                  <td className="left"><Sparkline data={r.spark} /></td>
                  <td className="signal">
                    {r.insight?.thesis_change && <span className="chip thesis">Thesis</span>}
                    {r.insight?.mode === "ai" && (r.insight.red_flags?.length ?? 0) > 0 && <span className="chip flag">{r.insight.red_flags.length} flag{r.insight.red_flags.length > 1 ? "s" : ""}</span>}
                    <div className="hl">
                      {r.insight?.sentiment && <span className={`dot ${r.insight.sentiment}`} />}
                      {r.insight?.headline || <span className="muted">—</span>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
        </>
      )}
    </>
  );
}
