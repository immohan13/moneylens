"use client";

import { ArrowDown, ArrowLeft, ArrowUp, Car, Check, Home, Landmark, Loader2, Pencil, PiggyBank, Plus, RefreshCw, Search, Trash2, X } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";

type Holding = Record<string, string>;
type Txn = Record<string, string> & { id: string };
type PortfolioState = { name: string; holdings: Holding[]; transactions: Txn[] };
type Personal = {
  home?: { name?: string; purchase_price?: number; purchase_date?: string; down_payment?: number; estimates?: { source: string; value: number; as_of: string }[]; monthly_costs?: Record<string, number> };
  vehicles?: { name: string; purchase_price: number; purchase_date: string; loan?: string }[];
  loans?: { id?: string; name: string; secures?: string; original_amount: number; rate_pct: number; term_months: number; first_payment: string; payment: number; balance: number; balance_as_of?: string }[];
  deposits?: { name: string; amount: number; rate_pct: number; term_months: number; open_date: string; compounding?: string }[];
  depreciation_per_year?: number;
};
type State = { using_samples: boolean; portfolios: PortfolioState[]; personal: Personal | null };
type Job = { state: string; message: string; pending?: string[]; dirty?: boolean };
type SearchHit = { symbol: string; exchange: string; name: string; type: string };

const HEADERS = { "Content-Type": "application/json", "X-MoneyLens": "1" };

async function api<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(path, body === undefined ? { headers: HEADERS } : { method: "POST", headers: HEADERS, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error ?? r.statusText);
  return j as T;
}

const errText = (e: unknown) => String(e instanceof Error ? e.message : e);
const today = () => {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
};
const input = "w-full rounded-xl border border-line bg-card px-3 py-2 text-sm text-fg outline-none transition focus:border-indigo-400 focus:ring-2 focus:ring-indigo-500/20";
const btn = "inline-flex cursor-pointer items-center justify-center gap-1.5 rounded-xl px-3 py-2 text-sm font-semibold transition disabled:cursor-not-allowed disabled:opacity-60";
const primary = cn(btn, "bg-gradient-to-br from-indigo-600 to-violet-600 text-white shadow-md shadow-indigo-500/25 hover:brightness-110");
const ghost = cn(btn, "border border-line bg-card text-fg hover:bg-chip");
const iconBtn = "inline-grid size-8 cursor-pointer place-items-center rounded-lg text-muted transition hover:bg-chip hover:text-fg disabled:cursor-not-allowed disabled:opacity-30";

function Field({ label, hint, children, className }: { label: string; hint?: string; children: React.ReactNode; className?: string }) {
  return (
    <label className={cn("flex flex-col gap-1 text-sm", className)}>
      <span className="font-medium text-muted">{label}</span>
      {children}
      {hint && <span className="text-xs text-muted">{hint}</span>}
    </label>
  );
}

function ErrorNote({ error }: { error: string | null }) {
  return error ? <p className="mt-3 rounded-xl bg-rose-50 p-2.5 text-sm text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{error}</p> : null;
}

// ---------- symbol search ----------

