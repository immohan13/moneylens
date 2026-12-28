import type { ReactNode } from "react";
import type { RangeLabel } from "@/lib/ranges";

export type Picker = { range: RangeLabel; ranges: readonly RangeLabel[]; onRange: (r: RangeLabel) => void };

export function RangeButtons({ range, ranges, onRange, label = "Chart period" }: Picker & { label?: string }) {
  return (
    <div className="range-row" role="group" aria-label={label}>
      {ranges.map((r) => (
        <button key={r} aria-pressed={r === range} className="range-btn" onClick={() => onRange(r)}>
          {r}
        </button>
      ))}
    </div>
  );
}

/** A chart with its period buttons underneath. */
export function ChartPanel({ height, children, ...picker }: Picker & { height: number; children: ReactNode }) {
  return (
    <div className="chart-panel">
      <div style={{ width: "100%", height, padding: "10px 6px 4px 2px" }}>{children}</div>
      <RangeButtons {...picker} />
    </div>
  );
}
