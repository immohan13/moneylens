import { Activity, HandCoins, Layers, Settings2, TrendingDown, TrendingUp, Upload, Wallet } from "lucide-react";
import Link from "next/link";
import { AccountMenu } from "@/components/AccountMenu";
import { Logo } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";
import type { Dividends } from "@/lib/data";
import { moneyBig, pct, signedMoney, updatedAt } from "@/lib/format";
import { cn } from "@/lib/utils";

function FxChange({ label, value }: { label: string; value?: number | null }) {
  if (value == null) return null;
  return (
    <span className={cn("font-semibold", value > 0 && "text-emerald-200", value < 0 && "text-rose-200")}>
      {pct(value)} <span className="font-normal text-white/90">{label}</span>
    </span>
  );
}

export function Hero({ value, caption, generatedAt, usdInr, fxChange, cds = 0, prices = "idle" }: { caption?: string; prices?: "idle" | "updating" | "failed"; value: number; generatedAt: string; usdInr: number; cds?: number; fxChange?: { day_pct?: number | null; year_pct?: number | null } }) {
  return (
    <header className="relative mb-5 overflow-hidden rounded-3xl bg-hero px-6 py-6 text-white shadow-lg shadow-sky-900/20">
      <div className="pointer-events-none absolute -top-16 -right-10 size-56 rounded-full bg-white/10 blur-2xl" />
      <div className="pointer-events-none absolute -bottom-20 left-1/3 size-56 rounded-full bg-teal-300/20 blur-3xl" />
      <div className="relative flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <Logo size={34} />
            <span className="text-[26px] leading-none font-bold tracking-tight">Money Lens</span>
          </div>
          <div className="num mt-4 text-4xl font-bold">{moneyBig(value + cds)}</div>
          {caption && <div className="mt-1 text-sm text-white/90">{caption}</div>}
          {cds > 0 && (
            <div className="num mt-1 text-sm text-white/90">
              Stocks, funds &amp; gold {moneyBig(value)} + CDs {moneyBig(cds)}
            </div>
          )}
          <div className="mt-1 text-sm text-white/90" role="status">
            Prices updated {updatedAt(generatedAt)}
            {prices === "updating" && " · getting the latest…"}
            {prices === "failed" && " · couldn't get newer ones"}
          </div>
        </div>
        <div className="flex flex-col items-end gap-2">
          <div className="flex items-center gap-2">
            <Link
              href="/manage/"
              className="inline-flex items-center gap-1.5 rounded-xl bg-white/15 px-3 py-2 text-sm font-semibold text-white no-underline ring-1 ring-white/25 backdrop-blur transition hover:bg-white/25 hover:no-underline"
            >
              <Settings2 size={15} /> Manage
            </Link>
            <Link
              href="/import/"
              className="inline-flex items-center gap-1.5 rounded-xl bg-white/15 px-3 py-2 text-sm font-semibold text-white no-underline ring-1 ring-white/25 backdrop-blur transition hover:bg-white/25 hover:no-underline"
            >
              <Upload size={15} /> Import
            </Link>
            <ThemeToggle />
            <AccountMenu />
          </div>
          <div className="flex flex-wrap items-baseline justify-end gap-x-3 text-sm tabular-nums">
            <b className="text-base font-bold">USD/INR {usdInr.toFixed(2)}</b>
            <FxChange label="1D" value={fxChange?.day_pct} />
            <FxChange label="1Y" value={fxChange?.year_pct} />
          </div>
        </div>
      </div>
    </header>
  );
}

const ICONS = { value: Wallet, day: Activity, gain: TrendingUp, loss: TrendingDown, holdings: Layers };
const GRADIENTS: Record<string, string> = {
  value: "from-sky-700 to-teal-600",
  day: "from-sky-500 to-cyan-400",
  gain: "from-emerald-500 to-teal-400",
  loss: "from-rose-500 to-orange-400",
  holdings: "from-amber-500 to-orange-400",
};

