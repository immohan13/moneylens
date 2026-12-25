"use client";

import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { moneyBig, monthStarts } from "@/lib/format";

export type Series = { key: string; label: string; color: string; note?: string; dashed?: boolean };

const short = (v: number) => (v === 0 ? "$0" : Math.abs(v) >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : Math.abs(v) >= 1e5 ? `$${Math.round(v / 1e3)}k` : `$${(v / 1e3).toFixed(1).replace(/\.0$/, "")}k`);
const day = (t: number, opts: Intl.DateTimeFormatOptions) => new Date(t).toLocaleDateString("en-US", opts);

/** Lines over real dates, with each line's latest value in the legend. */
export function TrendChart({ title, subtitle, points, series, today, fromZero = false }: { title: string; subtitle: string; points: ({ date: string } & Record<string, unknown>)[]; series: Series[]; today?: string; fromZero?: boolean }) {
  if (points.length < 2) return null;
  const time = (d: string) => new Date(`${d}T00:00:00`).getTime();
  const data = points.map((p) => ({ ...p, t: time(p.date) }));
  const current = points.filter((p) => !today || p.date <= today).at(-1) ?? points[0];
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
      <div style={{ width: "100%", height: 280 }}>
        <ResponsiveContainer>
          <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid stroke="var(--line)" strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="t" type="number" scale="time" domain={["dataMin", "dataMax"]} ticks={monthStarts(points.map((p) => p.date)).map(time)} tickFormatter={(t) => day(t, { month: "short", year: "2-digit" })} minTickGap={48} tick={{ fill: "var(--muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
            <YAxis tickFormatter={short} width={60} domain={[fromZero ? 0 : "auto", "auto"]} tick={{ fill: "var(--muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
            <Tooltip
              contentStyle={{ background: "var(--card)", border: "1px solid var(--line)", borderRadius: 12, boxShadow: "var(--shadow)" }}
              labelFormatter={(t) => day(Number(t), { month: "short", day: "numeric", year: "numeric" })}
              formatter={(v, name) => [moneyBig(Number(v)), name]}
            />
            {today && time(today) < data[data.length - 1].t && <ReferenceLine x={time(today)} stroke="var(--muted)" strokeDasharray="4 4" label={{ value: "Today", position: "insideTopLeft", fill: "var(--muted)", fontSize: 12 }} />}
            {series.map((s) => (
              <Line key={s.key} type="linear" dataKey={s.key} name={s.label} stroke={s.color} strokeWidth={2.5} strokeDasharray={s.dashed ? "6 4" : undefined} dot={false} activeDot={{ r: 4 }} isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
