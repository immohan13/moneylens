import type { PriceHistory } from "@/lib/data";
import { localZone, monthStarts } from "@/lib/format";

export const RANGES = ["1D", "5D", "1M", "6M", "YTD", "1Y", "5Y", "MAX"] as const;
export type RangeLabel = (typeof RANGES)[number];
/** `amount` is the money behind a `value` that is drawn in percent. */
export type Point = { date: string; value: number; volume?: number; amount?: number };
export type Charts<T = Point> = Partial<Record<RangeLabel, T[]>>;

const MONTHS: Partial<Record<RangeLabel, number>> = { "1M": 1, "6M": 6, "1Y": 12, "5Y": 60 };

/** Reads a date, a time with a zone ("...Z"), or an exchange's own time without one. */
export const asDate = (d: string) => new Date(d.includes("T") ? d : `${d}T00:00:00`);
export const showDate = (d: string, opts: Intl.DateTimeFormatOptions) => asDate(d).toLocaleDateString("en-US", opts);
export const showTime = (d: string) => new Date(d).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }).replace(":00", "");
/** A point's date, or its time with the zone it's in: `zone` for an exchange's own time, otherwise this computer's. */
export const showPoint = (d: string, zone?: string) =>
  d.includes("T") ? `${showDate(d, { weekday: "short", month: "short", day: "numeric" })}, ${showTime(d)} ${d.endsWith("Z") ? localZone() : (zone ?? "")}`.trim() : showDate(d, { month: "short", day: "numeric", year: "numeric" });

/** The day a period is measured from. */
export function startOf(range: RangeLabel, last: string): Date | null {
  const end = asDate(last);
  if (range === "YTD") return new Date(end.getFullYear() - 1, 11, 31);
  const months = MONTHS[range];
  if (!months) return null;
  const start = new Date(end);
  start.setMonth(start.getMonth() - months);
  if (start.getDate() !== end.getDate()) start.setDate(0); // e.g. 31 March minus a month is the end of February
  return start;
}

/** Points from the last one on or before the start of the period, so the change shown covers all of it. */
export function since<T extends { date: string }>(points: T[], range: RangeLabel): T[] {
  const start = points.length ? startOf(range, points[points.length - 1].date) : null;
  return start ? points.slice(Math.max(0, points.findLastIndex((p) => asDate(p.date) <= start))) : points;
}

/** How far apart the points of a period are. Within a day or a few, one step says too little to mention. */
export const STEP: Partial<Record<RangeLabel, string>> = { "1M": "1 day", "6M": "1 day", YTD: "1 day", "1Y": "1 day", "5Y": "1 week", MAX: "1 month" };

const week = (d: string) => String(Math.floor((Date.parse(d) / 864e5 + 3) / 7));
const lastOfEach = <T extends { date: string }>(points: T[], period: (d: string) => string) =>
  points.filter((p, i) => i === 0 || i === points.length - 1 || period(p.date) !== period(points[i + 1].date));

/** Every period of one price: evenly spaced points, with volume where each point is a day or less. */
export function priceCharts(h: PriceHistory): Charts {
  const within = (x: PriceHistory["intraday"]) => x?.times.map((date, i) => ({ date, value: x.values[i], volume: x.volumes?.[i] }));
  const daily: Point[] = h.dates.map((date, i) => ({ date, value: h.values[i], volume: h.volumes?.[i] }));
  const plain = daily.map(({ date, value }) => ({ date, value }));
  return {
    ...(h.intraday && { "1D": within(h.intraday) }),
    "5D": within(h.five) ?? daily.slice(-6),
    "1M": since(daily, "1M"),
    "6M": since(daily, "6M"),
    YTD: since(daily, "YTD"),
    "1Y": since(daily, "1Y"),
    "5Y": lastOfEach(since(plain, "5Y"), week),
    MAX: lastOfEach(plain, (d) => d.slice(0, 7)),
  };
}

/** The periods that have a chart, in button order. */
export const available = (charts: Charts) => RANGES.filter((r) => (charts[r]?.length ?? 0) > (r === "1D" ? 2 : 3));

/** At most six of the labels, evenly spread, each shown once. */
function some(dates: string[], format: (d: string) => string) {
  const step = Math.ceil(dates.length / 6);
  const seen = new Set<string>();
  return { ticks: dates.filter((_, i) => i % step === 0).filter((d) => !seen.has(format(d)) && seen.add(format(d))), format };
}

/** Axis labels: hours within a day, dates for days, then months, then years. */
export function dateAxis(dates: string[], range: RangeLabel): { ticks: string[]; format: (d: string) => string } {
  const day = (d: string) => showDate(d, { month: "short", day: "numeric" });
  if (range === "1D") {
    const hours = dates.filter((d) => new Date(d).getMinutes() === 0);
    return some(hours.length ? hours : dates.slice(0, 1), showTime);
  }
  if (range === "5D") return { ticks: dates.filter((d, i) => i === 0 || day(d) !== day(dates[i - 1])), format: day };
  if (range === "5Y" || range === "MAX") {
    const years = dates.filter((d, i) => i > 0 && d.slice(0, 4) !== dates[i - 1].slice(0, 4));
    if (years.length >= 3) return some(years, (d) => d.slice(0, 4));
    if (monthStarts(dates).length >= 3) return some(monthStarts(dates), (d) => showDate(d, { month: "short", year: "2-digit" }));
  } else if (range !== "1M" && monthStarts(dates).length >= 3) {
    return { ticks: monthStarts(dates), format: (d) => showDate(d, { month: "short", ...(d.slice(5, 7) === "01" && { year: "numeric" }) }) };
  }
  return some(dates, day);
}

/** Empty steps up to the end of a trading day that is still going on, so the axis covers all of it. */
export function untilClose(points: Point[], until?: string): { date: string; value: number | null; volume?: number }[] {
  if (!until) return points;
  const zoned = until.endsWith("Z");
  const two = (n: number) => String(n).padStart(2, "0");
  const text = (t: number) => {
    const d = new Date(t);
    return zoned ? `${d.toISOString().slice(0, 16)}Z` : `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}T${two(d.getHours())}:${two(d.getMinutes())}`;
  };
  const rest = [];
  for (let t = Date.parse(points[points.length - 1].date) + 3e5; t <= Date.parse(until); t += 3e5) rest.push({ date: text(t), value: null });
  return [...points, ...rest];
}
