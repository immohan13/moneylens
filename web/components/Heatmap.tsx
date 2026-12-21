"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { moneyBig, pct } from "@/lib/format";

export type HeatItem = { id: string; label: string; value: number; day: number | null; total: number | null; oneYear: number | null };

type Metric = "day" | "total" | "oneYear";
const METRICS: { key: Metric; label: string; cap: number }[] = [
  { key: "day", label: "Today", cap: 4 },
  { key: "total", label: "Total gain", cap: 50 },
  { key: "oneYear", label: "1Y", cap: 50 },
];

type Rect = { x: number; y: number; w: number; h: number };

/** Squarified treemap (Bruls et al.): keeps tiles close to square so labels stay readable. */
function squarify(values: number[], box: Rect): Rect[] {
  const total = values.reduce((a, v) => a + v, 0);
  if (!total) return values.map(() => ({ x: 0, y: 0, w: 0, h: 0 }));
  const areas = values.map((v) => (v / total) * box.w * box.h);
  const out: Rect[] = [];
  let { x, y, w, h } = box;
  const worst = (row: number[], side: number) => {
    const s = row.reduce((a, v) => a + v, 0);
    return Math.max(...row.map((r) => Math.max((side * side * r) / (s * s), (s * s) / (side * side * r))));
  };
  const place = (row: number[]) => {
    const s = row.reduce((a, v) => a + v, 0);
    if (w >= h) {
      const cw = s / h;
      let cy = y;
      for (const a of row) {
        out.push({ x, y: cy, w: cw, h: a / cw });
        cy += a / cw;
      }
      x += cw;
      w -= cw;
    } else {
      const rh = s / w;
      let cx = x;
      for (const a of row) {
        out.push({ x: cx, y, w: a / rh, h: rh });
        cx += a / rh;
      }
      y += rh;
      h -= rh;
    }
  };
  let row: number[] = [];
  for (let i = 0; i < areas.length; ) {
    const side = Math.min(w, h);
    const next = [...row, areas[i]];
    if (!row.length || worst(next, side) <= worst(row, side)) {
      row = next;
      i++;
    } else {
      place(row);
      row = [];
    }
  }
  if (row.length) place(row);
  return out;
}

const W = 1000;
const H = 520;

export function Heatmap({ items }: { items: HeatItem[] }) {
  const router = useRouter();
  const [metric, setMetric] = useState<Metric>("day");
  const cap = METRICS.find((m) => m.key === metric)!.cap;
  const list = items.filter((i) => i.value > 0).sort((a, b) => b.value - a.value);
  const rects = squarify(
    list.map((i) => i.value),
    { x: 0, y: 0, w: W, h: H },
  );

  const color = (v: number | null) => {
    if (v == null) return "var(--line)";
    const t = Math.min(1, Math.abs(v) / cap);
    const strength = Math.round(18 + 72 * t);
    return `color-mix(in srgb, ${v >= 0 ? "var(--up)" : "var(--down)"} ${strength}%, var(--card))`;
  };

  return (
    <div className="card">
      <div className="topbar">
        <h2>Heatmap</h2>
        <div className="tabs" style={{ marginBottom: 0, borderBottom: 0 }}>
          {METRICS.map((m) => (
            <button key={m.key} className={`tab ${metric === m.key ? "active" : ""}`} onClick={() => setMetric(m.key)}>
              {m.label}
            </button>
          ))}
        </div>
      </div>
      <div className="heatmap" style={{ aspectRatio: `${W} / ${H}` }}>
        {list.map((item, i) => {
          const r = rects[i];
          const v = item[metric];
          const area = (r.w * r.h) / (W * H);
          const size = area > 0.04 ? "lg" : area > 0.012 ? "md" : area > 0.004 ? "sm" : "xs";
          const strong = v != null && Math.abs(v) / cap > 0.55;
          return (
            <button
              key={item.id}
              className={`heat-tile ${size} ${strong ? "strong" : ""}`}
              style={{ left: `${(r.x / W) * 100}%`, top: `${(r.y / H) * 100}%`, width: `${(r.w / W) * 100}%`, height: `${(r.h / H) * 100}%`, background: color(v) }}
              title={`${item.label}: ${v == null ? "n/a" : pct(v, 2)} · ${moneyBig(item.value)}`}
              onClick={() => router.push(`/company/?id=${encodeURIComponent(item.id)}`)}
            >
              <span className="heat-sym">{item.label}</span>
              {size !== "xs" && <span className="heat-pct">{v == null ? "—" : pct(v, metric === "day" ? 2 : 1)}</span>}
            </button>
          );
        })}
      </div>
      <div className="heat-legend small muted">
        <span>Tile size = position value</span>
        <span className="heat-scale">
          <span>−{cap}%</span>
          <span className="heat-bar" />
          <span>+{cap}%</span>
        </span>
      </div>
    </div>
  );
}