export function StatCard({ kind, label, value, sub, note, tone }: { kind: keyof typeof ICONS; label: string; value: string; sub?: string; note?: string; tone?: "up" | "down" | "" }) {
  const Icon = ICONS[kind];
  return (
    <div className="flex items-center gap-3.5 rounded-2xl border border-line bg-card p-4 shadow-sm transition hover:-translate-y-0.5 hover:shadow-md">
      <div className={cn("grid size-11 shrink-0 place-items-center rounded-xl bg-gradient-to-br text-white shadow-md", GRADIENTS[kind])}>
        <Icon size={20} />
      </div>
      <div className="min-w-0">
        <div className="text-[11px] font-semibold tracking-wider text-muted uppercase">{label}</div>
        <div className={cn("num truncate text-xl font-bold", tone === "up" && "text-up", tone === "down" && "text-down")}>{value}</div>
        {sub && <div className={cn("text-xs font-medium", tone === "up" && "text-up", tone === "down" && "text-down", !tone && "text-muted")}>{sub}</div>}
        {note && <div className="text-xs text-muted">{note}</div>}
      </div>
    </div>
  );
}

const monthYear = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("en-US", { month: "short", year: "numeric" });
const fullDate = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });

function DividendCard({ d, all }: { d: Dividends; all: boolean }) {
  const period = d.since ? `since ${monthYear(d.since)}` : all ? "all portfolios" : "last 12 months";
  const source = d.recorded ? (d.estimated ? "partly estimated" : "from statements") : "estimated, before tax";
  const items = [
    { label: "Received", value: moneyBig(d.received), note: `${period}, ${source}`, title: d.recorded ? `After ${moneyBig(d.withheld)} tax and fees` : "Dividend per share × shares held, assumed paid about 30 days after the ex-date" },
    ...(d.pending >= 1 ? [{ label: "Declared, not paid yet", value: moneyBig(d.pending), note: "part of the next 12 months", title: undefined }] : []),
    { label: "Expected, next 12 months", value: moneyBig(d.forward), note: "if payouts stay the same", title: "Last 12 months' dividends per share × shares held today" },
    ...(d.xirr_pct != null ? [{ label: "XIRR with dividends", value: pct(d.xirr_pct, 1), note: "for stocks held today", title: undefined }] : []),
  ];
  return (
    <section className="mb-5 flex flex-wrap items-center gap-x-10 gap-y-4 rounded-2xl border border-line bg-card p-4 shadow-sm" aria-label="Dividends">
      <div className="flex items-center gap-3.5">
        <div className="grid size-11 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-teal-600 to-emerald-500 text-white shadow-md">
          <HandCoins size={20} />
        </div>
        <div>
          <div className="font-semibold">Dividends</div>
          <div className="text-xs text-muted">
            As of {fullDate(d.as_of)}
            <br />
            Not in value or gain
          </div>
        </div>
      </div>
      {items.map((i) => (
        <div key={i.label} title={i.title}>
          <div className="text-[11px] font-semibold tracking-wider text-muted uppercase">{i.label}</div>
          <div className="num text-xl font-bold">{i.value}</div>
          <div className="text-xs font-medium text-muted">{i.note}</div>
        </div>
      ))}
    </section>
  );
}

export function StatRow({ value, valueNote, day, dayPct, waiting = [], gain, gainPct, holdings, dividends, all = false }: { value: number; valueNote?: string; day: number; dayPct: number | null; waiting?: string[]; gain: number; gainPct: number | null; holdings: number; dividends?: Dividends; all?: boolean }) {
  const t = (v: number) => (v > 0 ? "up" : v < 0 ? "down" : "");
  return (
    <>
      <div className="mb-5 grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-4">
        <StatCard kind="value" label="Value" value={moneyBig(value)} sub={valueNote} />
        <StatCard kind="day" label="Day change" value={signedMoney(day)} sub={pct(dayPct)} note={waiting.length ? `Today's price not out yet: ${waiting.join(", ")}` : undefined} tone={t(day)} />
        <StatCard kind={gain >= 0 ? "gain" : "loss"} label="Total gain/loss" value={signedMoney(gain)} sub={pct(gainPct)} tone={t(gain)} />
        <StatCard kind="holdings" label="Holdings" value={String(holdings)} />
      </div>
      {dividends && <DividendCard d={dividends} all={all} />}
    </>
  );
}
