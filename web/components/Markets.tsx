"use client";

import { useEffect, useState } from "react";
import { Area, AreaChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { RangeBar } from "@/components/Charts";
import type { Market } from "@/lib/data";
import { inrBig, monthStarts, pct, tone } from "@/lib/format";

export const MARKETS_TAB = "Markets";

const RANGES = [
  { label: "1D", months: 0 },
  { label: "1M", months: 1 },
  { label: "6M", months: 6 },
  { label: "1Y", months: 12 },
  { label: "5Y", months: 60 },
] as const;
type Range = (typeof RANGES)[number];

const UNIT = { points: "", ounce: "per ounce", barrel: "per barrel" };

const asDate = (d: string) => new Date(`${d}T00:00:00`);
const show = (d: string, opts: Intl.DateTimeFormatOptions) => asDate(d).toLocaleDateString("en-US", opts);
const price = (m: Market, v: number) =>
  `${m.unit === "points" ? "" : "$"}${v.toLocaleString(m.group === "India" ? "en-IN" : "en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

const clock = (t: string) => {
  const [h, min] = t.split(":").map(Number);
  return `${h % 12 || 12}${min ? `:${String(min).padStart(2, "0")}` : ""} ${h < 12 ? "AM" : "PM"}`;
};

/** Points from the last close on or before the start of the range, so the change shown covers the whole range. */
function inRange(m: Market, months: number) {
  if (!months) return (m.intraday?.times ?? []).map((date, i) => ({ date, value: m.intraday!.values[i] }));
  const start = asDate(m.as_of);
  const day = start.getDate();
  start.setMonth(start.getMonth() - months);
  if (start.getDate() !== day) start.setDate(0); // e.g. 31 March minus a month is the end of February
  const from = m.dates.findLastIndex((d) => asDate(d) <= start);
  return m.dates.map((date, i) => ({ date, value: m.values[i] })).slice(Math.max(0, from));
}

function axis(dates: string[], months: number): { ticks: string[]; format: (d: string) => string } {
  if (!months) {
    const hours = dates.filter((t) => t.endsWith(":00"));
    const step = Math.ceil(hours.length / 6);
    return { ticks: hours.filter((_, i) => i % step === 0), format: clock };
  }
  if (months === 1) {
    const step = Math.ceil(dates.length / 6);
    return { ticks: dates.filter((_, i) => i % step === 0), format: (d) => show(d, { month: "short", day: "numeric" }) };
  }
  if (months > 12) return { ticks: dates.filter((d, i) => i > 0 && d.slice(0, 4) !== dates[i - 1].slice(0, 4)), format: (d) => d.slice(0, 4) };
  return { ticks: monthStarts(dates), format: (d) => show(d, { month: "short", ...(d.slice(5, 7) === "01" && { year: "numeric" }) }) };
}

/** One-line prices above the tabs, like Google Finance. Choosing one opens its chart. */
export function MarketStrip({ markets, onSelect }: { markets: Market[]; onSelect: (id: string) => void }) {
  return (
    <section aria-label="Market prices" className="mb-5 flex overflow-x-auto rounded-2xl border border-line bg-card shadow-sm">
      {markets.map((m) => (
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

function MarketCard({ m, range }: { m: Market; range: Range }) {
  const points = inRange(m, range.months);
  const oneDay = !range.months;
  // A day is measured from the previous close, not from where trading opened.
  const change = oneDay ? m.day_pct : (points[points.length - 1].value / points[0].value - 1) * 100;
  const stroke = change >= 0 ? "var(--up)" : "var(--down)";
  const { ticks, format } = axis(points.map((p) => p.date), range.months);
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
          {oneDay && points.length > 0 && <div className="small muted">{m.group === "India" ? "India" : "New York"} time</div>}
        </div>
      </div>
      <div style={{ width: "100%", height: 190 }}>
        {points.length === 0 ? (
          <p className="small muted grid h-full place-items-center">No prices within this day. Choose a longer range.</p>
        ) : (
        <ResponsiveContainer>
          <AreaChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id={`fill-${m.id}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={stroke} stopOpacity={0.3} />
                <stop offset="100%" stopColor={stroke} stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid stroke="var(--line)" strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="date" ticks={ticks} tickFormatter={format} minTickGap={12} tick={{ fill: "var(--muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
            <YAxis tickFormatter={(v: number) => v.toLocaleString(m.group === "India" ? "en-IN" : "en-US", { maximumFractionDigits: 2 })} width={58} domain={["auto", "auto"]} tick={{ fill: "var(--muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
            <Tooltip
              contentStyle={{ background: "var(--card)", border: "1px solid var(--line)", borderRadius: 12, boxShadow: "var(--shadow)" }}
              labelFormatter={(d) => (oneDay ? clock(String(d)) : show(String(d), { month: "short", day: "numeric", year: "numeric" }))}
              formatter={(v) => [price(m, Number(v)), m.name]}
            />
            {oneDay && <ReferenceLine y={m.prev_close} stroke="var(--muted)" strokeDasharray="2 4" ifOverflow="extendDomain" />}
            <Area type="linear" dataKey="value" stroke={stroke} strokeWidth={2} fill={`url(#fill-${m.id})`} isAnimationActive={false} />
          </AreaChart>
        </ResponsiveContainer>
        )}
      </div>
      <div className="num small mt-2 flex flex-wrap justify-between gap-x-4">
        <span>
          {range.label} <b className={tone(change)}>{pct(change, oneDay ? 2 : 1)}</b>
        </span>
        {oneDay && <span className="muted">Previous close {price(m, m.prev_close)}</span>}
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
  const [range, setRange] = useState<Range>(RANGES[0]);
  useEffect(() => {
    if (focus) document.getElementById(`market-${focus.id}`)?.scrollIntoView({ block: "start" });
  }, [focus]);
  return (
    <>
      <div className="topbar">
        <div className="small muted">Prices from your last refresh, not live. For information only; they aren&apos;t part of your totals.</div>
        <div className="tabs" style={{ marginBottom: 0 }}>
          {RANGES.map((r) => (
            <button key={r.label} aria-pressed={r === range} className={`tab ${r === range ? "active" : ""}`} onClick={() => setRange(r)}>
              {r.label}
            </button>
          ))}
        </div>
      </div>
      {["US", "India", "Commodities"].map((group) => {
        const list = markets.filter((m) => m.group === group);
        return (
          list.length > 0 && (
            <div key={group} className="mb-6">
              <h2>{group === "Commodities" ? "Gold and oil" : group}</h2>
              <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,380px),1fr))]">
                {list.map((m) => (
                  <MarketCard key={m.id} m={m} range={range} />
                ))}
              </div>
            </div>
          )
        );
      })}
      <p className="small muted">1D is the latest trading day, and its dotted line is the close before it. Gold and oil are futures prices in US dollars; their 1D charts end at the day&apos;s closing price, which can differ a little from the last trade. Changes compare closing prices, and the 52-week range uses closing prices too.</p>
    </>
  );
}