function SymbolSearch({ onPick }: { onPick: (h: SearchHit) => void }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => {
    clearTimeout(timer.current);
    if (q.trim().length < 2) {
      setHits([]);
      return;
    }
    timer.current = setTimeout(async () => {
      setBusy(true);
      try {
        setHits((await api<{ results: SearchHit[] }>(`/api/manage/search?q=${encodeURIComponent(q.trim())}`)).results);
      } catch {
        setHits([]);
      } finally {
        setBusy(false);
      }
    }, 350);
  }, [q]);
  return (
    <div className="relative">
      <Search size={15} className="pointer-events-none absolute top-2.5 left-3 text-muted" />
      <input
        className={cn(input, "pl-9")}
        placeholder="Search company or ticker (e.g. Apple, INFY, Reliance)"
        value={q}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
      />
      {busy && <Loader2 size={15} className="absolute top-2.5 right-3 animate-spin text-muted" />}
      {open && hits.length > 0 && (
        <ul className="absolute z-20 mt-1 max-h-72 w-full overflow-auto rounded-xl border border-line bg-card p-1 shadow-lg">
          {hits.map((h) => (
            <li key={`${h.exchange}:${h.symbol}`}>
              <button
                type="button"
                className="flex w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm hover:bg-chip"
                onMouseDown={() => {
                  onPick(h);
                  setQ("");
                  setOpen(false);
                }}
              >
                <span className="w-28 shrink-0 font-semibold">{h.symbol}</span>
                <span className="min-w-0 flex-1 truncate text-muted">{h.name}</span>
                <Badge tone={h.exchange === "US" ? "indigo" : "amber"}>{h.exchange}</Badge>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ---------- holding form ----------

type AssetKind = "stock" | "commodity" | "fund" | "cash";
const kindOf = (h?: Holding): AssetKind => (h?.exchange === "COMMODITY" ? "commodity" : h?.exchange === "FUND" ? "fund" : h?.exchange === "CASH" ? "cash" : "stock");
const KIND_LABEL: Record<AssetKind, string> = { stock: "Stock / ETF", commodity: "Gold / commodity", fund: "Fund / 401k", cash: "Cash" };
const KIND_DEFAULTS: Record<AssetKind, Holding> = {
  stock: { exchange: "US" },
  commodity: { exchange: "COMMODITY", symbol: "GOLD", name: "Gold", yf_symbol: "GC=F", news_query: "gold price" },
  fund: { exchange: "FUND", proxy: "SPY" },
  cash: { exchange: "CASH", symbol: "CASH", name: "Cash" },
};

function HoldingForm({ portfolio, editing, onDone, onCancel }: { portfolio: string; editing?: Holding; onDone: (s: State) => void; onCancel: () => void }) {
  const [kind, setKind] = useState<AssetKind>(kindOf(editing));
  const [h, setH] = useState<Holding>(editing ?? KIND_DEFAULTS.stock);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: string) => setH((x) => ({ ...x, [k]: v }));
  const local = h.exchange === "NSE" || h.exchange === "BSE";

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const original = editing ? { portfolio, exchange: editing.exchange ?? "US", symbol: editing.symbol } : undefined;
      onDone((await api<{ state: State }>("/api/manage", { action: "holding.upsert", portfolio, holding: h, original })).state);
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };

  const text = (k: string, label: string, opts: { hint?: string; placeholder?: string; upper?: boolean; numeric?: boolean; className?: string } = {}) => (
    <Field label={label} hint={opts.hint} className={opts.className}>
      <input className={input} inputMode={opts.numeric ? "decimal" : undefined} placeholder={opts.placeholder} value={h[k] ?? ""} onChange={(e) => set(k, opts.upper ? e.target.value.toUpperCase() : e.target.value)} />
    </Field>
  );

  return (
    <div className="mb-4 rounded-2xl border border-indigo-200 bg-gradient-to-br from-indigo-50/70 to-transparent p-4 dark:border-indigo-500/30 dark:from-indigo-500/10">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="m-0 font-semibold">{editing ? `Edit ${editing.symbol}` : `Add holding to ${portfolio}`}</h3>
        <button className={iconBtn} onClick={onCancel} aria-label="Cancel">
          <X size={16} />
        </button>
      </div>
      {!editing && (
        <div className="mb-3 flex flex-wrap gap-1.5">
          {(Object.keys(KIND_LABEL) as AssetKind[]).map((k) => (
            <button
              key={k}
              className={cn("cursor-pointer rounded-full px-3 py-1 text-xs font-semibold ring-1 transition", kind === k ? "bg-indigo-500 text-white ring-indigo-500" : "bg-card text-muted ring-line hover:text-fg")}
              onClick={() => {
                setKind(k);
                setH(KIND_DEFAULTS[k]);
              }}
            >
              {KIND_LABEL[k]}
            </button>
          ))}
        </div>
      )}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {kind === "stock" && (
          <>
            {!editing && (
              <div className="sm:col-span-2">
                <SymbolSearch onPick={(s) => setH((x) => ({ ...x, symbol: s.symbol, exchange: s.exchange, name: s.name }))} />
              </div>
            )}
            {text("symbol", "Symbol", { placeholder: "AAPL", upper: true })}
            <Field label="Exchange">
              <select className={input} value={h.exchange ?? "US"} onChange={(e) => set("exchange", e.target.value)}>
                <option value="US">US (NYSE / Nasdaq)</option>
                <option value="NSE">India NSE</option>
                <option value="BSE">India BSE (numeric code)</option>
              </select>
            </Field>
            {text("name", "Name", { className: "sm:col-span-2" })}
            {text("quantity", "Quantity", { numeric: true })}
            {text("avg_cost", `Average cost per share (${local ? "INR" : "USD"})`, { numeric: true })}
          </>
        )}
        {kind === "commodity" && (
          <>
            {text("name", "Name", { placeholder: "Gold (1 oz bars)" })}
            {text("symbol", "Short code", { placeholder: "GOLD", upper: true })}
            {text("yf_symbol", "Price ticker", { hint: "Yahoo Finance: GC=F gold, SI=F silver, PL=F platinum (per oz)" })}
            {text("quantity", "Quantity (oz)", { numeric: true })}
            {text("avg_cost", "Average cost per unit (USD)", { numeric: true })}
            {text("news_query", "News search", { hint: "Optional" })}
          </>
        )}
        {kind === "fund" && (
          <>
            {text("name", "Fund name", { placeholder: "Target Date 2050 Trust", className: "sm:col-span-2" })}
            {text("symbol", "Short code", { hint: "Your label, e.g. TDF-2050", upper: true })}
            {text("quantity", "Units", { numeric: true })}
            {text("cost_basis_usd", "Total cost basis (USD)", { numeric: true })}
            {text("price", "Current unit price (USD)", { hint: "From your statement; update it occasionally", numeric: true })}
            {text("prev_close", "Previous close", { hint: "Optional, for day change", numeric: true })}
            {text("contrib_start", "Contributions since", { hint: "YYYY-MM; enables XIRR for regular contributions", placeholder: "2024-06" })}
            {text("proxy", "1Y benchmark", { hint: "Stand-in ticker for 1-year return, e.g. SPY", upper: true })}
          </>
        )}
        {kind === "cash" && (
          <>
            {text("name", "Name", { placeholder: "High-yield savings" })}
            {text("symbol", "Short code", { upper: true })}
            {text("quantity", "Amount (USD)", { numeric: true })}
          </>
        )}
        {(kind === "stock" || kind === "commodity") && (
          <Field label="First purchase date" hint="Optional; enables approximate XIRR without transactions">
            <input className={input} type="date" max={today()} value={h.first_buy ?? ""} onChange={(e) => set("first_buy", e.target.value)} />
          </Field>
        )}
      </div>

      <ErrorNote error={error} />
      <div className="mt-4 flex justify-end gap-2">
        <button className={ghost} onClick={onCancel}>
          Cancel
        </button>
        <button className={primary} onClick={save} disabled={busy}>
          {busy ? <Loader2 size={15} className="animate-spin" /> : <Check size={15} />} {editing ? "Save" : "Add"}
        </button>
      </div>
    </div>
  );
}

// ---------- transaction form ----------

function TxnForm({ portfolio, onDone, onCancel }: { portfolio: string; onDone: (s: State) => void; onCancel: () => void }) {
  const [t, setT] = useState<Record<string, string>>({ type: "BUY", exchange: "US", date: today() });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: string) => setT((x) => ({ ...x, [k]: v }));
  const local = t.exchange === "NSE" || t.exchange === "BSE";
  const total = Number(t.shares) * Number(t.price);
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      onDone((await api<{ state: State }>("/api/manage", { action: "txn.add", portfolio, txn: t })).state);
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="mb-4 rounded-2xl border border-teal-200 bg-gradient-to-br from-teal-50/70 to-transparent p-4 dark:border-teal-500/30 dark:from-teal-500/10">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="m-0 font-semibold">Add transaction to {portfolio}</h3>
        <button className={iconBtn} onClick={onCancel} aria-label="Cancel">
          <X size={16} />
        </button>
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="col-span-2 sm:col-span-4">
          <SymbolSearch onPick={(s) => setT((x) => ({ ...x, symbol: s.symbol, exchange: s.exchange, name: s.name }))} />
        </div>
        <Field label="Symbol">
          <input className={input} value={t.symbol ?? ""} onChange={(e) => set("symbol", e.target.value.toUpperCase())} />
        </Field>
        <Field label="Exchange">
          <select className={input} value={t.exchange} onChange={(e) => set("exchange", e.target.value)}>
            <option value="US">US</option>
            <option value="NSE">NSE</option>
            <option value="BSE">BSE</option>
          </select>
        </Field>
        <Field label="Type">
          <div className="grid grid-cols-2 gap-1 rounded-xl border border-line bg-card p-1">
            {(["BUY", "SELL"] as const).map((s) => (
              <button key={s} type="button" className={cn("cursor-pointer rounded-lg py-1 text-xs font-bold", t.type === s ? (s === "BUY" ? "bg-emerald-500 text-white" : "bg-rose-500 text-white") : "text-muted")} onClick={() => set("type", s)}>
                {s}
              </button>
            ))}
          </div>
        </Field>
        <Field label="Date">
          <input className={input} type="date" max={today()} value={t.date} onChange={(e) => set("date", e.target.value)} />
        </Field>
        <Field label="Shares">
          <input className={input} inputMode="decimal" value={t.shares ?? ""} onChange={(e) => set("shares", e.target.value)} />
        </Field>
        <Field label={`Price (${local ? "INR" : "USD"})`}>
          <input className={input} inputMode="decimal" value={t.price ?? ""} onChange={(e) => set("price", e.target.value)} />
        </Field>
        <div className="col-span-2 flex items-end justify-end text-sm font-medium text-muted">
          {Number.isFinite(total) && total > 0 && `Total ${local ? "₹" : "$"}${total.toLocaleString("en-US", { maximumFractionDigits: 2 })}`}
        </div>
      </div>
      <p className="mt-2 text-xs text-muted">If this stock is also listed under Holdings in this portfolio, its quantity is adjusted automatically.</p>
      <ErrorNote error={error} />
      <div className="mt-4 flex justify-end gap-2">
        <button className={ghost} onClick={onCancel}>
          Cancel
        </button>
        <button className={primary} onClick={save} disabled={busy}>
          {busy ? <Loader2 size={15} className="animate-spin" /> : <Check size={15} />} Add
        </button>
      </div>
    </div>
  );
}

// ---------- portfolios panel ----------

const EXCH_TONE: Record<string, "indigo" | "amber" | "violet" | "teal" | "slate"> = { US: "indigo", NSE: "amber", BSE: "amber", FUND: "violet", COMMODITY: "teal", CASH: "slate" };

function PortfoliosPanel({ state, setState, flash }: { state: State; setState: (s: State) => void; flash: (m: string, err?: boolean) => void }) {
  const [selected, setSelected] = useState<string | null>(state.portfolios[0]?.name ?? null);
  const [newName, setNewName] = useState("");
  const [renaming, setRenaming] = useState<string | null>(null);
  const [form, setForm] = useState<"holding" | "txn" | { edit: Holding } | null>(null);
  const p = state.portfolios.find((x) => x.name === selected) ?? state.portfolios[0];

  const run = async (body: Record<string, unknown>, ok?: string) => {
    try {
      const r = await api<{ state: State }>("/api/manage", body);
      setState(r.state);
      if (ok) flash(ok);
      return true;
    } catch (e) {
      flash(errText(e), true);
      return false;
    }
  };

  const move = (i: number, d: number) => {
    const order = state.portfolios.map((x) => x.name);
    [order[i], order[i + d]] = [order[i + d], order[i]];
    run({ action: "portfolio.reorder", order }, "Order saved");
  };

  const count = (x: PortfolioState) => new Set([...x.holdings.map((h) => h.symbol), ...x.transactions.map((t) => t.Ticker.split(":").pop())]).size;

  return (
    <div className="grid gap-5 lg:grid-cols-[270px_minmax(0,1fr)]">
      <aside className="card h-fit" style={{ marginBottom: 0 }}>
        <h2>Portfolios</h2>
        <ul className="flex flex-col gap-1">
          {state.portfolios.map((x, i) => (
            <li key={x.name} className={cn("flex items-center gap-0.5 rounded-xl py-1 pr-1 pl-2.5 transition", p?.name === x.name ? "bg-gradient-to-r from-indigo-500/15 to-violet-500/10 ring-1 ring-indigo-300 dark:ring-indigo-500/40" : "hover:bg-chip")}>
              <button
                className="min-w-0 flex-1 cursor-pointer truncate py-1 text-left text-sm font-medium"
                onClick={() => {
                  setSelected(x.name);
                  setForm(null);
                  setRenaming(null);
                }}
              >
                {x.name}
                <span className="ml-1.5 text-xs text-muted">{count(x) || "empty"}</span>
              </button>
              <button className={iconBtn} disabled={i === 0} onClick={() => move(i, -1)} aria-label={`Move ${x.name} up`}>
                <ArrowUp size={14} />
              </button>
              <button className={iconBtn} disabled={i === state.portfolios.length - 1} onClick={() => move(i, 1)} aria-label={`Move ${x.name} down`}>
                <ArrowDown size={14} />
              </button>
            </li>
          ))}
        </ul>
        <form
          className="mt-3 flex gap-2"
          onSubmit={async (e) => {
            e.preventDefault();
            const name = newName.trim();
            if (await run({ action: "portfolio.create", name }, `Created ${name}`)) {
              setSelected(name);
              setNewName("");
              setForm("holding");
            }
          }}
        >
          <input className={input} placeholder="New portfolio name" value={newName} onChange={(e) => setNewName(e.target.value)} />
          <button className={cn(primary, "px-2.5")} disabled={!newName.trim()} aria-label="Create portfolio">
            <Plus size={16} />
          </button>
        </form>
        <p className="mt-2 text-xs text-muted">The order here is the dashboard tab order. Empty portfolios appear on the dashboard once they have a holding.</p>
      </aside>

      {p ? (
        <section className="card min-w-0" style={{ marginBottom: 0 }}>
          <div className="topbar">
            {renaming !== null ? (
              <form
                className="flex flex-1 flex-wrap gap-2"
                onSubmit={async (e) => {
                  e.preventDefault();
                  const name = renaming.trim();
                  if (await run({ action: "portfolio.rename", old: p.name, new: name }, "Renamed")) {
                    setSelected(name);
                    setRenaming(null);
                  }
                }}
              >
                <input className={cn(input, "max-w-xs")} autoFocus value={renaming} onChange={(e) => setRenaming(e.target.value)} />
                <button className={primary}>Save</button>
                <button type="button" className={ghost} onClick={() => setRenaming(null)}>
                  Cancel
                </button>
              </form>
            ) : (
              <h2 className="m-0 flex items-center gap-1 text-lg">
                {p.name}
                <button className={iconBtn} onClick={() => setRenaming(p.name)} aria-label="Rename portfolio">
                  <Pencil size={14} />
                </button>
              </h2>
            )}
            <div className="flex flex-wrap gap-2">
              <button className={ghost} onClick={() => setForm("txn")}>
                <Plus size={15} /> Transaction
              </button>
              <button className={primary} onClick={() => setForm("holding")}>
                <Plus size={15} /> Holding
              </button>
              <button
                className={cn(ghost, "text-rose-600")}
                onClick={async () => {
                  if (confirm(`Delete portfolio "${p.name}" with all its holdings and transactions?\nA backup is kept in .cache/backups.`)) {
                    if (await run({ action: "portfolio.delete", name: p.name }, `Deleted ${p.name}`)) setSelected(null);
                  }
                }}
                aria-label="Delete portfolio"
              >
                <Trash2 size={15} />
              </button>
            </div>
          </div>

          {form === "holding" && <HoldingForm key={`add-${p.name}`} portfolio={p.name} onCancel={() => setForm(null)} onDone={(s) => (setState(s), setForm(null), flash("Holding saved"))} />}
          {form === "txn" && <TxnForm key={`txn-${p.name}`} portfolio={p.name} onCancel={() => setForm(null)} onDone={(s) => (setState(s), setForm(null), flash("Transaction added"))} />}
          {form && typeof form === "object" && (
            <HoldingForm key={`edit-${form.edit.exchange}-${form.edit.symbol}`} portfolio={p.name} editing={form.edit} onCancel={() => setForm(null)} onDone={(s) => (setState(s), setForm(null), flash("Holding updated"))} />
          )}

          <h3 className="mt-2 mb-2 text-xs font-semibold tracking-wider text-muted uppercase">Holdings</h3>
          {p.holdings.length === 0 ? (
            <p className="text-sm text-muted">No holdings yet. Add one, or record transactions (positions are derived from them).</p>
          ) : (
            <div className="table-wrap">
              <table className="static">
                <thead>
                  <tr>
                    <th>Symbol</th>
                    <th className="left">Name</th>
                    <th>Type</th>
                    <th>Quantity</th>
                    <th>Avg cost</th>
                    <th>Cost basis</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {p.holdings.map((h) => {
                    const ex = h.exchange ?? "US";
                    return (
                      <tr key={`${ex}:${h.symbol}`}>
                        <td className="font-semibold">{h.symbol}</td>
                        <td className="left max-w-[260px] truncate">{h.name}</td>
                        <td>
                          <Badge tone={EXCH_TONE[ex] ?? "slate"}>{ex}</Badge>
                        </td>
                        <td>{h.quantity}</td>
                        <td>{h.avg_cost ? `${ex === "NSE" || ex === "BSE" ? "₹" : "$"}${Number(h.avg_cost).toLocaleString("en-US", { maximumFractionDigits: 2 })}` : "—"}</td>
                        <td>{h.cost_basis_usd ? `$${Number(h.cost_basis_usd).toLocaleString("en-US", { maximumFractionDigits: 0 })}` : "—"}</td>
                        <td className="whitespace-nowrap">
                          <button className={iconBtn} onClick={() => setForm({ edit: h })} aria-label={`Edit ${h.symbol}`}>
                            <Pencil size={14} />
                          </button>
                          <button
                            className={cn(iconBtn, "hover:text-rose-600")}
                            onClick={() => confirm(`Remove ${h.symbol} from ${p.name}?`) && run({ action: "holding.delete", portfolio: p.name, exchange: ex, symbol: h.symbol }, `Removed ${h.symbol}`)}
                            aria-label={`Remove ${h.symbol}`}
                          >
                            <Trash2 size={14} />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          <h3 className="mt-6 mb-2 text-xs font-semibold tracking-wider text-muted uppercase">Transactions</h3>
          {p.transactions.length === 0 ? (
            <p className="text-sm text-muted">No transactions. Add dated buys and sells for exact XIRR and lot history.</p>
          ) : (
            <div className="table-wrap" style={{ maxHeight: 360, overflowY: "auto" }}>
              <table className="static">
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Type</th>
                    <th className="left">Ticker</th>
                    <th>Shares</th>
                    <th>Price</th>
                    <th>Total</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {[...p.transactions].reverse().map((t) => (
                    <tr key={t.id}>
                      <td>{t.Date || "—"}</td>
                      <td>
                        <Badge tone={t.Type === "BUY" ? "teal" : t.Type === "SELL" ? "rose" : "slate"}>{t.Type}</Badge>
                      </td>
                      <td className="left font-semibold">{t.Ticker}</td>
                      <td>{t.Shares}</td>
                      <td>{t["Price Per Share (USD)"]}</td>
                      <td>{t["Total Cost (USD)"]}</td>
                      <td>
                        <button className={cn(iconBtn, "hover:text-rose-600")} onClick={() => confirm("Delete this transaction?") && run({ action: "txn.delete", id: t.id }, "Transaction deleted")} aria-label="Delete transaction">
                          <Trash2 size={14} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : (
        <div className="card text-muted">Create your first portfolio on the left (e.g. &quot;Brokerage&quot;, &quot;401k&quot;, &quot;India&quot;, &quot;Gold&quot;).</div>
      )}
    </div>
  );
}

// ---------- home & loans ----------

const num = (v: string) => (v.trim() === "" ? (undefined as unknown as number) : Number(v));

function PersonalPanel({ state, setState, flash }: { state: State; setState: (s: State) => void; flash: (m: string, err?: boolean) => void }) {
  const [p, setP] = useState<Personal>(() => structuredClone(state.personal ?? {}));
  const [busy, setBusy] = useState(false);
  const home = p.home;
  const loans = p.loans ?? [];
  const vehicles = p.vehicles ?? [];
  const deposits = p.deposits ?? [];
  const setHome = (k: string, v: unknown) => setP((x) => ({ ...x, home: { ...(x.home ?? {}), [k]: v } }));
  const setLoan = (i: number, k: string, v: unknown) => setP((x) => ({ ...x, loans: (x.loans ?? []).map((l, j) => (j === i ? { ...l, [k]: v } : l)) }));
  const setVeh = (i: number, k: string, v: unknown) => setP((x) => ({ ...x, vehicles: (x.vehicles ?? []).map((l, j) => (j === i ? { ...l, [k]: v } : l)) }));
  const setCd = (i: number, k: string, v: unknown) => setP((x) => ({ ...x, deposits: (x.deposits ?? []).map((d, j) => (j === i ? { ...d, [k]: v } : d)) }));
  // Must match the id derivation in pipeline.manage.personal_save for new loans.
  const loanIds = loans.map((l) => l.id ?? ((l.name || "loan").toLowerCase().replace(/[^a-z0-9_]/g, "_").slice(0, 20) || "loan"));

  const save = async () => {
    setBusy(true);
    try {
      const r = await api<{ state: State }>("/api/manage", { action: "personal.save", personal: p });
      setState(r.state);
      setP(structuredClone(r.state.personal ?? {}));
      flash("Saved home, loans, vehicles and CDs");
    } catch (e) {
      flash(errText(e), true);
    } finally {
      setBusy(false);
    }
  };

  const heading = (icon: React.ReactNode, title: string, action?: React.ReactNode) => (
    <div className="topbar">
      <h2 className="m-0 flex items-center gap-2">
        <span className="grid size-8 place-items-center rounded-lg bg-gradient-to-br from-indigo-600 to-violet-600 text-white">{icon}</span>
        {title}
      </h2>
      {action}
    </div>
  );

  return (
    <div className="flex flex-col gap-5">
      <div className="card" style={{ marginBottom: 0 }}>
        {heading(
          <Home size={16} />,
          "Home",
          home ? (
            <button className={cn(ghost, "text-rose-600")} onClick={() => setP((x) => ({ ...x, home: undefined }))}>
              <Trash2 size={14} /> Remove
            </button>
          ) : (
            <button className={primary} onClick={() => setP((x) => ({ ...x, home: { name: "Home", estimates: [], monthly_costs: {} } }))}>
              <Plus size={15} /> Add home
            </button>
          ),
        )}
        {!home && <p className="text-sm text-muted">No home added. With one, a Home tab shows value, equity and mortgage progress.</p>}
        {home && (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="Name">
              <input className={input} value={home.name ?? ""} onChange={(e) => setHome("name", e.target.value)} />
            </Field>
            <Field label="Purchase price ($)">
              <input className={input} inputMode="decimal" value={home.purchase_price ?? ""} onChange={(e) => setHome("purchase_price", num(e.target.value))} />
            </Field>
            <Field label="Purchase date">
              <input className={input} type="date" max={today()} value={home.purchase_date ?? ""} onChange={(e) => setHome("purchase_date", e.target.value)} />
            </Field>
            <Field label="Down payment ($)">
              <input className={input} inputMode="decimal" value={home.down_payment ?? ""} onChange={(e) => setHome("down_payment", num(e.target.value))} />
            </Field>
            <div className="sm:col-span-2">
              <div className="mb-1 text-sm font-medium text-muted">Value estimates (the average is used)</div>
              {(home.estimates ?? []).map((e, i) => (
                <div key={i} className="mb-2 grid grid-cols-[1fr_1fr_1fr_auto] gap-2">
                  <input className={input} placeholder="Zillow" value={e.source} onChange={(ev) => setHome("estimates", home.estimates!.map((x, j) => (j === i ? { ...x, source: ev.target.value } : x)))} />
                  <input className={input} placeholder="Value" inputMode="decimal" value={e.value ?? ""} onChange={(ev) => setHome("estimates", home.estimates!.map((x, j) => (j === i ? { ...x, value: num(ev.target.value) } : x)))} />
                  <input className={input} type="date" value={e.as_of ?? ""} onChange={(ev) => setHome("estimates", home.estimates!.map((x, j) => (j === i ? { ...x, as_of: ev.target.value } : x)))} />
                  <button className={iconBtn} onClick={() => setHome("estimates", home.estimates!.filter((_, j) => j !== i))} aria-label="Remove estimate">
                    <X size={14} />
                  </button>
                </div>
              ))}
              <button className={ghost} onClick={() => setHome("estimates", [...(home.estimates ?? []), { source: "", value: undefined as unknown as number, as_of: today() }])}>
                <Plus size={14} /> Estimate
              </button>
            </div>
            <div className="sm:col-span-2">
              <div className="mb-1 text-sm font-medium text-muted">Monthly costs besides the mortgage ($)</div>
              {Object.entries(home.monthly_costs ?? {}).map(([k, v]) => (
                <div key={k} className="mb-2 grid grid-cols-[1fr_1fr_auto] gap-2">
                  <span className="self-center text-sm capitalize">{k.replaceAll("_", " ")}</span>
                  <input className={input} inputMode="decimal" value={v ?? ""} onChange={(e) => setHome("monthly_costs", { ...home.monthly_costs, [k]: num(e.target.value) })} />
                  <button className={iconBtn} onClick={() => setHome("monthly_costs", Object.fromEntries(Object.entries(home.monthly_costs ?? {}).filter(([x]) => x !== k)))} aria-label={`Remove ${k}`}>
                    <X size={14} />
                  </button>
                </div>
              ))}
              <div className="flex flex-wrap gap-1.5">
                {["hoa", "property_tax", "insurance", "utilities", "maintenance"]
                  .filter((k) => !(k in (home.monthly_costs ?? {})))
                  .map((k) => (
                    <button key={k} className={cn(ghost, "px-2.5 py-1 text-xs capitalize")} onClick={() => setHome("monthly_costs", { ...home.monthly_costs, [k]: undefined })}>
                      <Plus size={12} /> {k.replace("_", " ")}
                    </button>
                  ))}
              </div>
            </div>
          </div>
        )}
      </div>

      <div className="card" style={{ marginBottom: 0 }}>
        {heading(
          <Landmark size={16} />,
          "Loans",
          <button
            className={primary}
            onClick={() => setP((x) => ({ ...x, loans: [...(x.loans ?? []), { name: "", original_amount: undefined as unknown as number, rate_pct: undefined as unknown as number, term_months: 360, first_payment: "", payment: undefined as unknown as number, balance: undefined as unknown as number, balance_as_of: today() }] }))}
          >
            <Plus size={15} /> Add loan
          </button>,
        )}
        {loans.length === 0 && <p className="text-sm text-muted">No loans. Add a mortgage or car loan to see principal and interest paid to date.</p>}
        {loans.map((l, i) => (
          <div key={i} className="mb-3 grid gap-3 rounded-xl border border-line p-3 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="Name">
              <input className={input} value={l.name} onChange={(e) => setLoan(i, "name", e.target.value)} placeholder="Mortgage" />
            </Field>
            <Field label="Secures">
              <select className={input} value={l.secures ?? ""} onChange={(e) => setLoan(i, "secures", e.target.value || undefined)}>
                <option value="">Nothing / other</option>
                <option value="home">Home</option>
                <option value="vehicle">Vehicle</option>
              </select>
            </Field>
            <Field label="Original amount ($)">
              <input className={input} inputMode="decimal" value={l.original_amount ?? ""} onChange={(e) => setLoan(i, "original_amount", num(e.target.value))} />
            </Field>
            <Field label="Rate (APR %)">
              <input className={input} inputMode="decimal" value={l.rate_pct ?? ""} onChange={(e) => setLoan(i, "rate_pct", num(e.target.value))} />
            </Field>
            <Field label="Term (months)">
              <input className={input} inputMode="numeric" value={l.term_months ?? ""} onChange={(e) => setLoan(i, "term_months", num(e.target.value))} />
            </Field>
            <Field label="First payment date">
              <input className={input} type="date" value={l.first_payment ?? ""} onChange={(e) => setLoan(i, "first_payment", e.target.value)} />
            </Field>
            <Field label="Monthly payment ($)" hint="Principal + interest">
              <input className={input} inputMode="decimal" value={l.payment ?? ""} onChange={(e) => setLoan(i, "payment", num(e.target.value))} />
            </Field>
            <Field label="Current balance ($)" hint="From your lender">
              <input className={input} inputMode="decimal" value={l.balance ?? ""} onChange={(e) => setLoan(i, "balance", num(e.target.value))} />
            </Field>
            <Field label="Balance as of">
              <input className={input} type="date" max={today()} value={l.balance_as_of ?? ""} onChange={(e) => setLoan(i, "balance_as_of", e.target.value)} />
            </Field>
            <div className="flex items-end justify-end lg:col-span-3">
              <button className={cn(ghost, "text-rose-600")} onClick={() => setP((x) => ({ ...x, loans: (x.loans ?? []).filter((_, j) => j !== i) }))}>
                <Trash2 size={14} /> Remove loan
              </button>
            </div>
          </div>
        ))}
      </div>

      <div className="card" style={{ marginBottom: 0 }}>
        {heading(
          <Car size={16} />,
          "Vehicles",
          <button className={primary} onClick={() => setP((x) => ({ ...x, vehicles: [...(x.vehicles ?? []), { name: "", purchase_price: undefined as unknown as number, purchase_date: "" }] }))}>
            <Plus size={15} /> Add vehicle
          </button>,
        )}
        {vehicles.length === 0 && <p className="text-sm text-muted">No vehicles.</p>}
        {vehicles.map((v, i) => (
          <div key={i} className="mb-3 grid items-end gap-3 rounded-xl border border-line p-3 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_1fr_1fr_auto]">
            <Field label="Name">
              <input className={input} value={v.name} onChange={(e) => setVeh(i, "name", e.target.value)} placeholder="2024 Sedan" />
            </Field>
            <Field label="Purchase price ($)">
              <input className={input} inputMode="decimal" value={v.purchase_price ?? ""} onChange={(e) => setVeh(i, "purchase_price", num(e.target.value))} />
            </Field>
            <Field label="Purchase date">
              <input className={input} type="date" max={today()} value={v.purchase_date ?? ""} onChange={(e) => setVeh(i, "purchase_date", e.target.value)} />
            </Field>
            <Field label="Loan">
              <select className={input} value={v.loan ?? ""} onChange={(e) => setVeh(i, "loan", e.target.value || undefined)}>
                <option value="">Paid off / none</option>
                {loans.map((l, j) => (
                  <option key={j} value={loanIds[j]}>
                    {l.name || loanIds[j]}
                  </option>
                ))}
              </select>
            </Field>
            <button className={iconBtn} onClick={() => setP((x) => ({ ...x, vehicles: (x.vehicles ?? []).filter((_, j) => j !== i) }))} aria-label="Remove vehicle">
              <Trash2 size={15} />
            </button>
          </div>
        ))}
        <Field label="Vehicle depreciation per year (%)" className="mt-2 max-w-xs">
          <input className={input} inputMode="decimal" value={Math.round((p.depreciation_per_year ?? 0.15) * 1000) / 10} onChange={(e) => setP((x) => ({ ...x, depreciation_per_year: Number(e.target.value) / 100 }))} />
        </Field>
      </div>

      <div className="card" style={{ marginBottom: 0 }}>
        {heading(
          <PiggyBank size={16} />,
          "Certificates of deposit",
          <button className={primary} onClick={() => setP((x) => ({ ...x, deposits: [...(x.deposits ?? []), { name: "", amount: undefined as unknown as number, rate_pct: undefined as unknown as number, term_months: 12, open_date: "", compounding: "monthly" }] }))}>
            <Plus size={15} /> Add CD
          </button>,
        )}
        {deposits.length === 0 && <p className="text-sm text-muted">No CDs. With one, a CDs tab shows interest earned and the value at maturity.</p>}
        {deposits.map((d, i) => (
          <div key={i} className="mb-3 grid items-end gap-3 rounded-xl border border-line p-3 sm:grid-cols-2 lg:grid-cols-[1.3fr_1fr_1fr_1fr_1fr_1fr_auto]">
            <Field label="Name">
              <input className={input} value={d.name} onChange={(e) => setCd(i, "name", e.target.value)} placeholder="CD (12 month)" />
            </Field>
            <Field label="Deposit ($)">
              <input className={input} inputMode="decimal" value={d.amount ?? ""} onChange={(e) => setCd(i, "amount", num(e.target.value))} />
            </Field>
            <Field label="Rate (%, not APY)">
              <input className={input} inputMode="decimal" value={d.rate_pct ?? ""} onChange={(e) => setCd(i, "rate_pct", num(e.target.value))} />
            </Field>
            <Field label="Term (months)">
              <input className={input} inputMode="numeric" value={d.term_months ?? ""} onChange={(e) => setCd(i, "term_months", num(e.target.value))} />
            </Field>
            <Field label="Opened">
              <input className={input} type="date" max={today()} value={d.open_date ?? ""} onChange={(e) => setCd(i, "open_date", e.target.value)} />
            </Field>
            <Field label="Compounding">
              <select className={input} value={d.compounding ?? "monthly"} onChange={(e) => setCd(i, "compounding", e.target.value)}>
                <option value="monthly">Monthly</option>
                <option value="daily">Daily</option>
              </select>
            </Field>
            <button className={iconBtn} onClick={() => setP((x) => ({ ...x, deposits: (x.deposits ?? []).filter((_, j) => j !== i) }))} aria-label="Remove CD">
              <Trash2 size={15} />
            </button>
          </div>
        ))}
      </div>

      <div className="sticky bottom-4 flex justify-end">
        <button className={cn(primary, "px-6 py-3 text-base")} onClick={save} disabled={busy}>
          {busy ? <Loader2 size={16} className="animate-spin" /> : <Check size={16} />} Save home, loans, vehicles & CDs
        </button>
      </div>
    </div>
  );
}

// ---------- page ----------

export default function ManagePage() {
  const [state, setState] = useState<State | null>(null);
  const [apiOk, setApiOk] = useState<boolean | null>(null);
  const [tab, setTab] = useState("portfolios");
  const [job, setJob] = useState<Job | null>(null);
  const [dirty, setDirty] = useState(false);
  const [toast, setToast] = useState<{ m: string; err?: boolean } | null>(null);

  const flash = useCallback((m: string, err?: boolean) => {
    setToast({ m, err });
    if (!err) setDirty(true);
    setTimeout(() => setToast(null), err ? 6000 : 2500);
  }, []);

  useEffect(() => {
    api<State>("/api/manage/state")
      .then((s) => {
        setState(s);
        setApiOk(true);
      })
      .catch(() => setApiOk(false));
    api<Job>("/api/status")
      .then((j) => {
        setJob(j);
        if (j.dirty) setDirty(true);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (job?.state !== "running") return;
    const t = setInterval(() => api<Job>("/api/status").then(setJob).catch(() => {}), 2000);
    return () => clearInterval(t);
  }, [job?.state]);

  const refresh = async () => {
    try {
      await api("/api/refresh", {});
      setDirty(false);
      setJob({ state: "running", message: "Refreshing dashboard…" });
    } catch (e) {
      flash(errText(e), true);
    }
  };

  return (
    <>
      <p className="mb-4">
        <Link href="/" className="inline-flex items-center gap-1.5 text-sm font-medium">
          <ArrowLeft size={15} /> Back to dashboard
        </Link>
      </p>
      <header className="mb-5 flex flex-wrap items-end justify-between gap-4 rounded-3xl bg-gradient-to-br from-indigo-700 via-violet-700 to-fuchsia-700 px-6 py-6 text-white shadow-lg shadow-indigo-500/25">
        <div>
          <div className="text-xs font-semibold tracking-widest text-white/85 uppercase">Manage</div>
          <h1 className="mt-1 text-2xl font-bold">Your portfolios, home & loans</h1>
          <p className="mt-1 text-sm text-white/90">Changes save immediately to your own files. Refresh the dashboard when you&apos;re done.</p>
        </div>
        {apiOk && (
          <div className="flex flex-wrap items-center gap-3">
            {job?.state === "running" ? (
              <span className="inline-flex items-center gap-2 text-sm text-white/90">
                <Loader2 size={16} className="animate-spin" /> {job.message}
              </span>
            ) : dirty ? (
              <span className="text-sm font-medium text-amber-100">Unsaved to dashboard</span>
            ) : job?.state === "done" ? (
              <span className="text-sm text-white/90">Dashboard up to date</span>
            ) : job?.state === "error" ? (
              <span className="max-w-xs truncate text-sm text-rose-100" title={job.message}>
                Refresh failed: {job.message}
              </span>
            ) : null}
            <button onClick={refresh} disabled={job?.state === "running"} className={cn(btn, "bg-white text-indigo-700 shadow-md hover:bg-white/90", dirty && "ring-4 ring-amber-300/70")}>
              <RefreshCw size={15} /> Refresh dashboard
            </button>
          </div>
        )}
      </header>

      {apiOk === false && (
        <div className="card">
          <h2>Editing needs the local server</h2>
          <p className="muted">
            Start the dashboard with <code>.\run.ps1 -ServeOnly</code>; editing works on this computer only. You can also edit <code>holdings.csv</code>, <code>transactions.csv</code> and <code>personal.yaml</code> directly.
          </p>
        </div>
      )}

      {state && (
        <>
          {state.using_samples && (
            <div className="mb-5 rounded-2xl bg-amber-50 p-4 text-sm text-amber-900 ring-1 ring-amber-200 dark:bg-amber-500/10 dark:text-amber-200 dark:ring-amber-500/30">
              The dashboard is showing <b>sample data</b>. Your first holding here (or an <Link href="/import/">import</Link>) starts your own files, and the samples are no longer shown.
            </div>
          )}
          <Tabs value={tab} onValueChange={setTab} className="mb-5">
            <TabsList>
              <TabsTrigger value="portfolios">Portfolios & holdings</TabsTrigger>
              <TabsTrigger value="personal">Home, loans, vehicles & CDs</TabsTrigger>
            </TabsList>
          </Tabs>
          {tab === "portfolios" ? <PortfoliosPanel state={state} setState={setState} flash={flash} /> : <PersonalPanel state={state} setState={setState} flash={flash} />}
        </>
      )}

      {toast && (
        <div className={cn("fixed right-5 bottom-5 z-50 max-w-sm rounded-xl px-4 py-3 text-sm font-medium text-white shadow-xl", toast.err ? "bg-rose-600" : "bg-emerald-600")} role="status">
          {toast.m}
        </div>
      )}
    </>
  );
}
