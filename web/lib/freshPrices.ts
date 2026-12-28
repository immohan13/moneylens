import { useEffect, useRef, useState } from "react";
import { apiUrl } from "@/lib/data";

const HEADERS = { "Content-Type": "application/json", "X-MoneyLens": "1" };

/** Asks the local server for new prices when a page opens, and calls `onUpdated` once they're in. */
export function useFreshPrices(onUpdated: () => void): "idle" | "updating" | "failed" {
  const [state, setState] = useState<"idle" | "updating" | "failed">("idle");
  const done = useRef(onUpdated);
  useEffect(() => {
    done.current = onUpdated;
  });
  useEffect(() => {
    let left = false;
    const run = async () => {
      const r = await fetch(apiUrl("refresh"), { method: "POST", headers: HEADERS, body: JSON.stringify({ prices: true }) });
      if (left || !r.ok || (await r.json()).state !== "running") return;
      setState("updating");
      for (;;) {
        await new Promise((wait) => setTimeout(wait, 1500));
        if (left) return;
        const s = await fetch(apiUrl("status"), { headers: HEADERS, cache: "no-store" });
        const job = s.ok ? await s.json() : { state: "error" };
        if (left) return;
        if (job.state === "running") continue;
        setState(job.state === "error" ? "failed" : "idle");
        if (job.state === "done") done.current();
        return;
      }
    };
    run().catch(() => !left && setState((s) => (s === "updating" ? "failed" : s))); // e.g. a copy without the local server
    return () => {
      left = true;
    };
  }, []);
  return state;
}
