import { useEffect, useRef, useState } from "react";
import { apiUrl } from "@/lib/data";

const HEADERS = { "Content-Type": "application/json", "X-MoneyLens": "1" };
const MINUTE = 60_000;

/** Trading hours in each exchange's own time, with a little extra for the closing prices to arrive. */
const HOURS = [
  { timeZone: "America/New_York", open: "09:30", close: "16:20" },
  { timeZone: "Asia/Kolkata", open: "09:15", close: "15:50" },
];

export function marketOpen(now = new Date()): boolean {
  return HOURS.some(({ timeZone, open, close }) => {
    const day = now.toLocaleDateString("en-US", { timeZone, weekday: "short" });
    const time = now.toLocaleTimeString("en-GB", { timeZone, hour: "2-digit", minute: "2-digit" });
    return day !== "Sat" && day !== "Sun" && time >= open && time <= close;
  });
}

/**
 * Asks the local server for new prices when a page opens, then every 5 minutes while a market is open and every hour
 * otherwise, as long as the page is in view. Calls `onUpdated` when newer ones are in.
 */
export function useFreshPrices(onUpdated: () => void): "idle" | "updating" | "failed" {
  const [state, setState] = useState<"idle" | "updating" | "failed">("idle");
  const done = useRef(onUpdated);
  useEffect(() => {
    done.current = onUpdated;
  });
  useEffect(() => {
    let left = false, busy = false, asked = 0;

    const run = async (first: boolean) => {
      const r = await fetch(apiUrl("refresh"), { method: "POST", headers: HEADERS, body: JSON.stringify({ prices: true }) });
      const answer = r.ok ? (await r.json()).state : "none";
      if (left) return;
      if (answer === "fresh" && !first) done.current(); // another open page has just fetched them
      if (answer !== "running") return;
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

    const ask = () => {
      const wait = (marketOpen() ? 5 : 60) * MINUTE;
      if (busy || document.visibilityState !== "visible" || Date.now() - asked < wait) return;
      const first = !asked;
      busy = true;
      asked = Date.now();
      run(first)
        .catch(() => !left && setState((s) => (s === "updating" ? "failed" : s))) // e.g. a copy without the local server
        .finally(() => {
          busy = false;
        });
    };

    ask();
    const timer = setInterval(ask, MINUTE / 2);
    document.addEventListener("visibilitychange", ask);
    return () => {
      left = true;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", ask);
    };
  }, []);
  return state;
}
