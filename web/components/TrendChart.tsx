"use client";

import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useState } from "react";
import { AXIS, TOOLTIP } from "@/components/PriceChart";
import { ChartPanel } from "@/components/RangeButtons";
import { moneyBig } from "@/lib/format";
import { asDate, dateAxis, RANGES, type RangeLabel, since, startOf } from "@/lib/ranges";

export type Series = { key: string; label: string; color: string; note?: string; dashed?: boolean };

const short = (v: number) => (v === 0 ? "$0" : Math.abs(v) >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : Math.abs(v) >= 1e5 ? `$${Math.round(v / 1e3)}k` : `$${(v / 1e3).toFixed(1).replace(/\.0$/, "")}k`);
const day = (t: number, opts: Intl.DateTimeFormatOptions) => new Date(t).toLocaleDateString("en-US", opts);

/** Lines over real dates, with each line's latest value in the legend. */
export function TrendChart({ title, subtitle, points, series, today, fromZero = false }: { title: string; subtitle: string; points: ({ date: string } & Record<string, unknown>)[]; series: Series[]; today?: string; fromZero?: boolean }) {
  const [chosen, setChosen] = useState<RangeLabel>("MAX");
  if (points.length < 2) return null;
  // Points are about a month apart, so only periods of 6 months or more that don't reach back before the first one.
  const past = points.filter((p) => !today || p.date <= today);
  const ranges = RANGES.slice(RANGES.indexOf("6M")).filter((r) => {
    const start = past.length ? startOf(r, past[past.length - 1].date) : null;
    return r === "MAX" || (start && asDate(past[0].date) < start && since(past, r).length > 3);
  });
  const range = ranges.includes(chosen) ? chosen : "MAX";
  const time = (d: string) => new Date(`${d}T00:00:00`).getTime();
  const shown = range === "MAX" ? points : since(past, range);
  const data = shown.map((p) => ({ ...p, t: time(p.date) }));
  const { ticks, format } = dateAxis(shown.map((p) => p.date), range);
  const labels = new Map(ticks.map((d) => [time(d), format(d)]));
  const current = past.at(-1) ?? points[0];
  return (
    <div className="card">
      <h2 style={{ marginBottom: 2 }}>{title}</h2>
      <div className="small muted">{subtitle}</div>
      <ul className="num my-3 flex list-none flex-wrap gap-x-6 gap-y-2 p-0">
        {series.map((s) => (
          <li key={s.key} className="flex items-center gap-2 text-sm">
            <span className="h-1 w-5 rounded-full" style={{ background: s.color }} />
            <span>
              {s.label} <b>{moneyBig(current[s.key] as number)}</b>
              {s.note && <span className="text-muted"> {s.note}</span>}
            </span>
          </li>
        ))}
      </ul>
      <ChartPanel height={300} range={range} ranges={ranges} onRange={setChosen}>
        <ResponsiveContainer>
          <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid stroke="var(--line)" horizontal={false} />
            <XAxis dataKey="t" type="number" scale="time" domain={["dataMin", "dataMax"]} ticks={ticks.map(time)} tickFormatter={(t) => labels.get(t) ?? ""} minTickGap={24} {...AXIS} />
            <YAxis tickFormatter={short} width={60} domain={[fromZero ? 0 : "auto", "auto"]} {...AXIS} />
            <Tooltip
              contentStyle={TOOLTIP}
              labelFormatter={(t) => day(Number(t), { month: "short", day: "numeric", year: "numeric" })}
              formatter={(v, name) => [moneyBig(Number(v)), name]}
            />
            {today && time(today) < data[data.length - 1].t && <ReferenceLine x={time(today)} stroke="var(--muted)" strokeDasharray="4 4" label={{ value: "Today", position: "insideTopLeft", fill: "var(--muted)", fontSize: 12 }} />}
            {series.map((s) => (
              <Line key={s.key} type="linear" dataKey={s.key} name={s.label} stroke={s.color} strokeWidth={2.5} strokeDasharray={s.dashed ? "6 4" : undefined} dot={false} activeDot={{ r: 4 }} isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </ChartPanel>
    </div>
  );
}
