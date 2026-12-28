"use client";

import { ArrowDown, ArrowUp } from "lucide-react";
import { useState } from "react";
import { PriceChart } from "@/components/PriceChart";
import type { Company } from "@/lib/data";
import { money, pct } from "@/lib/format";
import { available, priceCharts, type RangeLabel, showDate } from "@/lib/ranges";

const PERIOD = { "5D": "past 5 days", "1M": "past month", "6M": "past 6 months", YTD: "year to date", "1Y": "past year", "5Y": "past 5 years" };

/** A holding's price, its change over the chosen period, and its chart. */
export function StockChart({ c }: { c: Company }) {
  const [chosen, setChosen] = useState<RangeLabel>("1D");
  const charts = c.chart ? priceCharts(c.chart) : {};
  const ranges = available(charts);
  const range = ranges.includes(chosen) ? chosen : (ranges[0] ?? "1D");
  const points = charts[range];
  const oneDay = range === "1D";
  const from = oneDay || !points ? c.prev_close : points[0].value;
  const change = c.price != null && from != null ? c.price - from : null;
  const percent = change != null && from ? (change / from) * 100 : null;
  const up = (change ?? 0) >= 0;
  const zone = c.market === "IN" ? "Asia/Kolkata" : "America/New_York";
  const today = c.price_date === new Date().toLocaleDateString("en-CA", { timeZone: zone });
  const day = c.price_date ? showDate(c.price_date, { weekday: "short", month: "short", day: "numeric" }) : null;
  const period = oneDay || !points ? (today || !day ? "today" : `on ${day}`) : range === "MAX" ? `since ${points[0].date.slice(0, 4)}` : PERIOD[range];
  const Arrow = up ? ArrowUp : ArrowDown;
  const status = c.chart?.intraday?.until ? "market was open at the last update" : "closing price";
  const tick = (v: number) => v.toLocaleString(c.currency === "INR" ? "en-IN" : "en-US", { maximumFractionDigits: 2 });
  return (
    <>
      <div className="num flex flex-wrap items-center gap-x-3">
        <span className="price-big font-semibold">{money(c.price, c.currency)}</span>
        {change != null && (
          <span className={`inline-flex items-center gap-1.5 text-lg ${up ? "up" : "down"}`}>
            <Arrow size={18} strokeWidth={3} aria-hidden />
            {pct(percent)} ({up ? "+" : "-"}
            {money(Math.abs(change), c.currency)}) {period}
          </span>
        )}
      </div>
      <div className="small muted" style={{ marginBottom: 10 }}>
        {[day, status, c.currency].filter(Boolean).join(" · ")}
        {c.chart?.intraday && ` · chart in ${c.market === "IN" ? "India time (IST)" : "New York time (ET)"}`}
      </div>
      {points ? (
        <PriceChart points={points} up={up} format={(v) => money(v, c.currency)} tick={tick} height={300} prevClose={c.prev_close ?? undefined} until={c.chart?.intraday?.until} zone={c.market === "IN" ? "IST" : "ET"} range={range} ranges={ranges} onRange={setChosen} />
      ) : (
        <p className="muted">No price history is available for this holding, only its latest price.</p>
      )}
      {c.chart_proxy && points && <p className="small muted" style={{ margin: "8px 0 0" }}>This fund has no public price, so past prices are estimated from {c.chart_proxy}.</p>}
    </>
  );
}
