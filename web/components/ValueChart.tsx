"use client";

import { Area, CartesianGrid, ComposedChart, Line, ReferenceDot, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { AXIS, PriceChart, Tip } from "@/components/PriceChart";
import { ChartPanel, type Picker } from "@/components/RangeButtons";
import { localZone, moneyBig, pct, signedMoney } from "@/lib/format";
import { dateAxis, type Point, showDate } from "@/lib/ranges";

const short = (v: number) => (Math.abs(v) >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : Math.abs(v) >= 1e4 ? `$${Math.round(v / 1e3)}k` : `$${Math.round(v).toLocaleString("en-US")}`);
/** Axis labels short enough to read, but in full when the values are so close that short ones would repeat. */
function amounts(values: number[]) {
  const [low, high] = [Math.min(...values), Math.max(...values)];
  const full = (high - low) / 4 < (high >= 1e6 ? 1e4 : 1e3) && high >= 1e4;
  return full ? { tick: (v: number) => moneyBig(v), tickWidth: 78 } : { tick: short, tickWidth: 56 };
}

const PERIOD = { "1D": "", "5D": "over the last 5 trading days", "1M": "over the past month", "6M": "over the past 6 months", YTD: "since the start of the year", "1Y": "over the past year", "5Y": "over the past 5 years" };

/** A tab without a full record of purchase dates. What was held in the past isn't known, so beyond a day this shows how
 * today's shares have performed, in percent: dollars would look like money that was never there. */
export function ValueChart({ points, total, title, proxy, day, covered, until, ...picker }: { points: Point[]; total: number; title: string; proxy?: string; day: { usd: number; pct: number | null }; covered?: number; until?: string } & Picker) {
  const { range } = picker;
  const first = points[0].value;
  const last = points[points.length - 1].value;
  const oneDay = range === "1D";
  const change = oneDay ? day.pct : first ? ((last - first) / first) * 100 : null;
  const up = oneDay ? day.usd >= 0 : last >= first;
  const shown = oneDay ? points : points.map((p) => ({ ...p, amount: p.value, value: (p.value / first - 1) * 100 }));
  return (
    <div className="card">
      <div className="topbar" style={{ marginBottom: 10 }}>
        <div className="max-w-[760px] flex-1 basis-[320px]">
          <h2 style={{ marginBottom: 2 }}>{oneDay ? title : `${title}: how today's shares have performed`}</h2>
          <div className="small muted">
            {oneDay
              ? `Each market's latest trading day, one after the other, in your local time (${localZone()}).`
              : `Price change of the shares you hold today ${range === "MAX" ? `since ${points[0].date.slice(0, 4)}` : PERIOD[range]}. This isn't your profit or your past balance: not all of these purchases have dates, so what you held back then isn't known.`}
            {!oneDay && covered != null && covered < 95 && ` About ${100 - covered}% of today's value has no prices that far back, so it's held at its first known price.`}
            {!oneDay && proxy ? ` Past values of funds without a public price are estimated from ${proxy}.` : ""}
          </div>
        </div>
        <div className="text-right">
          <div className="num text-lg font-bold">{moneyBig(total)}</div>
          <div className={`num text-sm font-semibold ${up ? "text-up" : "text-down"}`}>
            {oneDay ? `${signedMoney(day.usd)} (${pct(change)})` : pct(change, 1)} {range}
          </div>
        </div>
      </div>
      {oneDay ? (
        <PriceChart points={shown} up={up} name="Value" format={moneyBig} {...amounts(points.map((p) => p.value))} prevClose={first} until={until} {...picker} />
      ) : (
        <PriceChart points={shown} up={up} name="Today's shares" formatAmount={moneyBig} format={(v) => pct(v, 1)} tick={(v) => `${v.toLocaleString("en-US", { maximumFractionDigits: 2 })}%`} {...picker} />
      )}
    </div>
  );
}

export type BalancePoint = Point & { paid: number };

/** What a tab with a full record of purchase dates was really worth, next to what its shares had cost. */
export function BalanceChart({ points, title, proxy, sold = false, ...picker }: { points: BalancePoint[]; title: string; proxy?: string; sold?: boolean } & Picker) {
  const first = points[0];
  const last = points[points.length - 1];
  const added = last.paid - first.paid;
  const growth = last.value - first.value - added;
  const { ticks, format } = dateAxis(points.map((p) => p.date), picker.range);
  // Over a few days the cost line would squash the balance's own ups and downs into a flat line.
  const costLine = picker.range !== "5D";
  const { tick, tickWidth } = amounts(points.flatMap((p) => (costLine ? [p.value, p.paid] : [p.value])));
  const cost = sold ? "Cost" : "Paid in";
  const signed = (v: number) => `${v < 0 ? "-" : "+"}${moneyBig(Math.abs(v))}`;
  return (
    <div className="card">
      <div className="topbar" style={{ marginBottom: 10 }}>
        <div className="max-w-[760px] flex-1 basis-[320px]">
          <h2 style={{ marginBottom: 2 }}>{title}</h2>
          <div className="small muted">
            {sold
              ? "What everything you held was worth on each day, next to what it had cost, including everything you've sold since. The gap is the gain on what you held at that time."
              : "What the shares you held on each day were worth, next to what you had paid for them. The gap between the lines is your gain. Anything you sold completely is missing if it isn't in your trades."}
            {proxy ? ` Prices between contributions are estimated from ${proxy}.` : ""}
          </div>
          <div className="num small mt-2 flex flex-wrap gap-x-4 gap-y-1">
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-block h-0.5 w-4" style={{ background: "var(--accent)" }} /> Balance {moneyBig(last.value)}
            </span>
            <span className="inline-flex items-center gap-1.5">
              {costLine && <span className="inline-block w-4 border-t-2 border-dashed" style={{ borderColor: "var(--muted)" }} />} {cost} {moneyBig(last.paid)}
            </span>
          </div>
        </div>
        <div className="text-right">
          <div className="num text-lg font-bold">{moneyBig(last.value)}</div>
          {sold ? (
            // Buying with the money from a sale isn't adding any, so what was added can't be read from these lines.
            <div className={`num text-sm font-semibold ${last.value >= last.paid ? "text-up" : "text-down"}`}>{signed(last.value - last.paid)} on what you hold now</div>
          ) : (
            <>
              <div className="num text-sm font-semibold">
                {signed(added)} added, <span className={growth >= 0 ? "text-up" : "text-down"}>{signed(growth)} market</span>
              </div>
              <div className="small muted">since {showDate(first.date, { month: "short", year: "numeric", ...((picker.range === "1M" || picker.range === "5D") && { day: "numeric" }) })}</div>
            </>
          )}
        </div>
      </div>
      <ChartPanel height={280} {...picker}>
        <ResponsiveContainer>
          <ComposedChart data={points} margin={{ top: 8, right: 14, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id="balanceFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="var(--accent)" stopOpacity={0.28} />
                <stop offset="100%" stopColor="var(--accent)" stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid stroke="var(--line)" horizontal={false} />
            <XAxis dataKey="date" ticks={ticks} tickFormatter={format} minTickGap={12} {...AXIS} />
            <YAxis tickFormatter={tick} width={tickWidth} domain={["auto", "auto"]} {...AXIS} />
            <Tooltip
              content={({ active, label }) => {
                const p = active ? points.find((x) => x.date === label) : null;
                if (!p) return null;
                const gain = p.value - p.paid;
                return (
                  <Tip
                    date={p.date}
                    lines={[
                      { label: "Balance", value: moneyBig(p.value) },
                      { label: cost, value: moneyBig(p.paid) },
                      { label: "Gain", change: gain, value: `${pct(p.paid ? (gain / p.paid) * 100 : null)} (${signed(gain)})` },
                    ]}
                  />
                );
              }}
            />
            <Area type="linear" dataKey="value" name="Balance" stroke="var(--accent)" strokeWidth={2} fill="url(#balanceFill)" isAnimationActive={false} />
            {costLine && <Line type="stepAfter" dataKey="paid" name={cost} stroke="var(--muted)" strokeWidth={2} strokeDasharray="5 4" dot={false} isAnimationActive={false} />}
            <ReferenceDot x={last.date} y={last.value} r={5} fill="var(--accent)" stroke="var(--card)" strokeWidth={2} ifOverflow="visible" />
          </ComposedChart>
        </ResponsiveContainer>
      </ChartPanel>
    </div>
  );
}
