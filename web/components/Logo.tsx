/** Money Lens mark: a magnifying glass over a rising chart. Keep in sync with app/icon.svg (the browser tab icon). */
export function Logo({ size = 44 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" aria-hidden="true" className="shrink-0 rounded-xl ring-1 ring-white/30">
      <defs>
        <linearGradient id="ml-bg" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#4338ca" />
          <stop offset="1" stopColor="#c026d3" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="15" fill="url(#ml-bg)" />
      <path d="M41 41 L52 52" stroke="#fff" strokeWidth="7" strokeLinecap="round" />
      <circle cx="28" cy="28" r="18" fill="#fff" />
      <path d="M17 34 L24 27 L29 31 L39 20" fill="none" stroke="#059669" strokeWidth="4.5" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M32 19.5 H39.5 V27" fill="none" stroke="#059669" strokeWidth="4.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
