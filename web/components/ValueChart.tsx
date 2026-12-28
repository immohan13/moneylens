"use client";

import { Area, AreaChart, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { RangeButtons } from "@/components/RangeButtons";
import { money, moneyBig, pct, signedMoney } from "@/lib/format";
import { dateAxis, monthsOf, type RangeLabel, RANGES, showDate } from "@/lib/ranges";

export type Point = { date: string; value: number };
type Picker = { range: RangeLabel; ranges: RangeLabel[]; onRange: (r: RangeLabel) => void };

const short = (v: number) => (Math.abs(v) >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : Math.abs(v) >= 1e4 ? `$${Math.round(v / 1e3)}k` : `$${Math.round(v).toLocaleString("en-US")}`);
/** Axis labels short enough to read, but in full when the values are so close that short ones would repeat. */
function amounts(points: Point[]) {
  const values = points.map((p) => p.value);
  const [low, high] = [Math.min(...values), Math.max(...values)];
  const full = (high - low) / 4 < (high >= 1e6 ? 1e4 : 1e3) && high >= 1e4;
  return full ? { tickFormatter: (v: number) => moneyBig(v), width: 78 } : { tickFormatter: short, width: 56 };
}
const clock = (d: string) => new Date(d).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }).replace(":00", "");
const fullDate = (d: string) =>
  d.includes("T") ? `${showDate(d, { weekday: "short", month: "short", day: "numeric" })}, ${clock(d)}` : showDate(d, { month: "short", day: "numeric", year: "numeric" });

/** The periods that have a chart, in button order. */
export const available = (charts: Partial<Record<RangeLabel, Point[]>>) => RANGES.map((r) => r.label).filter((l) => (charts[l]?.length ?? 0) > (l === "1D" ? 2 : 3));

