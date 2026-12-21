"use client";

import { useState } from "react";
import type { Return } from "@/lib/data";
import { moneyBig, pct, ReturnCell, tone } from "@/lib/format";

export type Slice = { label: string; value: number; ret?: Return; gainPct?: number | null };

const COLORS = ["#6366f1", "#ec4899", "#14b8a6", "#f59e0b", "#8b5cf6", "#0ea5e9", "#f43f5e", "#10b981", "#f97316", "#06b6d4", "#84cc16", "#d946ef", "#cbd5e1"];

function arc(cx: number, cy: number, r: number, a0: number, a1: number) {
  const p = (a: number) => [cx + r * Math.sin(a), cy - r * Math.cos(a)];
  const [x0, y0] = p(a0);
  const [x1, y1] = p(a1);
  return `M ${x0} ${y0} A ${r} ${r} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${x1} ${y1}`;
}

export function Donut({ slices, size = 220, showReturns = false }: { slices: Slice[]; size?: number; showReturns?: boolean }) {
  const [hover, setHover] = useState<number | null>(null);
  const total = slices.reduce((a, s) => a + s.value, 0);
  if (!total) return null;
  const r = size / 2 - 18;
  const c = size / 2;
  let a = 0;
  const arcs = slices.map((s, i) => {
    const a0 = a;
    a += (s.value / total) * Math.PI * 2;
    // A single 100% slice can't be drawn as one arc; split it.
    const d = s.value === total ? `${arc(c, c, r, 0, Math.PI)} ${arc(c, c, r, Math.PI, Math.PI * 2 - 1e-6)}` : arc(c, c, r, a0, a - 1e-6);
    return { ...s, d, color: COLORS[i % COLORS.length], pct: (s.value / total) * 100 };
  });
  const focus = hover != null ? arcs[hover] : null;
  return (
    <div className="donut">
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label="Allocation chart">
        {arcs.map((s, i) => (
          <path key={s.label} d={s.d} fill="none" stroke={s.color} strokeWidth={hover === i ? 34 : 28} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <title>{`${s.label}: ${s.pct.toFixed(1)}% (${moneyBig(s.value)})`}</title>
          </path>
        ))}
        <text x={c} y={c - 4} textAnchor="middle" className="donut-big">{focus ? `${focus.pct.toFixed(1)}%` : moneyBig(total)}</text>
        <text x={c} y={c + 16} textAnchor="middle" className="donut-small">{focus ? focus.label : "total"}</text>
      </svg>
      <ul className={`legend ${showReturns ? "with-ret" : ""}`}>
        {showReturns && (
          <li className="legend-head muted small">
            <span className="swatch" style={{ background: "transparent" }} />
            <span className="legend-label" />
            <span className="legend-pct">Alloc</span>
            <span className="legend-val">Value</span>
            <span className="legend-ret">1Y</span>
            <span className="legend-ret">XIRR</span>
          </li>
        )}
        {arcs.map((s, i) => (
          <li key={s.label} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} className={hover === i ? "active" : ""}>
            <span className="swatch" style={{ background: s.color }} />
            <span className="legend-label">{s.label}</span>
            <span className="legend-pct">{s.pct.toFixed(1)}%</span>
            <span className="legend-val muted">{moneyBig(s.value)}</span>
            {showReturns && (
              <span
                className={`legend-ret ${tone(s.ret?.change_1y_pct)}`}
                title={
                  s.ret?.change_1y_proxy
                    ? `Estimated from ${s.ret.change_1y_proxy} (fund has no public price history)`
                    : s.ret?.change_1y_coverage != null && s.ret.change_1y_coverage < 100
                      ? `Covers ${s.ret.change_1y_coverage}% of value; holdings listed <1 year (or without price history) excluded`
                      : undefined
                }
              >
                {s.ret?.change_1y_pct == null ? <span className="muted">—</span> : pct(s.ret.change_1y_pct, 1)}
                {s.ret?.change_1y_pct != null && (s.ret.change_1y_proxy || (s.ret.change_1y_coverage ?? 100) < 100) ? "≈" : ""}
              </span>
            )}
            {showReturns && (
              <span className="legend-ret">
                <ReturnCell r={s.ret} gainPct={s.gainPct} />
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
