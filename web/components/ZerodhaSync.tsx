"use client";

import { CheckCircle2, FileUp, Link2, Loader2, LogIn, RefreshCw, ShieldCheck, Trash2, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { apiUrl } from "@/lib/data";
import { toBase64 } from "@/lib/utils";

type Item = {
  symbol: string;
  exchange: string;
  name: string;
  status: "new" | "changed" | "missing" | "same";
  old_quantity: number | null;
  quantity: number | null;
  avg_cost: number | null;
  today: number;
};
type Account = { id: string; source: "zerodha" | "file"; signed_in: boolean; synced: string; holdings: number };
type Status = { accounts: Account[]; error: string };
type Preview = { portfolio: string; accounts: string[]; items: Item[]; warnings: string[]; fewer: number };
type Job = { state: string; message: string };

const HEADERS = { "Content-Type": "application/json", "X-MoneyLens": "1" };
const TONE = { new: "teal", changed: "blue", missing: "amber", same: "slate" } as const;
const LABEL = { new: "New", changed: "Changed", missing: "Not in accounts", same: "No change" };
const primary =
  "inline-flex cursor-pointer items-center gap-2 rounded-xl bg-brand px-4 py-2 text-sm font-semibold text-white shadow-md shadow-sky-900/25 transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-60";
const secondary = "inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-line px-3 py-2 text-sm font-medium transition hover:bg-chip disabled:opacity-60";

const num = (v: number | null, digits = 2) => (v == null ? "—" : v.toLocaleString("en-IN", { maximumFractionDigits: digits }));

// Remembers which accounts were compared with which portfolio, in this browser only.
const MAP_KEY = `zerodha-accounts${process.env.NEXT_PUBLIC_DEMO ? "-demo" : ""}`;
const readMap = (): Record<string, string[]> => {
  try {
    return JSON.parse(localStorage.getItem(MAP_KEY) ?? "{}");
  } catch {
    return {};
  }
};

async function post(action: string, body: object = {}) {
  const r = await fetch(apiUrl(`kite/${action}`), { method: "POST", headers: HEADERS, body: JSON.stringify(body) });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error ?? r.statusText);
  return j;
}

