import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import type { DigestItem, Portfolio, Row } from "@/lib/data";
import { colorizeChanges, pct } from "@/lib/format";
import { cn } from "@/lib/utils";

const KIND_LABEL: Record<string, string> = { red_flag: "Red flag", thesis: "Thesis", opportunity: "Opportunity", watch: "Watch", up: "Up", down: "Down" };

const fmtDate = (d?: string) => {
  if (!d) return "";
  const t = new Date(`${d}T00:00:00`);
  return Number.isNaN(t.getTime()) ? d : t.toLocaleDateString("en-US", { month: "short", day: "numeric" });
};

function Sym({ symbol, holdings }: { symbol: string; holdings: Row[] }) {
  const h = holdings.find((r) => r.symbol === symbol);
  return h ? (
    <Link className="brief-sym" href={`/company/?id=${encodeURIComponent(h.id)}`}>
      {symbol}
    </Link>
  ) : (
    <span className="brief-sym">{symbol}</span>
  );
}

function Section({ title, count, children }: { title: string; count: number; children: React.ReactNode }) {
  if (!count) return null;
  return (
    <section className="brief-section">
      <h3>
        {title} <span className="brief-count">{count}</span>
      </h3>
      {children}
    </section>
  );
}

/** Colored type badge + concise text for a filing label. */
function describe(label: string): { badge: string; tone: "indigo" | "teal" | "amber" | "violet" | "rose" | "sky" | "slate"; text: string; reg?: string } {
  const l = label.toLowerCase();
  const reg = label.match(/\((SAST \d+|PIT \d+|8-K|10-Q|10-K|20-F)\)/)?.[1];
  if (l.includes("transcript")) return { badge: "Transcript", tone: "violet", text: "Earnings call transcript" };
  if (l.includes("earnings release")) return { badge: "Earnings", tone: "indigo", text: "Earnings release", reg };
  if (l.includes("quarterly")) return { badge: "Results", tone: "sky", text: label.replace(/\s*\([^)]*\)/, ""), reg };
  if (l.includes("presentation")) return { badge: "Deck", tone: "teal", text: "Investor presentation" };
  if (l.includes("annual")) return { badge: "Annual", tone: "slate", text: label };
  if (l.includes("pledge")) return { badge: "Pledge", tone: "rose", text: "Promoter pledge / encumbrance", reg };
  if (l.includes("stake")) return { badge: "Stake", tone: "amber", text: "Substantial stake buy/sell", reg };
  if (l.includes("insider")) return { badge: "Insider", tone: "violet", text: "Insider trade disclosure", reg };
  return { badge: "Filing", tone: "slate", text: label };
}

/** One row per company; multiple updates for the same company are stacked inside it, newest first. */
function GroupedRows({ items, holdings }: { items: DigestItem[]; holdings: Row[] }) {
  const groups = new Map<string, DigestItem[]>();
  for (const i of items) groups.set(i.symbol, [...(groups.get(i.symbol) ?? []), i]);
  const hasThesis = (list: DigestItem[]) => list.some((i) => i.kind === "thesis");
  const ordered = [...groups.entries()]
    .map(([symbol, list]) => ({ symbol, list: [...list].sort((a, b) => (b.date ?? "").localeCompare(a.date ?? "")) }))
    .sort((a, b) => Number(hasThesis(b.list)) - Number(hasThesis(a.list)) || (b.list[0].date ?? "").localeCompare(a.list[0].date ?? ""));
  return (
    <ul className="flex flex-col gap-2">
      {ordered.map(({ symbol, list }) => (
        <li
          key={symbol}
          className={cn(
            "grid grid-cols-[110px_1fr] items-start gap-3 rounded-xl border border-line px-3 py-2.5 transition hover:border-indigo-300 hover:shadow-sm",
            hasThesis(list) ? "bg-gradient-to-r from-violet-50 to-transparent dark:from-violet-500/10" : "bg-card",
          )}
        >
          <Sym symbol={symbol} holdings={holdings} />
          <div className="flex min-w-0 flex-col gap-1.5">
            {list.map((i, n) => {
              const d = describe(i.label ?? i.text);
              return (
                <div key={n} className="grid grid-cols-[auto_1fr_52px] items-center gap-2 text-[13px]">
                  <Badge tone={d.tone} className="w-[78px] justify-center">
                    {d.badge}
                  </Badge>
                  <span className={cn("truncate", i.kind === "thesis" && "font-semibold")} title={i.label ?? i.text}>
                    {d.text}
                    {d.reg && <span className="ml-1.5 text-[11px] text-muted">{d.reg}</span>}
                  </span>
                  <span className="text-right text-xs text-muted tabular-nums">{fmtDate(i.date)}</span>
                </div>
              );
            })}
          </div>
        </li>
      ))}
    </ul>
  );
}

