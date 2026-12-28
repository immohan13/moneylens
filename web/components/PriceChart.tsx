"use client";

import { type ReactNode, useId } from "react";
import { Area, Bar, CartesianGrid, Cell, ComposedChart, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChartPanel, type Picker } from "@/components/RangeButtons";
import { pct } from "@/lib/format";
import { dateAxis, type Point, showDate, showPoint, STEP, untilClose } from "@/lib/ranges";

export const AXIS = { tick: { fill: "var(--muted)", fontSize: 12 }, axisLine: false, tickLine: false } as const;
export const TOOLTIP = { background: "var(--card)", border: "1px solid var(--line)", borderRadius: 12, boxShadow: "var(--shadow)" };

/** The box shown while pointing at a chart: a date and a few lines. */
export function Tip({ date, zone, lines }: { date: string; zone?: string; lines: { label: string; value: ReactNode; change?: number }[] }) {
  return (
    <div className="num px-3 py-2 text-[13px]" style={TOOLTIP}>
      <div className="mb-1 font-semibold">{showPoint(date, zone)}</div>
      {lines.map((l) => (
        <div key={l.label} className="flex justify-between gap-4">
          <span className="text-muted">{l.label}</span>
          <span className={l.change == null || l.change === 0 ? "" : l.change > 0 ? "text-up" : "text-down"}>{l.value}</span>
        </div>
      ))}
    </div>
  );
}

/** One value over time: its area, the latest point, the previous close on 1D, and volume where there is any. */
export function PriceChart({ points, up, format, tick, tickWidth = 58, name = "Price", height = 260, prevClose, until, formatAmount, zone, ...picker }: { zone?: string; formatAmount?: (v: number) => string; points: Point[]; up: boolean; format: (v: number) => string; tick: (v: number) => string; tickWidth?: number; name?: string; height?: number; prevClose?: number; until?: string } & Picker) {
  const id = useId();
  const oneDay = picker.range === "1D";
  const rows = oneDay ? untilClose(points, until) : points;
  const last = points[points.length - 1];
  const color = up ? "var(--up)" : "var(--down)";
  const { ticks, format: label } = dateAxis(rows.map((p) => p.date), picker.range);
  const volume = points.some((p) => p.volume);
  const worth = (p: Point) => p.amount ?? p.value;
  const text = formatAmount ?? format;
  const lines = (date: string) => {
    const i = points.findIndex((p) => p.date === date);
    if (i < 0) return null; // later today
    const now = worth(points[i]);
    const changeFrom = (before: number, title: string) => {
      const d = now - before;
      return { label: title, change: d, value: `${pct(before ? (d / before) * 100 : null)} (${d < 0 ? "-" : "+"}${text(Math.abs(d))})` };
    };
    const step = STEP[picker.range];
    return [
      { label: name, value: text(now) },
      ...(step && i > 0 ? [changeFrom(worth(points[i - 1]), step)] : []),
      ...(oneDay ? [changeFrom(prevClose ?? worth(points[0]), "Since prev. close")] : i > 0 ? [changeFrom(worth(points[0]), `Since ${showDate(points[0].date, { month: "short", day: "numeric", ...((picker.range === "5Y" || picker.range === "MAX") && { year: "numeric" }) })}`)] : []),
      ...(points[i].volume ? [{ label: "Volume", value: points[i].volume!.toLocaleString("en-US") }] : []),
    ];
  };
  // The previous close is named above its line, or below when the price is in the way and there is room.
  const near = points.slice(-Math.ceil(points.length / 4)).map((p) => p.value);
  const low = Math.min(...points.map((p) => p.value), prevClose ?? Infinity);
  const room = (Math.max(...points.map((p) => p.value), prevClose ?? -Infinity) - low) * 0.12;
  const labelBelow = prevClose != null && rows.length === points.length && prevClose - low > room && near.some((v) => v > prevClose && v < prevClose + room);
  return (
    <ChartPanel height={height} {...picker}>
      <ResponsiveContainer>
        <ComposedChart data={rows} margin={{ top: 8, right: 14, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={0.3} />
              <stop offset="100%" stopColor={color} stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke="var(--line)" horizontal={false} />
          <XAxis dataKey="date" ticks={ticks} tickFormatter={label} minTickGap={12} {...AXIS} />
          <YAxis tickFormatter={tick} width={tickWidth} domain={["auto", "auto"]} {...AXIS} />
          {volume && <YAxis yAxisId="volume" hide domain={[0, (max: number) => max * 5]} />}
          <Tooltip
            content={({ active, label: date }) => {
              const found = active && date != null ? lines(String(date)) : null;
              return found && <Tip date={String(date)} zone={zone} lines={found} />;
            }}
          />
          {volume && (
            <Bar yAxisId="volume" dataKey="volume" name="Volume" isAnimationActive={false}>
              {rows.map((p, i) => (
                <Cell key={p.date} fill={(p.value ?? 0) >= (rows[i - 1]?.value ?? 0) ? "var(--up)" : "var(--down)"} fillOpacity={0.4} />
              ))}
            </Bar>
          )}
          {oneDay && prevClose != null && (
            <ReferenceLine y={prevClose} stroke="var(--muted)" strokeDasharray="2 5" ifOverflow="extendDomain" label={{ value: `Prev. close ${format(prevClose)}`, position: labelBelow ? "insideTopRight" : "insideBottomRight", fill: "var(--muted)", fontSize: 12, stroke: "var(--card)", strokeWidth: 4, style: { paintOrder: "stroke" } }} />
          )}
          <Area type="linear" dataKey="value" name={name} stroke={color} strokeWidth={2} fill={`url(#${id})`} isAnimationActive={false} />
          <ReferenceDot x={last.date} y={last.value} r={5} fill={color} stroke="var(--card)" strokeWidth={2} ifOverflow="visible" />
        </ComposedChart>
      </ResponsiveContainer>
    </ChartPanel>
  );
}