export function ZerodhaSync({ portfolios }: { portfolios: string[] }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [portfolio, setPortfolio] = useState("");
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [complete, setComplete] = useState(false);
  const [fileName, setFileName] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [remove, setRemove] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [job, setJob] = useState<Job | null>(null);

  const loadStatus = useCallback(async () => {
    const s: Status = await fetch(apiUrl("kite/status"), { headers: HEADERS }).then((r) => r.json());
    setStatus(s);
    const failed = new URLSearchParams(window.location.search).get("zerodha") === "failed";
    setError(s.error || (failed ? "Zerodha sign-in didn't finish or the link expired. Click Connect Zerodha to try again." : ""));
  }, []);

  useEffect(() => {
    loadStatus().catch(() => setError("Couldn't reach the local server"));
  }, [loadStatus]);

  useEffect(() => {
    if (job?.state !== "running") return;
    const t = setInterval(async () => {
      const r = await fetch(apiUrl("status"), { headers: HEADERS }).then((x) => x.json()).catch(() => null);
      if (r && r.state !== "running") setJob(r);
    }, 2000);
    return () => clearInterval(t);
  }, [job?.state]);

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const connect = () => run(async () => window.location.assign((await post("login")).url));
  const forget = (account: string) =>
    run(async () => {
      if (!window.confirm(`Delete the saved holdings for ${account} from this computer? Your portfolios won't change.`)) return;
      setStatus(await post("logout", { account, forget: true }));
      setPreview(null);
    });
  const addFile = (f: File | undefined) =>
    run(async () => {
      if (!f) return;
      if (f.size > 15 * 1024 * 1024) throw new Error("File too large (15 MB max)");
      setStatus(await post("file", { account: fileName.trim(), filename: f.name, data: await toBase64(f) }));
      setPreview(null);
      setFileName("");
    });
  const pickPortfolio = (name: string) => {
    setPortfolio(name);
    setPreview(null);
    const saved = readMap()[name.trim()];
    if (saved) setChosen(new Set(saved));
  };
  const toggle = (set: Set<string>, key: string, on: boolean) => {
    const next = new Set(set);
    if (on) next.add(key);
    else next.delete(key);
    return next;
  };
  const compare = () =>
    run(async () => {
      setJob(null);
      setPreview(null);
      setRemove(new Set());
      setComplete(false);
      try {
        const name = portfolio.trim();
        setPreview(await post("preview", { portfolio: name, accounts: selected }));
        localStorage.setItem(MAP_KEY, JSON.stringify({ ...readMap(), [name]: selected }));
      } catch (e) {
        await loadStatus();
        throw e;
      }
    });
  const save = () =>
    run(async () => {
      const { updated } = await post("commit", { portfolio: preview!.portfolio, remove: [...remove] });
      setPreview(null);
      setJob(updated ? { state: "running", message: `Saved ${updated} changes. Refreshing the dashboard…` } : { state: "done", message: "Nothing to change." });
    });

  const accounts = status?.accounts ?? [];
  const selected = accounts.filter((a) => chosen.has(a.id)).map((a) => a.id);
  const count = (s: Item["status"]) => preview?.items.filter((i) => i.status === s).length ?? 0;
  const changes = count("new") + count("changed") + remove.size;
  const shown = preview?.items.filter((i) => i.status !== "same") ?? [];

  return (
    <section className="card">
      <div className="topbar">
        <h2 className="flex items-center gap-2" style={{ margin: 0 }}>
          <Link2 size={18} className="text-accent" /> Broker accounts
        </h2>
        {accounts.length > 0 && (
          <button className={secondary} onClick={connect} disabled={busy}>
            <LogIn size={14} /> Sign in to Zerodha
          </button>
        )}
      </div>

      {error && (
        <div className="banner" role="alert">
          {error}
        </div>
      )}

      {status && !accounts.length && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-muted">Read your holdings straight from Zerodha instead of uploading a file. You sign in on Kite&apos;s own page and review every change before it&apos;s saved.</p>
          <button className={primary} onClick={connect} disabled={busy}>
            {busy ? <Loader2 size={15} className="animate-spin" /> : <Link2 size={15} />} Connect Zerodha
          </button>
        </div>
      )}

      {accounts.length > 0 && (
        <>
          <div className="mb-3 flex flex-wrap items-end gap-2">
            <label className="text-sm">
              <span className="mb-1 block text-muted">Compare with portfolio</span>
              <input className="search" list="zerodha-portfolios" placeholder="Pick one or type a new name" value={portfolio} onChange={(e) => pickPortfolio(e.target.value)} />
              <datalist id="zerodha-portfolios">
                {portfolios.map((p) => (
                  <option key={p} value={p} />
                ))}
              </datalist>
            </label>
            <button className={primary} onClick={compare} disabled={busy || !portfolio.trim() || !selected.length || job?.state === "running"}>
              {busy ? <Loader2 size={15} className="animate-spin" /> : <RefreshCw size={15} />} Compare
            </button>
          </div>
          <fieldset className="mb-1">
            <legend className="mb-1 text-sm text-muted">Accounts in this portfolio (tick all that belong to it)</legend>
            <div className="flex flex-wrap gap-2">
              {accounts.map((a) => (
                <div key={a.id} className="flex items-center gap-2 rounded-xl border border-line py-1.5 pr-1.5 pl-3 text-sm">
                  <label className="flex cursor-pointer items-center gap-2">
                    <input
                      type="checkbox"
                      checked={chosen.has(a.id)}
                      onChange={(e) => {
                        const on = e.target.checked;
                        setChosen((s) => toggle(s, a.id, on));
                        setPreview(null);
                      }}
                    />
                    <span>
                      <span className="font-semibold">{a.id}</span> <span className="text-muted">· {a.holdings} holdings</span>
                      <span className="block text-xs text-muted">{a.signed_in ? "Signed in, updates when you compare" : `Saved ${a.synced.replace("T", " ")}`}</span>
                    </span>
                  </label>
                  <button className="cursor-pointer rounded-lg p-1.5 text-muted hover:bg-chip" onClick={() => forget(a.id)} disabled={busy} aria-label={`Delete saved holdings for ${a.id}`} title="Delete saved holdings">
                    <Trash2 size={14} />
                  </button>
                </div>
              ))}
            </div>
          </fieldset>
          <p className="small muted mt-2">
            Sign in to Zerodha again to add another account or to pick up new trades in a saved one. If it reuses the last login, log out at kite.zerodha.com first.
          </p>
        </>
      )}

      {status && (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3 text-sm">
          <label className="flex flex-wrap items-center gap-2 text-muted">
            Other broker? Add its holdings file as an account:
            <input className="search" style={{ minWidth: 150 }} placeholder="Name, e.g. Paytm Money" value={fileName} onChange={(e) => setFileName(e.target.value)} />
          </label>
          <button className={secondary} onClick={() => fileRef.current?.click()} disabled={busy || !fileName.trim()}>
            <FileUp size={14} /> Choose file
          </button>
          <input
            ref={fileRef}
            type="file"
            accept=".csv,.xlsx,.xlsm,.json"
            className="hidden"
            aria-label="Holdings file"
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              addFile(f);
            }}
          />
        </div>
      )}

      {preview && (
        <div className="mt-4">
          <p className="mb-2 text-sm">
            <b>{count("new")}</b> new · <b>{count("changed")}</b> changed · <b>{count("missing")}</b> not in these accounts · <b>{count("same")}</b> unchanged
          </p>
          {preview.warnings.length > 0 && (
            <ul className="mb-3 rounded-xl bg-amber-50 p-3 text-sm text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
              {preview.warnings.map((w) => (
                <li key={w}>• {w}</li>
              ))}
            </ul>
          )}
          {shown.length > 0 && (
            <div className="table-wrap" style={{ maxHeight: 460, overflowY: "auto" }}>
              <table className="static">
                <thead>
                  <tr>
                    <th className="left">Stock</th>
                    <th className="left">Status</th>
                    <th>Shares now</th>
                    <th>In accounts</th>
                    <th>Avg cost (₹)</th>
                    <th>Remove</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((i) => (
                    <tr key={i.symbol}>
                      <td className="left">
                        <span className="sym">{i.symbol}</span>
                        {i.name !== i.symbol && <div className="name">{i.name}</div>}
                      </td>
                      <td className="left">
                        <Badge tone={TONE[i.status]}>{LABEL[i.status]}</Badge>
                      </td>
                      <td>{num(i.old_quantity)}</td>
                      <td>
                        {num(i.quantity)}
                        {i.today > 0 && <div className="small muted">{num(i.today)} bought today</div>}
                      </td>
                      <td>{num(i.avg_cost)}</td>
                      <td>
                        {i.status === "missing" && (
                          <input
                            type="checkbox"
                            aria-label={`Remove ${i.symbol} from ${preview.portfolio}`}
                            checked={remove.has(i.symbol)}
                            onChange={(e) => {
                              const checked = e.target.checked;
                              setRemove((s) => toggle(s, i.symbol, checked));
                            }}
                          />
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {count("missing") > 0 && <p className="small muted mt-2">Stocks that aren&apos;t in the ticked accounts stay in the portfolio unless you tick Remove, which also deletes their saved trades here (a backup is kept).</p>}
          {preview.fewer > 0 && (
            <label className="mt-3 flex cursor-pointer gap-2 rounded-xl bg-amber-50 p-3 text-sm text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
              <TriangleAlert size={18} className="shrink-0" />
              <span>
                <b>{preview.fewer}</b> stocks have fewer shares in {preview.accounts.join(" + ")} than in {preview.portfolio}. If this portfolio also covers another account, add and tick that account first, or saving will drop those shares.
                <span className="mt-1.5 flex items-center gap-2 font-semibold">
                  <input type="checkbox" checked={complete} onChange={(e) => setComplete(e.target.checked)} /> These are all the accounts in {preview.portfolio}
                </span>
              </span>
            </label>
          )}
          <button className={`${primary} mt-3`} onClick={save} disabled={busy || !changes || (preview.fewer > 0 && !complete)}>
            {busy && <Loader2 size={15} className="animate-spin" />}
            {changes ? `Save ${changes} change${changes === 1 ? "" : "s"} to ${preview.portfolio}` : "Already up to date"}
          </button>
        </div>
      )}

      {job && (
        <p className="mt-3 flex flex-wrap items-center gap-1.5 rounded-xl bg-chip p-3 text-sm" role="status">
          {job.state === "running" ? <Loader2 size={15} className="animate-spin" /> : job.state === "done" ? <CheckCircle2 size={16} className="text-up" /> : null}
          {job.message} {job.state === "done" && <Link href="/">View dashboard →</Link>}
        </p>
      )}

      <p className="mt-3 flex gap-2 text-xs text-muted">
        <ShieldCheck size={16} className="shrink-0 text-up" />
        Uses Zerodha&apos;s official Kite MCP server, read-only: Money Lens never places orders. Holdings are saved on this computer only (accounts.json, never committed). Your password and login token are never saved.
      </p>
    </section>
  );
}
