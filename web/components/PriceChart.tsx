"use client";

import { useId } from "react";
import { Area, Bar, CartesianGrid, Cell, ComposedChart, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChartPanel, type Picker } from "@/components/RangeButtons";
import { dateAxis, type Point, showPoint, untilClose } from "@/lib/ranges";

export const AXIS = { tick: { fill: "var(--muted)", fontSize: 12 }, axisLine: false, tickLine: false } as const;
export const TOOLTIP = { background: "var(--card)", border: "1px solid var(--line)", borderRadius: 12, boxShadow: "var(--shadow)" };

/** One value over time: its area, the latest point, the previous close on 1D, and volume where there is any. */
export function PriceChart({ points, up, format, tick, tickWidth = 58, name = "Price", height = 260, prevClose, until, ...picker }: { points: Point[]; up: boolean; format: (v: number) => string; tick: (v: number) => string; tickWidth?: number; name?: string; height?: number; prevClose?: number; until?: string } & Picker) {
  const id = useId();
  const oneDay = picker.range === "1D";
  const rows = oneDay ? untilClose(points, until) : points;
  const last = points[points.length - 1];
  const color = up ? "var(--up)" : "var(--down)";
  const { ticks, format: label } = dateAxis(rows.map((p) => p.date), picker.range);
  const volume = points.some((p) => p.volume);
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
            contentStyle={TOOLTIP}
            labelFormatter={(d) => showPoint(String(d))}
            formatter={(v, key) => (key === "Volume" ? [Number(v).toLocaleString("en-US"), key] : [format(Number(v)), key])}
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
