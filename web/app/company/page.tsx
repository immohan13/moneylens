"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { RangeBar } from "@/components/Charts";
import { StockChart } from "@/components/StockChart";
import { loadCompany, loadPortfolio, type Company, type Doc } from "@/lib/data";
import { useFreshPrices } from "@/lib/freshPrices";
import { ago, money, pct, qty, safeUrl, signedMoney, tone, updatedAt } from "@/lib/format";

const SOURCE_LABEL: Record<string, string> = {
  transcript: "Earnings call",
  results: "Results",
  presentation: "Presentation",
  annual: "Annual report",
  quarterly: "10-Q",
  earnings: "Earnings release",
  news: "News",
  filing: "Filing",
};

const shortDate = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });

/** Results, transcripts and filings published after the AI insight was written. */
const newerDocs = (c: Company, since: string) => c.documents.filter((d) => d.kind !== "annual" && d.date > since);

export default function CompanyPage() {
  return (
    <Suspense fallback={<p className="muted">Loading…</p>}>
      <CompanyView />
    </Suspense>
  );
}

function CompanyView() {
  const id = useSearchParams().get("id") ?? "";
  const [c, setC] = useState<Company | null>(null);
  const [taste, setTaste] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [docTab, setDocTab] = useState(0);

  useEffect(() => {
    if (!id) return;
    setC(null);
    setDocTab(0);
    loadCompany(id).then(setC).catch((e) => setError(String(e)));
    loadPortfolio().then((p) => setTaste(p.taste)).catch(() => {});
  }, [id]);

  const prices = useFreshPrices(() => {
    if (id) loadCompany(id).then(setC).catch(() => {});
  });

  if (error) return <div className="card">Couldn&apos;t load {id}: {error}</div>;
  if (!c) return <p className="muted">Loading…</p>;

  const q = c.quote;
  const ins = c.insight;
  const label = (t: string | null) => (t ? taste[t] ?? t : "");
  const docLink = (source: string) => safeUrl(c.documents.find((d) => d.kind === source)?.url);

  return (
    <>
      <p>
        <Link href="/">← Portfolio</Link>
      </p>
      <div className="topbar">
        <div>
          <h1>
            {c.name} <span className="muted">· {c.symbol} · {c.exchange}</span>
          </h1>
          <div className="muted small">{c.positions.length ? c.positions.map((p) => p.portfolio).join(" · ") : "Watchlist"} · prices updated {updatedAt(c.generated_at)}{prices === "updating" && " · getting the latest…"}{prices === "failed" && " · couldn't get newer ones"}</div>
        </div>
      </div>

      <div className="grid two">
        <div>
          <div className="card">
            <StockChart key={c.id} c={c} />
            {q?.low_52w != null && (
              <div style={{ marginTop: 12 }}>
                <div className="small muted" style={{ display: "flex", justifyContent: "space-between" }}>
                  <span>52w low {money(q.low_52w, c.currency)}</span>
                  <span>
                    1M <span className={tone(q.change_1m_pct)}>{pct(q.change_1m_pct ?? null, 1)}</span> · YTD <span className={tone(q.change_ytd_pct)}>{pct(q.change_ytd_pct ?? null, 1)}</span>
                  </span>
                  <span>52w high {money(q.high_52w, c.currency)}</span>
                </div>
                <RangeBar low={q.low_52w} high={q.high_52w} value={c.price} />
              </div>
            )}
          </div>

          {(ins?.mode === "ai" || ins?.headline || (ins?.key_points?.length ?? 0) > 0 || (ins?.red_flags?.length ?? 0) > 0 || (ins?.watch?.length ?? 0) > 0) && (
          <div className="card">
            <h2>
              {ins?.mode === "ai" ? "AI insight" : "Highlights"}{" "}
              <span className="muted small">
                ({ins?.model ?? "none"}
                {ins?.as_of ? `, written ${shortDate(ins.as_of)}` : ""})
              </span>
            </h2>
            {ins?.mode === "ai" && ins.as_of && newerDocs(c, ins.as_of).length > 0 && (
              <p className="banner">
                <b>Doesn&apos;t cover the latest documents:</b>{" "}
                {newerDocs(c, ins.as_of)
                  .map((d) => `${d.title} (${shortDate(d.date)})`)
                  .join(", ")}
              </p>
            )}
            {!ins ? (
              <p className="muted">No insight yet.</p>
            ) : (
              <>
                <p style={{ fontSize: 16 }}>
                  {ins.sentiment && <span className={`dot ${ins.sentiment}`} />}
                  <b>{ins.headline}</b>
                </p>
                {ins.thesis_change && (
                  <p className="banner">
                    <b>Possible thesis change:</b> {ins.thesis_note}
                  </p>
                )}
                {(ins.key_points ?? []).map((p, i) => (
                  <div className="snippet" key={i}>
                    <p>
                      {p.topic && <span className="chip">{label(p.topic)}</span>}
                      <span className="chip">
                        {docLink(p.source) ? <a href={docLink(p.source)} target="_blank" rel="noreferrer">{SOURCE_LABEL[p.source] ?? p.source}</a> : SOURCE_LABEL[p.source] ?? p.source}
                      </span>
                      {p.point}
                    </p>
                    {p.quote && <blockquote>“{p.quote}”</blockquote>}
                  </div>
                ))}
                {ins.red_flags.length > 0 && (
                  <>
                    <h3 style={{ marginTop: 14 }}>{ins.mode === "ai" ? "Red flags" : "Possible red flags (keyword match)"}</h3>
                    <ul>{ins.red_flags.map((f, i) => <li key={i}>{f}</li>)}</ul>
                  </>
                )}
                {(ins.watch?.length ?? 0) > 0 && (
                  <>
                    <h3>{ins.mode === "ai" ? "Watch next" : "Recent insider / promoter filings"}</h3>
                    <ul>{ins.watch!.map((f, i) => <li key={i}>{f}</li>)}</ul>
                  </>
                )}
              </>
            )}
          </div>
          )}

          <DocumentsCard docs={c.documents} active={docTab} setActive={setDocTab} label={label} notes={c.notes} />
        </div>

        <div>
          {c.positions.length === 0 ? (
            <div className="card">
              <h2>On your watchlist</h2>
              <p className="muted" style={{ margin: 0 }}>{c.watching ? `Added ${shortDate(c.watching)}. ` : ""}You don&apos;t own this stock, so it isn&apos;t part of your totals.</p>
            </div>
          ) : (
          <div className="card">
            <h2>{c.positions.length > 1 ? `Your position (${c.positions.length} portfolios)` : "Your position"}</h2>
            <dl className="kv">
              <dt>Quantity</dt>
              <dd>{qty(c.quantity)}</dd>
              <dt>Avg cost{c.avg_cost_approx ? " (≈ via today's FX)" : ""}</dt>
              <dd>{money(c.avg_cost_local, c.currency)}</dd>
              <dt>Cost basis</dt>
              <dd>{money(c.cost_usd)}</dd>
              <dt>Value</dt>
              <dd>{money(c.value_usd)}</dd>
              <dt>Total gain/loss</dt>
              <dd className={tone(c.gain_usd)}>
                {signedMoney(c.gain_usd)} ({pct(c.gain_pct)})
              </dd>
              <dt>Day change</dt>
              <dd className={tone(c.day_change_usd)}>{signedMoney(c.day_change_usd)}</dd>
              <dt>Weight (all portfolios)</dt>
              <dd>{c.weight_pct == null ? "—" : `${c.weight_pct.toFixed(2)}%`}</dd>
              {c.first_buy && (
                <>
                  <dt>First buy</dt>
                  <dd>{c.first_buy}</dd>
                </>
              )}
            </dl>
            {c.positions.length > 1 && (
              <table className="small" style={{ marginTop: 12 }}>
                <thead>
                  <tr>
                    <th>Portfolio</th>
                    <th>Qty</th>
                    <th>Gain/loss</th>
                    <th>Weight</th>
                  </tr>
                </thead>
                <tbody>
                  {c.positions.map((p) => (
                    <tr key={p.portfolio} style={{ cursor: "default" }}>
                      <td>{p.portfolio}</td>
                      <td>{qty(p.quantity)}</td>
                      <td className={tone(p.gain_usd)}>
                        {signedMoney(p.gain_usd)} <span className="small">({pct(p.gain_pct)})</span>
                      </td>
                      <td>{p.weight_pct == null ? "—" : `${p.weight_pct.toFixed(1)}%`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {c.lots.length > 0 && (
              <details style={{ marginTop: 10 }}>
                <summary className="small">{c.lots.length} transactions</summary>
                <table className="small">
                  <tbody>
                    {[...c.lots].reverse().map((l, i) => (
                      <tr key={i}>
                        <td>{l.date || "—"}</td>
                        {c.positions.length > 1 && <td>{l.portfolio}</td>}
                        <td>{l.type === "UNTRACKED" || l.type === "OPENING" ? "Untracked lot" : l.type}</td>
                        <td>{qty(l.shares)}</td>
                        <td>{money(l.price, c.currency)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </details>
            )}
          </div>
          )}

          <div className="card">
            <h2>Latest news</h2>
            {c.news.length === 0 && <p className="muted">No recent news found.</p>}
            <ul className="list">
              {c.news.map((n, i) => (
                <li key={i}>
                  {safeUrl(n.url) ? <a href={safeUrl(n.url)} target="_blank" rel="noreferrer noopener">{n.title}</a> : n.title}
                  <div className="muted small">
                    {n.source} · {ago(n.published)}
                  </div>
                </li>
              ))}
            </ul>
          </div>

          {c.filings.length > 0 && (
            <div className="card">
              <h2>Exchange filings</h2>
              <ul className="list">
                {c.filings.slice(0, 15).map((f, i) => (
                  <li key={i}>
                    {f.kind === "insider" && <span className="chip warn">Insider/SAST</span>}
                    {safeUrl(f.url) ? <a href={safeUrl(f.url)} target="_blank" rel="noreferrer noopener">{f.title}</a> : f.title}
                    <div className="muted small">
                      {f.date} · {f.subcategory}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
    </>
  );
}

function DocumentsCard({ docs, active, setActive, label, notes }: { docs: Doc[]; active: number; setActive: (n: number) => void; label: (t: string) => string; notes: string[] }) {
  const [showAll, setShowAll] = useState(false);
  const doc = docs[active];
  const snippets = doc?.snippets ?? [];
  return (
    <div className="card">
      <h2>Transcripts, results & reports</h2>
      {notes.map((n) => (
        <p key={n} className="muted small">{n}</p>
      ))}
      {docs.length === 0 ? (
        <p className="muted">No documents found.</p>
      ) : (
        <>
          <div className="tabs">
            {docs.map((d, i) => (
              <button key={i} className={`tab ${i === active ? "active" : ""}`} onClick={() => { setActive(i); setShowAll(false); }}>
                {d.title}
              </button>
            ))}
          </div>
          <p className="small">
            {doc.date} · {doc.source} ·{" "}
            {safeUrl(doc.url) && <a href={safeUrl(doc.url)} target="_blank" rel="noreferrer noopener">Open original ↗</a>}
          </p>
          {doc.note && <p className="muted">{doc.note}</p>}
          {snippets.slice(0, showAll ? undefined : 6).map((s, i) => (
            <div className="snippet" key={i}>
              <p>{s.text}</p>
              {s.tags.map((t) => (
                <span key={t} className={`chip ${t}`}>{label(t)}</span>
              ))}
            </div>
          ))}
          {snippets.length > 6 && (
            <button className="btn" onClick={() => setShowAll(!showAll)}>
              {showAll ? "Show fewer" : `Show all ${snippets.length} snippets`}
            </button>
          )}
        </>
      )}
    </div>
  );
}
