const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 });
const usd0 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });

export const money = (v: number | null | undefined, currency: "USD" | "INR" = "USD") =>
  v == null ? "—" : currency === "INR" ? inr.format(v) : usd.format(v);

export const moneyBig = (v: number | null | undefined) => (v == null ? "—" : usd0.format(v));

const inr0 = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
export const inrBig = (v: number) => inr0.format(v);

/** Indian-style magnitude, e.g. "10.92 crore" or "36.69 lakh". */
export const inrWords = (v: number) => {
  const a = Math.abs(v);
  return a >= 1e7 ? `${(v / 1e7).toFixed(2)} crore` : a >= 1e5 ? `${(v / 1e5).toFixed(2)} lakh` : "";
};

export const signedMoney = (v: number | null | undefined) => (v == null ? "—" : `${v >= 0 ? "+" : "-"}${usd.format(Math.abs(v))}`);

export const pct = (v: number | null | undefined, digits = 2) => (v == null ? "—" : `${v >= 0 ? "+" : ""}${v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })}%`);

export const qty = (v: number) => v.toLocaleString("en-US", { maximumFractionDigits: 4 });

export const tone = (v: number | null | undefined) => (v == null || v === 0 ? "" : v > 0 ? "up" : "down");

/** Annualized return cell: XIRR when held ≥1 year; plain return for shorter holdings (annualizing weeks is noise). */
export function ReturnCell({ r, gainPct }: { r: { xirr_pct: number | null; holding_days: number | null; xirr_approx: boolean } | undefined; gainPct?: number | null }) {
  if (!r || r.xirr_pct == null) {
    return (
      <span className="muted" title="Needs purchase dates: add a first_buy column (YYYY-MM-DD) in holdings.csv or a transactions export">
        —
      </span>
    );
  }
  const short = (r.holding_days ?? 0) < 365;
  const v = short && gainPct != null ? gainPct : r.xirr_pct;
  const title = short
    ? `Held ${r.holding_days} days: showing total return, not annualized (XIRR would be ${r.xirr_pct.toFixed(1)}%/yr)`
    : `XIRR ${r.xirr_pct.toFixed(2)}%/yr over ${r.holding_days} days${r.xirr_approx ? "; some purchase dates estimated" : ""}`;
  return (
    <span className={tone(v)} title={title}>
      {pct(v, 1)}
      {r.xirr_approx && !short ? "≈" : ""}
      {short && <span className="muted small"> &lt;1y</span>}
    </span>
  );
}

/** Only allow http(s) links from external feeds (blocks javascript:, data:, etc.). */
export const safeUrl = (u: string | null | undefined): string | undefined => {
  if (!u) return undefined;
  try {
    const p = new URL(u);
    return p.protocol === "https:" || p.protocol === "http:" ? p.href : undefined;
  } catch {
    return undefined;
  }
};

/** Wraps signed percentages / dollar changes in free text with up/down coloring. */
export function colorizeChanges(text: string) {
  const parts = text.split(/((?<=^|[\s(])[+\-−]\$?\d[\d,]*(?:\.\d+)?%?)/g);
  return parts.map((p, i) => {
    if (i % 2 === 0) return p;
    const cls = p.startsWith("+") ? "up" : "down";
    return (
      <span key={i} className={cls}>
        {p}
      </span>
    );
  });
}

export const ago = (iso: string | null | undefined) => {
  if (!iso) return "";
  const ms = Date.now() - new Date(iso).getTime();
  if (Number.isNaN(ms)) return iso.slice(0, 10);
  const h = Math.round(ms / 3.6e6);
  if (h < 1) return "just now";
  if (h < 48) return `${h}h ago`;
  const d = Math.round(h / 24);
  return d < 60 ? `${d}d ago` : new Date(iso).toLocaleDateString();
};

/** Short name of this computer's time zone, e.g. "PT". */
export const localZone = () => new Intl.DateTimeFormat("en-US", { timeZoneName: "shortGeneric" }).formatToParts().find((p) => p.type === "timeZoneName")?.value ?? "";

/** When something was updated: "1:05 PM PT" today, otherwise with its day. */
export const updatedAt = (iso: string) => {
  const d = new Date(iso);
  const time = `${d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })} ${localZone()}`.trim();
  const daysAgo = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 864e5);
  if (daysAgo === 0) return time;
  return `${daysAgo === 1 ? "yesterday" : d.toLocaleDateString("en-US", { month: "short", day: "numeric" })}, ${time}`;
};

/** The first date of each new month, so a chart's axis names every month once. The month the data starts in is left out. */
export const monthStarts = (dates: string[]) => dates.filter((d, i) => i > 0 && d.slice(0, 7) !== dates[i - 1].slice(0, 7));
