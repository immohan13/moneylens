"use client";

import { ArrowLeft, CheckCircle2, FileUp, Loader2, ShieldCheck, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { ZerodhaSync } from "@/components/ZerodhaSync";
import { loadPortfolio } from "@/lib/data";
import { cn } from "@/lib/utils";

type Preview = {
  portal: string;
  portal_label: string;
  kind: "holdings" | "transactions";
  columns: string[];
  mapping: Record<string, string>;
  records: Record<string, string | number | null>[];
  total: number;
  skipped: number;
  warnings: string[];
  needs_mapping: boolean;
  fields: string[];
  profiles: { key: string; label: string; kind: string }[];
};

const API_HEADERS = { "Content-Type": "application/json", "X-MoneyLens": "1" };
const FIELD_LABEL: Record<string, string> = {
  symbol: "Symbol / ticker", isin: "ISIN", name: "Name", exchange: "Exchange", quantity: "Quantity", avg_cost: "Average cost",
  cost_total: "Total cost", currency: "Currency", date: "Date", side: "Buy / sell", price: "Price", amount: "Amount",
};
const SOURCES = ["Zerodha", "Groww", "Google Finance", "Fidelity", "Schwab", "Robinhood", "Interactive Brokers", "Any CSV / JSON"];

async function toBase64(file: File) {
  const buf = new Uint8Array(await file.arrayBuffer());
  let s = "";
  for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode(...buf.subarray(i, i + 0x8000));
  return btoa(s);
}

const fmt = (v: unknown) => (v == null || v === "" ? "—" : typeof v === "number" ? v.toLocaleString("en-US", { maximumFractionDigits: 4 }) : String(v));

export default function ImportPage() {
  const [apiOk, setApiOk] = useState<boolean | null>(null);
  const [file, setFile] = useState<{ name: string; data: string } | null>(null);
  const [portal, setPortal] = useState("auto");
  const [kind, setKind] = useState<"" | "holdings" | "transactions">("");
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [portfolio, setPortfolio] = useState("");
  const [existing, setExisting] = useState<string[]>([]);
  const [job, setJob] = useState<{ state: string; message: string } | null>(null);
  const [drag, setDrag] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    fetch("/api/ping", { headers: API_HEADERS }).then((r) => setApiOk(r.ok)).catch(() => setApiOk(false));
    loadPortfolio().then((p) => setExisting(p.portfolios)).catch(() => {});
  }, []);

  const runPreview = useCallback(async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const r = await fetch("/api/import/preview", {
        method: "POST",
        headers: API_HEADERS,
        body: JSON.stringify({ filename: file.name, data: file.data, portal, kind: kind || undefined, mapping }),
      });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error ?? r.statusText);
      setPreview(j);
    } catch (e) {
      setError(String(e instanceof Error ? e.message : e));
      setPreview(null);
    } finally {
      setBusy(false);
    }
  }, [file, portal, kind, mapping]);

  useEffect(() => {
    runPreview();
  }, [runPreview]);

  const pick = async (f: File | undefined) => {
    if (!f) return;
    if (f.size > 15 * 1024 * 1024) return setError("File too large (15 MB max)");
    setPortal("auto");
    setKind("");
    setMapping({});
    setJob(null);
    setFile({ name: f.name, data: await toBase64(f) });
  };

  const doImport = async () => {
    if (!file || !preview) return;
    setBusy(true);
    setError(null);
    try {
      const r = await fetch("/api/import/commit", {
        method: "POST",
        headers: API_HEADERS,
        body: JSON.stringify({ filename: file.name, data: file.data, portal, kind: kind || undefined, mapping, portfolio: portfolio.trim() }),
      });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error ?? r.statusText);
      const saved = Object.values(j.written as Record<string, number>).reduce((a, b) => a + b, 0);
      setJob({ state: "running", message: `Saved ${saved} rows. Refreshing prices and filings for ${j.symbols} symbols…` });
    } catch (e) {
      setError(String(e instanceof Error ? e.message : e));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (job?.state !== "running") return;
    const t = setInterval(async () => {
      const r = await fetch("/api/import/status", { headers: API_HEADERS }).then((x) => x.json()).catch(() => null);
      if (r && r.state !== "running") setJob(r);
    }, 2000);
    return () => clearInterval(t);
  }, [job?.state]);

  const validName = /^[\w .&()'-]{1,40}$/.test(portfolio.trim());
  const cols = preview ? preview.fields.filter((f) => preview.records.some((r) => r[f] != null && r[f] !== "")) : [];

  return (
    <>
      <p className="mb-4">
        <Link href="/" className="inline-flex items-center gap-1.5 text-sm font-medium">
          <ArrowLeft size={15} /> Back to dashboard
        </Link>
      </p>

      <header className="mb-5 rounded-3xl bg-gradient-to-br from-indigo-700 via-violet-700 to-fuchsia-700 px-6 py-6 text-white shadow-lg shadow-indigo-500/25">
        <div className="text-xs font-semibold tracking-widest text-white/85 uppercase">Import portfolio</div>
        <h1 className="mt-1 text-2xl font-bold">Bring your holdings from any broker</h1>
        <div className="mt-3 flex flex-wrap gap-1.5">
          {SOURCES.map((s) => (
            <span key={s} className="rounded-full bg-white/15 px-2.5 py-0.5 text-xs font-medium ring-1 ring-white/25">
              {s}
            </span>
          ))}
        </div>
      </header>

      {apiOk === false && (
        <div className="card">
          <h2 className="flex items-center gap-2">
            <TriangleAlert size={18} className="text-amber-500" /> Import needs the local server
          </h2>
          <p className="muted">
            Start the dashboard with <code>.\run.ps1 -ServeOnly</code> (it serves the import API on this computer only), or use the command line:
          </p>
          <pre className="mt-2 overflow-x-auto rounded-xl bg-chip p-3 text-xs">python -m pipeline.importer path\to\export.csv --portfolio &quot;My Broker&quot; --dry-run</pre>
        </div>
      )}

      {apiOk && <ZerodhaSync portfolios={existing} />}

      {apiOk && (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_320px]">
          <div className="min-w-0">
            <div
              role="button"
              tabIndex={0}
              onClick={() => inputRef.current?.click()}
              onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && inputRef.current?.click()}
              onDragOver={(e) => {
                e.preventDefault();
                setDrag(true);
              }}
              onDragLeave={() => setDrag(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDrag(false);
                pick(e.dataTransfer.files?.[0]);
              }}
              className={cn(
                "mb-5 flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed px-6 py-10 text-center transition",
                drag ? "border-indigo-500 bg-indigo-50 dark:bg-indigo-500/10" : "border-line bg-card hover:border-indigo-300",
              )}
            >
              <div className="grid size-12 place-items-center rounded-xl bg-gradient-to-br from-indigo-600 to-violet-600 text-white shadow-md">
                <FileUp size={22} />
              </div>
              <div className="font-semibold">{file ? file.name : "Drop an export file here, or click to choose"}</div>
              <div className="text-xs text-muted">CSV, XLSX or JSON · up to 15 MB</div>
              <input ref={inputRef} type="file" accept=".csv,.xlsx,.xlsm,.json,.txt" className="hidden" onChange={(e) => pick(e.target.files?.[0])} />
            </div>

            {error && <div className="banner">{error}</div>}

            {preview && (
              <div className="card">
                <div className="topbar">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 style={{ margin: 0 }}>Preview</h2>
                    <Badge tone={preview.portal === "generic" ? "amber" : "teal"}>{preview.portal_label}</Badge>
                    <Badge tone="indigo">{preview.kind}</Badge>
                  </div>
                  <span className="text-sm text-muted">
                    {preview.total} rows{preview.skipped ? ` · ${preview.skipped} skipped (cash, totals, non-stock or blank)` : ""}
                  </span>
                </div>
                {preview.warnings.length > 0 && (
                  <ul className="mb-3 rounded-xl bg-amber-50 p-3 text-sm text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
                    {preview.warnings.map((w) => (
                      <li key={w}>• {w}</li>
                    ))}
                  </ul>
                )}
                {preview.records.length > 0 && (
                  <div className="table-wrap" style={{ maxHeight: 420, overflowY: "auto" }}>
                    <table className="static">
                      <thead>
                        <tr>
                          {cols.map((c) => (
                            <th key={c} className={c === "symbol" || c === "name" ? "left" : ""}>
                              {FIELD_LABEL[c] ?? c}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {preview.records.map((r, i) => (
                          <tr key={i}>
                            {cols.map((c) => (
                              <td key={c} className={c === "symbol" || c === "name" ? "left" : ""}>
                                {c === "side" ? <Badge tone={r[c] === "BUY" ? "teal" : "rose"}>{fmt(r[c])}</Badge> : fmt(r[c])}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                {preview.total > preview.records.length && <p className="small muted mt-2">Showing the first {preview.records.length} of {preview.total} rows.</p>}
              </div>
            )}
          </div>

          <aside className="flex flex-col gap-5">
            <div className="card" style={{ marginBottom: 0 }}>
              <h2>1. Source</h2>
              <select className="search w-full" value={portal} onChange={(e) => setPortal(e.target.value)} disabled={!file}>
                <option value="auto">Auto-detect</option>
                {preview?.profiles.map((p) => (
                  <option key={p.key} value={p.key}>
                    {p.label}
                  </option>
                ))}
              </select>
              {preview?.portal === "generic" && (
                <select className="search mt-2 w-full" value={kind || preview.kind} onChange={(e) => setKind(e.target.value as "holdings" | "transactions")}>
                  <option value="holdings">Holdings (current positions)</option>
                  <option value="transactions">Transactions (buys and sells)</option>
                </select>
              )}
            </div>

            {preview && (
              <details className="card" style={{ marginBottom: 0 }} open={preview.needs_mapping || preview.portal === "generic"}>
                <summary className="cursor-pointer font-semibold">2. Column mapping</summary>
                <div className="mt-3 flex flex-col gap-2">
                  {preview.fields.map((f) => (
                    <label key={f} className="grid grid-cols-[110px_1fr] items-center gap-2 text-sm">
                      <span className="text-muted">{FIELD_LABEL[f] ?? f}</span>
                      <select className="search" style={{ minWidth: 0 }} value={mapping[f] ?? preview.mapping[f] ?? ""} onChange={(e) => setMapping((m) => ({ ...m, [f]: e.target.value }))}>
                        <option value="">—</option>
                        {preview.columns.filter(Boolean).map((c) => (
                          <option key={c} value={c}>
                            {c}
                          </option>
                        ))}
                      </select>
                    </label>
                  ))}
                </div>
              </details>
            )}

            <div className="card" style={{ marginBottom: 0 }}>
              <h2>3. Portfolio</h2>
              <input className="search w-full" style={{ minWidth: 0 }} list="portfolios" placeholder="e.g. Fidelity, Zerodha" value={portfolio} onChange={(e) => setPortfolio(e.target.value)} />
              <datalist id="portfolios">
                {existing.map((p) => (
                  <option key={p} value={p} />
                ))}
              </datalist>
              <p className="small muted mt-2">
                {existing.includes(portfolio.trim()) ? "Replaces this portfolio's existing rows (a backup is kept in .cache/backups)." : "Creates a new tab with this name."}
              </p>
              <button
                onClick={doImport}
                disabled={!preview || preview.needs_mapping || !preview.total || !validName || busy || job?.state === "running"}
                className="mt-3 inline-flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl bg-gradient-to-br from-indigo-600 to-violet-600 px-4 py-2.5 font-semibold text-white shadow-md shadow-indigo-500/30 transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {busy || job?.state === "running" ? <Loader2 size={16} className="animate-spin" /> : null}
                Import {preview?.total ? `${preview.total} rows` : ""}
              </button>
              {job && (
                <div className={cn("mt-3 rounded-xl p-3 text-sm", job.state === "error" ? "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300" : "bg-chip")}>
                  {job.state === "done" ? (
                    <span className="inline-flex flex-wrap items-center gap-1.5">
                      <CheckCircle2 size={16} className="text-up" /> {job.message} <Link href="/">View dashboard →</Link>
                    </span>
                  ) : (
                    job.message
                  )}
                </div>
              )}
            </div>

            <p className="flex gap-2 text-xs text-muted">
              <ShieldCheck size={16} className="shrink-0 text-up" />
              Files are processed on this computer only. Only symbols, quantities, costs, dates and prices are kept; account numbers and other columns are discarded.
            </p>
          </aside>
        </div>
      )}
    </>
  );
}
