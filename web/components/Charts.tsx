export function Sparkline({ data, width = 110, height = 32 }: { data: number[]; width?: number; height?: number }) {
  if (!data || data.length < 2) return <svg width={width} height={height} />;
  const min = Math.min(...data);
  const max = Math.max(...data);
  const span = max - min || 1;
  const pts = data.map((v, i) => `${((i / (data.length - 1)) * width).toFixed(1)},${(height - 2 - ((v - min) / span) * (height - 4)).toFixed(1)}`);
  const up = data[data.length - 1] >= data[0];
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden>
      <polyline points={pts.join(" ")} fill="none" stroke={up ? "var(--up)" : "var(--down)"} strokeWidth="1.5" />
    </svg>
  );
}

export function RangeBar({ low, high, value }: { low?: number; high?: number; value?: number | null }) {
  if (low == null || high == null || value == null || high <= low) return null;
  const pos = Math.min(100, Math.max(0, ((value - low) / (high - low)) * 100));
  return (
    <div className="range-track" title={`${pos.toFixed(0)}% of 52-week range`}>
      <div className="range-dot" style={{ left: `${pos}%` }} />
    </div>
  );
}
