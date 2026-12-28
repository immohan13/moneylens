"use client";

import { Loader2, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { apiUrl } from "@/lib/data";
import { cn } from "@/lib/utils";

export type SearchHit = { symbol: string; exchange: string; name: string; type: string };

const input = "w-full rounded-xl border border-line bg-card px-3 py-2 text-sm text-fg outline-none transition focus:border-sky-400 focus:ring-2 focus:ring-sky-500/20";

async function search(q: string): Promise<SearchHit[]> {
  const r = await fetch(apiUrl(`manage/search?q=${encodeURIComponent(q)}`), { headers: { "X-MoneyLens": "1" } });
  if (!r.ok) throw new Error(r.statusText);
  return (await r.json()).results;
}

/** Finds US and Indian stocks by name or ticker. */
export function SymbolSearch({ onPick, label }: { onPick: (h: SearchHit) => void; label?: string }) {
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
        setHits(await search(q.trim()));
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
        aria-label={label}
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
                <Badge tone={h.exchange === "US" ? "blue" : "amber"}>{h.exchange}</Badge>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
