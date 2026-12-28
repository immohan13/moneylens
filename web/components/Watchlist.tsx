"use client";

import { Loader2, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { RangeBar, Sparkline } from "@/components/Charts";
import { type SearchHit, SymbolSearch } from "@/components/SymbolSearch";
import { Badge } from "@/components/ui/badge";
import { apiUrl, type Watched } from "@/lib/data";
import { money, pct, tone } from "@/lib/format";
import { showDate } from "@/lib/ranges";

export const WATCHLIST_TAB = "Watchlist";

type Saved = { id: string; symbol: string; exchange: string; name: string; added: string };
type Line = Saved & Partial<Watched>;
type SortKey = "symbol" | "day_change_pct" | "change_1m_pct" | "change_ytd_pct" | "change_1y_pct" | "since_added_pct";

const HEADERS = { "Content-Type": "application/json", "X-MoneyLens": "1" };

async function api<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(apiUrl(path), body === undefined ? { headers: HEADERS, cache: "no-store" } : { method: "POST", headers: HEADERS, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error ?? "Something went wrong; try again");
  return j as T;
}

/** Stocks followed without owning them. `onData` reloads the dashboard once a new stock's prices are in. */
export function WatchlistView({ stocks, onData }: { stocks: Watched[]; onData: () => void }) {
  const router = useRouter();
  // The saved list itself. It can be newer than the dashboard's data, which only changes with a refresh.
  const [saved, setSaved] = useState<Saved[]>(stocks);
  const [quick, setQuick] = useState<Record<string, Partial<Watched>>>({});
  const [error, setError] = useState<string | null>(null);
  const [stuck, setStuck] = useState(false);
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean } | null>(null);
  const left = useRef(false);
  const reload = useRef(onData);
  useEffect(() => {
    reload.current = onData;
  });
  useEffect(() => {
    left.current = false;
    api<{ stocks: Saved[] }>("watchlist").then((r) => !left.current && setSaved(r.stocks)).catch(() => {});
    return () => {
      left.current = true;
    };
  }, []);

  const byId = new Map(stocks.map((s) => [s.id, s]));
  const lines: Line[] = saved.map((s) => ({ ...s, ...(byId.get(s.id) ?? quick[s.id]), added: s.added }));
  const waiting = saved.filter((s) => !byId.has(s.id)).map((s) => s.id);
  const missing = waiting.length > 0;

  // A new stock's own numbers take a few seconds; its page (charts, news, filings) comes with the refresh.
  const asked = useRef(new Set<string>());
  useEffect(() => {
    for (const id of waiting) {
      if (asked.current.has(id)) continue;
      asked.current.add(id);
      api<{ quote: Partial<Watched> | null }>(`watchlist/quote?id=${encodeURIComponent(id)}`)
        .then((r) => !left.current && r.quote && setQuick((q) => ({ ...q, [id]: r.quote! })))
        .catch(() => {});
    }
  });

  // While a stock is waiting for its data, check on the refresh and load the result.
  useEffect(() => {
    setStuck(false);
    if (!missing) return;
    let stop = false, tries = 0;
    const timer = setInterval(async () => {
      const job = await api<{ state: string }>("status").catch(() => null);
      if (stop || job?.state === "running") return;
      reload.current();
      if (++tries >= 3) {
        clearInterval(timer);
        setStuck(true);
      }
    }, 2000);
    return () => {
      stop = true;
      clearInterval(timer);
    };
  }, [missing, saved.length]);

  const add = async (h: SearchHit) => {
    setError(null);
    try {
      setSaved((await api<{ stocks: Saved[] }>("watchlist", { add: h })).stocks);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  const remove = async (l: Line) => {
    setError(null);
    try {
      setSaved((await api<{ stocks: Saved[] }>("watchlist", { remove: l.id })).stocks);
      asked.current.delete(l.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const shown = sort
    ? [...lines].sort((a, b) => {
        const c = sort.key === "symbol" ? a.symbol.localeCompare(b.symbol) : (a[sort.key] ?? -Infinity) - (b[sort.key] ?? -Infinity);
        return sort.desc ? -c : c;
      })
    : lines;
  const header = (key: SortKey, label: string) => (
    <th onClick={() => setSort((s) => ({ key, desc: s?.key === key ? !s.desc : key !== "symbol" }))}>
      {sort?.key === key ? (sort.desc ? "↓ " : "↑ ") : ""}
      {label}
    </th>
  );
  const change = (v: number | null | undefined) => <td className={tone(v)}>{v == null ? <span className="muted">—</span> : pct(v, 1)}</td>;

  return (
    <div className="card">
      <div className="topbar">
        <div className="flex-1 basis-[280px]">
          <h2 style={{ marginBottom: 2 }}>Watchlist</h2>
          <div className="small muted">Stocks you&apos;re keeping an eye on. They don&apos;t count towards your totals.</div>
        </div>
        <div className="w-full sm:w-[380px]">
          <SymbolSearch label="Add a stock to your watchlist" onPick={add} />
        </div>
      </div>
      {error && <p className="banner" role="alert">{error}</p>}
      {lines.length === 0 ? (
        <p className="muted" style={{ padding: "24px 0", textAlign: "center" }}>
          Nothing here yet. Search for a US or Indian stock above and pick it to start watching.
        </p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {header("symbol", "Symbol")}
                <th>Price</th>
                {header("day_change_pct", "Day change")}
                {header("change_1m_pct", "1M")}
                {header("change_ytd_pct", "YTD")}
                {header("change_1y_pct", "1Y")}
                {header("since_added_pct", "Since added")}
                <th>52-week range</th>
                <th className="left">3M</th>
                <th aria-label="Remove" />
              </tr>
            </thead>
            <tbody>
              {shown.map((l) => {
                const currency = l.exchange === "US" ? "USD" : "INR";
                const ready = byId.has(l.id); // its page exists
                const priced = l.price !== undefined;
                return (
                  <tr key={l.id} onClick={() => ready && router.push(`/company/?id=${encodeURIComponent(l.id)}`)} style={ready ? undefined : { cursor: "default" }}>
                    <td>
                      <div className="sym">
                        {l.symbol} <Badge tone={l.exchange === "US" ? "blue" : "amber"}>{l.exchange}</Badge> {l.owned && <Badge tone="teal">You own this</Badge>}
                      </div>
                      <div className="name">{l.name}</div>
                      {!ready && priced && (
                        <div className="small muted inline-flex items-center gap-1.5">
                          {stuck ? "Its page isn't ready; reload in a few minutes" : <><Loader2 size={12} className="animate-spin" /> Getting its charts and news…</>}
                        </div>
                      )}
                    </td>
                    <td>{priced ? money(l.price, currency) : "—"}</td>
                    {priced ? (
                      <>
                        <td className={tone(l.day_change_pct)}>
                          {l.price != null && l.prev_close != null ? `${l.price >= l.prev_close ? "+" : "-"}${money(Math.abs(l.price - l.prev_close), currency)}` : "—"}
                          <div className="small">({pct(l.day_change_pct)})</div>
                        </td>
                        {change(l.change_1m_pct)}
                        {change(l.change_ytd_pct)}
                        {change(l.change_1y_pct)}
                        <td className={tone(l.since_added_pct)}>
                          {l.since_added_pct == null ? <span className="muted">—</span> : pct(l.since_added_pct, 1)}
                          <div className="small muted">{showDate(l.added, { month: "short", day: "numeric", year: "2-digit" })}</div>
                        </td>
                        <td style={{ minWidth: 150 }}>
                          <RangeBar low={l.low_52w ?? undefined} high={l.high_52w ?? undefined} value={l.price} />
                          {l.low_52w != null && l.high_52w != null && (
                            <div className="small muted flex justify-between gap-2">
                              <span>{money(l.low_52w, currency)}</span>
                              <span>{money(l.high_52w, currency)}</span>
                            </div>
                          )}
                        </td>
                        <td className="left">
                          <Sparkline data={l.spark ?? []} />
                        </td>
                      </>
                    ) : (
                      <td colSpan={7} className="left muted">
                        {stuck ? (
                          "Its data didn't come through. Reload the page in a few minutes to try again."
                        ) : (
                          <span className="inline-flex items-center gap-2">
                            <Loader2 size={14} className="animate-spin" /> Getting its prices…
                          </span>
                        )}
                      </td>
                    )}
                    <td>
                      <button
                        className="inline-grid size-8 cursor-pointer place-items-center rounded-lg border-0 bg-transparent text-muted hover:bg-chip hover:text-fg"
                        aria-label={`Remove ${l.symbol} from your watchlist`}
                        title="Remove"
                        onClick={(e) => {
                          e.stopPropagation();
                          remove(l);
                        }}
                      >
                        <X size={16} />
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
