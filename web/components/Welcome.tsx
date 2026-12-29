import { Settings2, Upload } from "lucide-react";
import Link from "next/link";
import { AccountMenu } from "@/components/AccountMenu";
import { Logo } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";

/** The first steps, for someone who hasn't added anything they own yet. */
export function GetStarted({ preparing = false, begun = false }: { preparing?: boolean; begun?: boolean }) {
  const action = "flex items-start gap-3 rounded-2xl border border-line p-4 text-fg no-underline transition hover:border-accent hover:bg-chip hover:no-underline";
  return (
    <div className="card mx-auto max-w-[620px] p-6">
      <h1 className="text-2xl font-bold tracking-tight">{begun ? "No investments yet" : "Welcome! Let's build your net worth"}</h1>
      <p className="mt-1 text-muted">
        {begun ? "What you've added so far is on the other tabs. Add stocks, funds or gold here whenever you like." : "Start with whatever you have: stocks, a home, a loan, a car or a CD. You don't need all of them, and only you can see it."}
      </p>
      {preparing && <p className="mt-1 text-muted" role="status">Getting the latest markets and news ready for you…</p>}
      <div className="mt-5 grid gap-3 sm:grid-cols-2">
        <Link href="/import/" className={action}>
          <Upload size={18} className="mt-0.5 shrink-0 text-accent" />
          <span>
            <b className="block">Import from a broker</b>
            <span className="text-sm text-muted">Upload a file from Fidelity, Zerodha, Schwab and others</span>
          </span>
        </Link>
        <Link href="/manage/" className={action}>
          <Settings2 size={18} className="mt-0.5 shrink-0 text-accent" />
          <span>
            <b className="block">Add things by hand</b>
            <span className="text-sm text-muted">Stocks, funds, gold, your home, loans and CDs</span>
          </span>
        </Link>
      </div>
    </div>
  );
}

/** Shown until the first refresh has produced data, e.g. right after signing up. */
export function Welcome({ preparing = false }: { preparing?: boolean }) {
  return (
    <>
      <header className="mb-5 flex items-center justify-between gap-4 rounded-3xl bg-hero px-6 py-5 text-white">
        <div className="flex items-center gap-2.5">
          <Logo size={34} />
          <span className="text-[26px] leading-none font-bold tracking-tight">Money Lens</span>
        </div>
        <div className="flex items-center gap-2">
          <ThemeToggle />
          <AccountMenu />
        </div>
      </header>
      <GetStarted preparing={preparing} />
    </>
  );
}
