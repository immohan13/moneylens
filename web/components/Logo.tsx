/** Money Lens mark: a magnifying glass over a rising chart. Keep in sync with app/icon.svg (the browser tab icon). */
export function Logo({ size = 44 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" aria-hidden="true" className="shrink-0">
      <defs>
        <linearGradient id="ml-lens" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#0284c7" />
          <stop offset="1" stopColor="#0f766e" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="15" fill="#fff" />
      <path d="M42 42 L53 53" stroke="#0c4a6e" strokeWidth="7.5" strokeLinecap="round" />
      <circle cx="28" cy="28" r="20" fill="url(#ml-lens)" />
      <path d="M16 35 L24 27 L29.5 31.5 L40 20" fill="none" stroke="#fff" strokeWidth="4.5" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M32 19.5 H40.5 V28" fill="none" stroke="#fff" strokeWidth="4.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
