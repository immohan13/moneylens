"use client";

import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { moneyBig, pct } from "@/lib/format";

export type Point = { date: string; value: number };

const short = (v: number) => (Math.abs(v) >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : Math.abs(v) >= 1e4 ? `$${Math.round(v / 1e3)}k` : `$${Math.round(v).toLocaleString("en-US")}`);
const month = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("en-US", { month: "short" });

export function ValueChart({ points, title, proxy }: { points: Point[]; title: string; proxy?: string }) {
  if (points.length < 4) return null;
  const first = points[0].value;
  const last = points[points.length - 1].value;
  const change = first ? ((last - first) / first) * 100 : null;
  const up = last >= first;
  const stroke = up ? "var(--up)" : "var(--down)";
  return (
    <div className="card">
      <div className="topbar" style={{ marginBottom: 6 }}>
        <div>
          <h2 style={{ marginBottom: 2 }}>{title}</h2>
          <div className="small muted">What the shares you hold today were worth over the past year. This isn&apos;t your profit: it ignores when you bought and anything you sold.{proxy ? ` Past values of funds without a public price are estimated from ${proxy}.` : ""}</div>
        </div>
        <div className="text-right">
          <div className="text-lg font-bold">{moneyBig(last)}</div>
          <div className={`text-sm font-semibold ${up ? "text-up" : "text-down"}`}>{pct(change, 1)} 1Y</div>
        </div>
      </div>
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
            <XAxis dataKey="date" tickFormatter={month} minTickGap={40} tick={{ fill: "var(--muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
            <YAxis tickFormatter={short} width={56} domain={["auto", "auto"]} tick={{ fill: "var(--muted)", fontSize: 12 }} axisLine={false} tickLine={false} />
            <Tooltip
              contentStyle={{ background: "var(--card)", border: "1px solid var(--line)", borderRadius: 12, boxShadow: "var(--shadow)" }}
              labelFormatter={(d) => new Date(`${d}T00:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })}
              formatter={(v) => [moneyBig(Number(v)), "Value"]}
            />
            <Area type="monotone" dataKey="value" stroke={stroke} strokeWidth={2.5} fill="url(#valueFill)" />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