export function ValueChart({ points, title, proxy, day, covered, range, ranges, onRange }: { points: Point[]; title: string; proxy?: string; day: { usd: number; pct: number | null }; covered?: number } & Picker) {
  const first = points[0].value;
  const last = points[points.length - 1].value;
  const oneDay = range === "1D";
  const change = oneDay ? day.pct : first ? ((last - first) / first) * 100 : null;
  const up = oneDay ? day.usd >= 0 : last >= first;
  const stroke = up ? "var(--up)" : "var(--down)";
  const { ticks, format } = dateAxis(points.map((p) => p.date), monthsOf(range), clock);
  const period = { "1D": "", "1M": "over the past month", "6M": "over the past 6 months", "1Y": "over the past year", "5Y": "over the past 5 years", Max: `since ${points[0].date.slice(0, 4)}` }[range];
  return (
    <div className="card">
      <div className="topbar" style={{ marginBottom: 6 }}>
        <div className="max-w-[760px] flex-1 basis-[320px]">
          <h2 style={{ marginBottom: 2 }}>{title}</h2>
          <div className="small muted">
            {oneDay
              ? "Each market's latest trading day, one after the other, in your local time. The dotted line is the close before it."
              : `What the shares you hold today were worth ${period}. This isn't your profit: it ignores when you bought and anything you sold.`}
            {!oneDay && covered != null && covered < 95 && ` About ${100 - covered}% of today's value has no prices that far back, so it's held at its first known price.`}
            {!oneDay && proxy ? ` Past values of funds without a public price are estimated from ${proxy}.` : ""}
          </div>
        </div>
        <div className="text-right">
          <div className="num text-lg font-bold">{moneyBig(last)}</div>
          <div className={`num text-sm font-semibold ${up ? "text-up" : "text-down"}`}>
            {oneDay ? `${signedMoney(day.usd)} (${pct(change)})` : pct(change, 1)} {range}
          </div>
        </div>
      </div>
      <RangeButtons ranges={ranges} value={range} onChange={onRange} />
      <div style={{ width: "100%", height: 240 }}>
        <ResponsiveContainer>
          <AreaChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id="valueFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={stroke} stopOpacity={0.35} />
                <stop offset="100%" stopColor={stroke} stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid stroke="var(--line)" strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="date" ticks={ticks} tickFormatter={format} minTickGap={12} tick={{ fill: "var(--muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
            <YAxis {...amounts(points)} domain={["auto", "auto"]} tick={{ fill: "var(--muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
            <Tooltip
              contentStyle={{ background: "var(--card)", border: "1px solid var(--line)", borderRadius: 12, boxShadow: "var(--shadow)" }}
              labelFormatter={(d) => fullDate(String(d))}
              formatter={(v) => [moneyBig(Number(v)), "Value"]}
            />
            {oneDay && <ReferenceLine y={first} stroke="var(--muted)" strokeDasharray="2 4" />}
            <Area type={oneDay ? "linear" : "monotone"} dataKey="value" stroke={stroke} strokeWidth={2.5} fill="url(#valueFill)" isAnimationActive={false} />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export type BalancePoint = Point & { paid: number };

/** Account balance next to the money paid in, for 401k/529-style accounts; the gap between the lines is growth. */
export function BalanceChart({ points, title, proxy, range, ranges, onRange }: { points: BalancePoint[]; title: string; proxy?: string } & Picker) {
  const first = points[0];
  const last = points[points.length - 1];
  const added = last.paid - first.paid;
  const growth = last.value - first.value - added;
  const { ticks, format } = dateAxis(points.map((p) => p.date), monthsOf(range), clock);
  const signed = (v: number) => `${v < 0 ? "-" : "+"}${moneyBig(Math.abs(v))}`;
  return (
    <div className="card">
      <div className="topbar" style={{ marginBottom: 6 }}>
        <div>
          <h2 style={{ marginBottom: 2 }}>{title}</h2>
          <div className="small muted">
            What the account was worth, including contributions. The gap between the lines is your gain.
            {proxy ? ` Prices between contributions are estimated from ${proxy}.` : ""}
          </div>
          <div className="num small mt-2 flex flex-wrap gap-x-4 gap-y-1">
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-block h-0.5 w-4" style={{ background: "var(--accent)" }} /> Balance {moneyBig(last.value)}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-block w-4 border-t-2 border-dashed" style={{ borderColor: "var(--muted)" }} /> Paid in {moneyBig(last.paid)}
            </span>
          </div>
        </div>
        <div className="text-right">
          <div className="num text-lg font-bold">{moneyBig(last.value)}</div>
          <div className="num text-sm font-semibold">
            {signed(added)} added, <span className={growth >= 0 ? "text-up" : "text-down"}>{signed(growth)} market</span>
          </div>
          <div className="small muted">since {showDate(first.date, { month: "short", year: "numeric", ...(range === "1M" && { day: "numeric" }) })}</div>
        </div>
      </div>
      <RangeButtons ranges={ranges} value={range} onChange={onRange} />
      <div style={{ width: "100%", height: 260 }}>
        <ResponsiveContainer>
          <ComposedChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id="balanceFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="var(--accent)" stopOpacity={0.28} />
                <stop offset="100%" stopColor="var(--accent)" stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid stroke="var(--line)" strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="date" ticks={ticks} tickFormatter={format} minTickGap={12} tick={{ fill: "var(--muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
            <YAxis {...amounts(points)} domain={["auto", "auto"]} tick={{ fill: "var(--muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
            <Tooltip
              contentStyle={{ background: "var(--card)", border: "1px solid var(--line)", borderRadius: 12, boxShadow: "var(--shadow)" }}
              labelFormatter={(d) => fullDate(String(d))}
              formatter={(v, name) => [money(Number(v)), name]}
            />
            <Area type="monotone" dataKey="value" name="Balance" stroke="var(--accent)" strokeWidth={2.5} fill="url(#balanceFill)" isAnimationActive={false} />
            <Line type="stepAfter" dataKey="paid" name="Paid in" stroke="var(--muted)" strokeWidth={2} strokeDasharray="5 4" dot={false} isAnimationActive={false} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
