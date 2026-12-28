"use client";

import { useEffect, useState } from "react";
import { RangeBar } from "@/components/Charts";
import { PriceChart } from "@/components/PriceChart";
import { RangeButtons } from "@/components/RangeButtons";
import type { Market } from "@/lib/data";
import { inrBig, pct, tone } from "@/lib/format";
import { available, priceCharts, type RangeLabel, RANGES, showDate as show } from "@/lib/ranges";

export const MARKETS_TAB = "Markets";

const UNIT = { points: "", ounce: "per ounce", barrel: "per barrel", rupees: "per US dollar" };
const SIGN = { points: "", ounce: "$", barrel: "$", rupees: "₹" };
const ZONE = { Currency: "London", US: "New York", India: "India", Commodities: "New York" };
const TITLE = { Currency: "Currency", US: "US", India: "India", Commodities: "Gold and oil" };

const price = (m: Market, v: number) =>
  `${SIGN[m.unit]}${v.toLocaleString(m.group === "India" ? "en-IN" : "en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** One-line prices above the tabs, like Google Finance. Choosing one opens its chart. */
export function MarketStrip({ markets, onSelect }: { markets: Market[]; onSelect: (id: string) => void }) {
  return (
    <section aria-label="Market prices" className="mb-5 flex overflow-x-auto rounded-2xl border border-line bg-card shadow-sm">
      {markets.filter((m) => m.group !== "Currency").map((m) => ( // the header already shows the exchange rate
        <button
          key={m.id}
          onClick={() => onSelect(m.id)}
          title={`Open the ${m.name} chart`}
          className="min-w-[132px] flex-1 cursor-pointer border-0 border-r border-solid border-line bg-transparent px-4 py-2.5 text-left font-[inherit] text-fg last:border-r-0 hover:bg-chip"
        >
          <span className="block text-xs font-semibold whitespace-nowrap">{m.name}</span>
          <span className="num block text-[15px] font-bold whitespace-nowrap">{price(m, m.price)}</span>
          <span className="num block text-xs whitespace-nowrap">
            <span className={`font-semibold ${tone(m.day_pct)}`}>{pct(m.day_pct)}</span> <span className="text-muted">{show(m.as_of, { month: "short", day: "numeric" })}</span>
          </span>
        </button>
      ))}
    </section>
  );
}

function MarketCard({ m, all }: { m: Market; all: { range: RangeLabel } }) {
  const [chosen, setChosen] = useState(all.range);
  useEffect(() => setChosen(all.range), [all]);
  const charts = priceCharts(m);
  const ranges = available(charts);
  const range = ranges.includes(chosen) ? chosen : "5D";
  const points = charts[range]!;
  const oneDay = range === "1D";
  // A day is measured from the previous close, not from where trading opened.
  const change = oneDay ? m.day_pct : (points[points.length - 1].value / points[0].value - 1) * 100;
  const day = m.price - m.prev_close;
  return (
    <section id={`market-${m.id}`} aria-label={m.name} className="card scroll-mt-4" style={{ marginBottom: 0 }}>
      <div className="topbar" style={{ marginBottom: 8 }}>
        <div>
          <h3 style={{ marginBottom: 2 }}>{m.name}</h3>
          <div className="num text-2xl font-bold">
            {price(m, m.price)} <span className="text-sm font-normal text-muted">{UNIT[m.unit]}</span>
          </div>
          {m.inr_10g != null && <div className="num small muted">About {inrBig(m.inr_10g)} per 10 grams, before Indian duty and GST</div>}
        </div>
        <div className="num text-right">
          <div className={`font-semibold ${tone(day)}`}>
            {day >= 0 ? "+" : "-"}
            {price(m, Math.abs(day))} ({pct(m.day_pct)})
          </div>
          <div className="small muted">{show(m.as_of, { weekday: "short", month: "short", day: "numeric" })}</div>
          {points[0].date.includes("T") && <div className="small muted">{ZONE[m.group]} time</div>}
        </div>
      </div>
      <PriceChart
        points={points}
        up={change >= 0}
        name={m.name}
        height={210}
        format={(v) => price(m, v)}
        tick={(v) => v.toLocaleString(m.group === "India" ? "en-IN" : "en-US", { maximumFractionDigits: m.unit === "rupees" ? 3 : 2 })}
        prevClose={m.prev_close}
        until={m.intraday?.until}
        range={range}
        ranges={ranges}
        onRange={setChosen}
      />
      {range !== chosen && <p className="small muted" style={{ margin: "6px 0 0" }}>No prices within this day yet, so this shows 5 days.</p>}
      <div className="num small mt-2 flex flex-wrap justify-between gap-x-4">
        <span>
          {range === "MAX" ? `Since ${points[0].date.slice(0, 4)}` : range} <b className={tone(change)}>{pct(change, oneDay ? 2 : 1)}</b>
        </span>
        <span>
          This year <b className={tone(m.ytd_pct)}>{pct(m.ytd_pct, 1)}</b>
        </span>
      </div>
      <RangeBar low={m.low_52w} high={m.high_52w} value={m.price} />
      <div className="num small muted flex flex-wrap justify-between gap-x-4">
        <span>52-week low {price(m, m.low_52w)}</span>
        <span>high {price(m, m.high_52w)}</span>
      </div>
    </section>
  );
}

export function MarketsView({ markets, focus }: { markets: Market[]; focus: { id: string } | null }) {
  const [all, setAll] = useState<{ range: RangeLabel }>({ range: "1D" });
  useEffect(() => {
    if (focus) document.getElementById(`market-${focus.id}`)?.scrollIntoView({ block: "start" });
  }, [focus]);
  return (
    <>
      <div className="topbar">
        <div className="small muted flex-1 basis-[320px]">Prices from your last refresh, not live. For information only; they aren&apos;t part of your totals. These buttons set every chart; the ones under a chart set just that one.</div>
        <div className="min-w-0" style={{ flex: "0 1 440px" }}>
          <RangeButtons label="Period for all charts" range={all.range} ranges={RANGES} onRange={(range) => setAll({ range })} />
        </div>
      </div>
      {(["Currency", "US", "India", "Commodities"] as const).map((group) => {
        const list = markets.filter((m) => m.group === group);
        return (
          list.length > 0 && (
            <div key={group} className="mb-6">
              <h2>{TITLE[group]}</h2>
              <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,380px),1fr))]">
                {list.map((m) => (
                  <MarketCard key={m.id} m={m} all={all} />
                ))}
              </div>
            </div>
          )
        );
      })}
      <p className="small muted">USD/INR is the market rate; banks and transfer services usually give you less. 1D is the latest trading day, and its dotted line is the close before it. Gold and oil are futures prices in US dollars; their 1D charts end at the day&apos;s closing price, which can differ a little from the last trade. Changes compare closing prices, and the 52-week range uses closing prices too.</p>
    </>
  );
}