function MoverChips({ items, holdings }: { items: DigestItem[]; holdings: Row[] }) {
  return (
    <div className="mover-chips">
      {items.map((m) => {
        const h = holdings.find((r) => r.symbol === m.symbol);
        const inner = (
          <>
            <span className="mover-sym">{m.symbol}</span>
            <span className="mover-pct">{pct(m.pct ?? null, 2)}</span>
          </>
        );
        return h ? (
          <Link key={m.symbol} className={`mover ${m.kind}`} href={`/company/?id=${encodeURIComponent(h.id)}`}>
            {inner}
          </Link>
        ) : (
          <span key={m.symbol} className={`mover ${m.kind}`}>
            {inner}
          </span>
        );
      })}
    </div>
  );
}

export function Briefing({ digest, holdings }: { digest: Portfolio["digest"]; holdings: Row[] }) {
  const by = (g: string) => digest.items.filter((i) => (i.group ?? "") === g);
  const ai = by("ai");
  const movers = by("movers");
  const gainers = movers.filter((m) => m.kind === "up");
  const losers = movers.filter((m) => m.kind === "down");
  const filings = by("filings");
  const insider = by("insider");
  const legacy = digest.items.filter((i) => !i.group);
  const companies = (list: DigestItem[]) => new Set(list.map((i) => i.symbol)).size;

  return (
    <div className="card brief">
      <div className="brief-head">
        <h2>{digest.mode === "ai" ? "AI briefing" : "Briefing"}</h2>
        <span className={`brief-mode ${digest.mode === "ai" ? "ai" : ""}`}>{digest.mode === "ai" ? digest.model : "facts only"}</span>
      </div>
      <p className={digest.mode === "ai" ? "brief-summary" : "brief-note"}>{colorizeChanges(digest.summary)}</p>

      {ai.length > 0 && (
        <ul className="brief-ai">
          {ai.map((i, n) => (
            <li key={n}>
              <span className={`chip ${i.kind}`}>{KIND_LABEL[i.kind] ?? i.kind}</span>
              <Sym symbol={i.symbol} holdings={holdings} />
              <span className="brief-label">{colorizeChanges(i.text)}</span>
            </li>
          ))}
        </ul>
      )}

      {movers.length > 0 && (
        <div className="brief-grid">
          <Section title="Top gainers today" count={gainers.length}>
            <MoverChips items={gainers} holdings={holdings} />
          </Section>
          <Section title="Top losers today" count={losers.length}>
            <MoverChips items={losers} holdings={holdings} />
          </Section>
        </div>
      )}

      <div className="brief-grid">
        <Section title="New results & filings" count={companies(filings)}>
          <GroupedRows items={filings} holdings={holdings} />
        </Section>
        <Section title="Insider & promoter activity" count={companies(insider)}>
          <GroupedRows items={insider} holdings={holdings} />
        </Section>
      </div>

      {legacy.length > 0 && <GroupedRows items={legacy} holdings={holdings} />}
    </div>
  );
}
