"use client";

import { FileText, Search, Star } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { type FeedData, loadFeed, type Row, type Watched } from "@/lib/data";
import { ago, safeUrl, updatedAt } from "@/lib/format";
import { cn } from "@/lib/utils";

export const FEED_TAB = "Feed";

const SHOWN = 40;
const FILTERS = ["All", "My companies", "Watchlist", "S&P 500", "Nasdaq-100"] as const;
type Filter = (typeof FILTERS)[number];
const KEY = `feed${process.env.NEXT_PUBLIC_BASE_PATH || ""}`;

/** Headlines and filings about S&P 500 and Nasdaq-100 companies and the person's own, newest first. */
export function FeedView({ holdings, watchlist, portfolios, version }: { holdings: Row[]; watchlist: Watched[]; portfolios: string[]; version: string }) {
  const [feed, setFeed] = useState<FeedData | null>(null);
  const [failed, setFailed] = useState(false);
  const [filter, setFilterState] = useState<Filter>("All");
  const [portfolio, setPortfolio] = useState("");
  const [kind, setKind] = useState("");
  const [query, setQuery] = useState("");
  const [count, setCount] = useState(SHOWN);
  const setFilter = (f: Filter) => {
    setFilterState(f);
    sessionStorage.setItem(KEY, f);
  };

  useEffect(() => {
    const saved = sessionStorage.getItem(KEY) as Filter | null;
    if (saved && FILTERS.includes(saved)) setFilterState(saved);
  }, []);
  useEffect(() => {
    loadFeed().then(setFeed).catch(() => setFailed(true));
  }, [version]); // again when the dashboard has been refreshed
  useEffect(() => setCount(SHOWN), [filter, portfolio, kind, query]);

  const owned = useMemo(() => new Set(holdings.filter((h) => !portfolio || h.portfolio === portfolio).map((h) => h.id)), [holdings, portfolio]);
  const everOwned = useMemo(() => new Set(holdings.map((h) => h.id)), [holdings]);
  const watched = useMemo(() => new Set(watchlist.map((w) => w.id)), [watchlist]);

  if (!feed) return <p className="muted">{failed ? "The feed isn't ready yet. It comes with the next refresh; reload in a minute." : "Loading…"}</p>;

  const q = query.trim().toLowerCase();
  const items = feed.items.filter((i) => {
    if (filter === "My companies" && !i.ids.some((id) => owned.has(id))) return false;
    if (filter === "Watchlist" && !i.ids.some((id) => watched.has(id))) return false;
    if (filter === "S&P 500" && !i.lists.includes("sp500")) return false;
    if (filter === "Nasdaq-100" && !i.lists.includes("nasdaq100")) return false;
    if (kind && i.kind !== kind) return false;
    return !q || i.title.toLowerCase().includes(q) || i.tickers.some((t) => t.toLowerCase() === q || (feed.names[t] ?? "").toLowerCase().includes(q));
  });
  const select = "rounded-xl border border-line bg-card px-3 py-1.5 text-sm text-fg";
  const empty =
    filter === "Watchlist" && !watched.size ? "Your watchlist is empty. Add stocks on the Watchlist tab and their news shows up here."
    : filter === "My companies" && !everOwned.size ? "You haven't added any stocks yet. Once you do, their news shows up here."
    : "Nothing matches. Try another filter.";

  return (
    <div className="card">
      <div className="topbar">
        <div className="flex-1 basis-[300px]">
          <h2 style={{ marginBottom: 2 }}>Feed</h2>
          <div className="small muted">
            News and official filings from the past week about S&amp;P 500 and Nasdaq-100 companies and your own.
            {feed.updated && ` Checked ${updatedAt(feed.updated)}.`}
          </div>
        </div>
        <label className="relative w-full sm:w-[280px]">
          <Search size={15} className="pointer-events-none absolute top-2.5 left-3 text-muted" aria-hidden />
          <input className="w-full rounded-xl border border-line bg-card py-2 pr-3 pl-9 text-sm text-fg" aria-label="Search the feed" placeholder="Company, ticker or topic" value={query} onChange={(e) => setQuery(e.target.value)} />
        </label>
      </div>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Which companies">
          {FILTERS.map((f) => (
            <button key={f} aria-pressed={f === filter} className={cn("cursor-pointer rounded-full border border-solid px-3 py-1 text-sm font-medium transition", f === filter ? "border-transparent bg-brand text-white" : "border-line bg-transparent text-muted hover:text-fg")} onClick={() => setFilter(f)}>
              {f}
            </button>
          ))}
        </div>
        {filter === "My companies" && portfolios.length > 1 && (
          <select className={select} aria-label="Which portfolio" value={portfolio} onChange={(e) => setPortfolio(e.target.value)}>
            <option value="">All my portfolios</option>
            {portfolios.map((p) => (
              <option key={p}>{p}</option>
            ))}
          </select>
        )}
        <select className={select} aria-label="News or filings" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">News and filings</option>
          <option value="news">News only</option>
          <option value="filing">Filings only</option>
        </select>
      </div>
      {items.length === 0 ? (
        <p className="muted" style={{ padding: "20px 0", textAlign: "center" }}>{empty}</p>
      ) : (
        <ul className="list" aria-label="Headlines">
          {items.slice(0, count).map((i) => {
            const mine = i.ids.some((id) => everOwned.has(id));
            const url = safeUrl(i.url);
            return (
              <li key={i.url + i.title}>
                <div className="flex items-baseline gap-2">
                  {i.kind === "filing" && <FileText size={14} className="shrink-0 self-center text-muted" aria-label="Filing" />}
                  <span className="text-[15px]">{url ? <a href={url} target="_blank" rel="noreferrer noopener">{i.title}</a> : i.title}</span>
                </div>
                <div className="small muted mt-1 flex flex-wrap items-center gap-x-2 gap-y-1">
                  {i.tickers.slice(0, 5).map((t) => {
                    const id = i.ids.find((x) => x.slice(x.indexOf("-") + 1).replace(/_/g, "-") === t.replace(/[^A-Za-z0-9]/g, "-"));
                    const tag = <Badge tone={id ? "teal" : "slate"} title={feed.names[t]}>{t}</Badge>;
                    return id ? <Link key={t} href={`/company/?id=${encodeURIComponent(id)}`} aria-label={`Open ${feed.names[t] ?? t}`}>{tag}</Link> : <span key={t}>{tag}</span>;
                  })}
                  {mine && <span className="inline-flex items-center gap-1"><Star size={11} aria-hidden /> You own this</span>}
                  <span>{i.source}{i.published ? ` · ${ago(i.published)}` : ""}</span>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {items.length > count && (
        <button className="btn mt-3" onClick={() => setCount((n) => n + SHOWN)}>
          Show more ({(items.length - count).toLocaleString("en-US")} left)
        </button>
      )}
    </div>
  );
}
