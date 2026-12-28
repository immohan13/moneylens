import { monthStarts } from "@/lib/format";

export const RANGES = [
  { label: "1D", months: 0 },
  { label: "1M", months: 1 },
  { label: "6M", months: 6 },
  { label: "1Y", months: 12 },
  { label: "5Y", months: 60 },
  { label: "Max", months: Infinity },
] as const;
export type RangeLabel = (typeof RANGES)[number]["label"];
export const monthsOf = (label: RangeLabel) => RANGES.find((r) => r.label === label)!.months;

export const asDate = (d: string) => new Date(d.includes("T") ? d : `${d}T00:00:00`);
export const showDate = (d: string, opts: Intl.DateTimeFormatOptions) => asDate(d).toLocaleDateString("en-US", opts);

/** Points from the last one on or before the start of the range, so the change shown covers the whole range. */
export function since<T extends { date: string }>(points: T[], months: number): T[] {
  if (months === Infinity || !points.length) return points;
  const start = asDate(points[points.length - 1].date);
  const day = start.getDate();
  start.setMonth(start.getMonth() - months);
  if (start.getDate() !== day) start.setDate(0); // e.g. 31 March minus a month is the end of February
  return points.slice(Math.max(0, points.findLastIndex((p) => asDate(p.date) <= start)));
}

const week = (d: string) => String(Math.floor((Date.parse(d) / 864e5 + 3) / 7));

/** Evenly spaced points for long ranges: the last of each week for 5 years, of each month beyond that. */
export function evenly<T extends { date: string }>(points: T[], months: number): T[] {
  if (months <= 12) return points;
  const period = months > 60 ? (d: string) => d.slice(0, 7) : week;
  return points.filter((p, i) => i === 0 || i === points.length - 1 || period(p.date) !== period(points[i + 1].date));
}

/** At most six of the labels, evenly spread, each shown once. */
function some(dates: string[], format: (d: string) => string) {
  const step = Math.ceil(dates.length / 6);
  const seen = new Set<string>();
  return { ticks: dates.filter((_, i) => i % step === 0).filter((d) => !seen.has(format(d)) && seen.add(format(d))), format };
}

/** Axis labels: hours for a day, dates for a month, months for a year, years beyond that. */
export function dateAxis(dates: string[], months: number, clock: (d: string) => string): { ticks: string[]; format: (d: string) => string } {
  if (!months) return some(dates.filter((d) => /^\d+ [AP]M$/.test(clock(d))), clock);
  if (months === 1) return some(dates, (d) => showDate(d, { month: "short", day: "numeric" }));
  if (months > 12) return some(dates.filter((d, i) => i > 0 && d.slice(0, 4) !== dates[i - 1].slice(0, 4)), (d) => d.slice(0, 4));
  return { ticks: monthStarts(dates), format: (d) => showDate(d, { month: "short", ...(d.slice(5, 7) === "01" && { year: "numeric" }) }) };
}
