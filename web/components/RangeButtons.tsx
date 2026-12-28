import type { RangeLabel } from "@/lib/ranges";

export function RangeButtons({ ranges, value, onChange }: { ranges: readonly RangeLabel[]; value: RangeLabel; onChange: (r: RangeLabel) => void }) {
  return (
    <div className="tabs" role="group" aria-label="Chart period" style={{ marginBottom: 0 }}>
      {ranges.map((r) => (
        <button key={r} aria-pressed={r === value} className={`tab ${r === value ? "active" : ""}`} onClick={() => onChange(r)}>
          {r}
        </button>
      ))}
    </div>
  );
}
