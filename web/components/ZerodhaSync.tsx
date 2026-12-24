"use client";

import { CheckCircle2, Link2, Loader2, LogOut, RefreshCw, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";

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
type Status = { connected: boolean; account: { id: string; name: string } | null; holdings: number; error: string };
type Preview = { portfolio: string; items: Item[]; warnings: string[] };
type Job = { state: string; message: string };

const HEADERS = { "Content-Type": "application/json", "X-MoneyLens": "1" };
const TONE = { new: "teal", changed: "indigo", missing: "amber", same: "slate" } as const;
const LABEL = { new: "New", changed: "Changed", missing: "Not in this account", same: "No change" };
const primary =
  "inline-flex cursor-pointer items-center gap-2 rounded-xl bg-gradient-to-br from-indigo-600 to-violet-600 px-4 py-2 text-sm font-semibold text-white shadow-md shadow-indigo-500/30 transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-60";
const secondary = "inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-line px-3 py-2 text-sm font-medium transition hover:bg-chip disabled:opacity-60";

const num = (v: number | null, digits = 2) => (v == null ? "—" : v.toLocaleString("en-IN", { maximumFractionDigits: digits }));

async function post(action: string, body: object = {}) {
  const r = await fetch(`/api/kite/${action}`, { method: "POST", headers: HEADERS, body: JSON.stringify(body) });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error ?? r.statusText);
  return j;
}

export function ZerodhaSync({ portfolios }: { portfolios: string[] }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [portfolio, setPortfolio] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [remove, setRemove] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [job, setJob] = useState<Job | null>(null);

  const loadStatus = useCallback(async () => {
    const s: Status = await fetch("/api/kite/status", { headers: HEADERS }).then((r) => r.json());
    setStatus(s);
    const failed = new URLSearchParams(window.location.search).get("zerodha") === "failed";
    setError(s.error || (failed && !s.connected ? "Zerodha sign-in didn't finish or the link expired. Click Connect Zerodha to try again." : ""));
  }, []);

  useEffect(() => {
    loadStatus().catch(() => setError("Couldn't reach the local server"));
  }, [loadStatus]);

  useEffect(() => {
    if (job?.state !== "running") return;
    const t = setInterval(async () => {
      const r = await fetch("/api/status", { headers: HEADERS }).then((x) => x.json()).catch(() => null);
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
  const disconnect = () =>
    run(async () => {
      setStatus(await post("logout"));
      setPreview(null);
    });
  const compare = () =>
    run(async () => {
      setJob(null);
      setPreview(null);
      setRemove(new Set());
      try {
        setPreview(await post("preview", { portfolio: portfolio.trim() }));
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

  const count = (s: Item["status"]) => preview?.items.filter((i) => i.status === s).length ?? 0;
  const changes = count("new") + count("changed") + remove.size;
  const shown = preview?.items.filter((i) => i.status !== "same") ?? [];

  return (
    <section className="card">
      <div className="topbar">
        <h2 className="flex items-center gap-2" style={{ margin: 0 }}>
          <Link2 size={18} className="text-accent" /> Connect Zerodha
        </h2>
        {status?.connected && (
          <span className="flex flex-wrap items-center gap-2 text-sm">
            <Badge tone="teal">
              {status.account?.id} {status.account?.name}
            </Badge>
            <span className="text-muted">{status.holdings} holdings</span>
            <button className={secondary} onClick={disconnect} disabled={busy}>
              <LogOut size={14} /> Disconnect
            </button>
          </span>
        )}
      </div>

      {error && (
        <div className="banner" role="alert">
          {error}
        </div>
      )}

      {status && !status.connected && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-muted">Read your holdings straight from Zerodha instead of uploading a file. You sign in on Kite&apos;s own page and review every change before it&apos;s saved.</p>
          <button className={primary} onClick={connect} disabled={busy}>
            {busy ? <Loader2 size={15} className="animate-spin" /> : <Link2 size={15} />} Connect Zerodha
          </button>
        </div>
      )}

      {status?.connected && (
        <div className="flex flex-wrap items-end gap-2">
          <label className="text-sm">
            <span className="mb-1 block text-muted">Compare with portfolio</span>
            <input
              className="search"
              list="zerodha-portfolios"
              placeholder="Pick one or type a new name"
              value={portfolio}
              onChange={(e) => {
                setPortfolio(e.target.value);
                setPreview(null);
              }}
            />
            <datalist id="zerodha-portfolios">
              {portfolios.map((p) => (
                <option key={p} value={p} />
              ))}
            </datalist>
          </label>
          <button className={primary} onClick={compare} disabled={busy || !portfolio.trim() || job?.state === "running"}>
            {busy ? <Loader2 size={15} className="animate-spin" /> : <RefreshCw size={15} />} Compare
          </button>
        </div>
      )}

      {preview && (
        <div className="mt-4">
          <p className="mb-2 text-sm">
            <b>{count("new")}</b> new · <b>{count("changed")}</b> changed · <b>{count("missing")}</b> not in this account · <b>{count("same")}</b> unchanged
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
                    <th>In Zerodha</th>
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
                              setRemove((s) => {
                                const next = new Set(s);
                                if (checked) next.add(i.symbol);
                                else next.delete(i.symbol);
                                return next;
                              });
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
          {count("missing") > 0 && <p className="small muted mt-2">Stocks that aren&apos;t in this Zerodha account stay in the portfolio unless you tick Remove, which also deletes their saved trades here (a backup is kept).</p>}
          <button className={`${primary} mt-3`} onClick={save} disabled={busy || !changes}>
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
        Uses Zerodha&apos;s official Kite MCP server. MoneyLens only calls its read tools and never places orders. Your login is kept in memory on this computer and ends when the server stops.
      </p>
    </section>
  );
}
