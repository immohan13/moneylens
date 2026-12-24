import { Settings2, Upload } from "lucide-react";
import Link from "next/link";
import { AccountMenu } from "@/components/AccountMenu";
import { Logo } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";

/** Shown until the first refresh has produced data, e.g. right after signing up. */
export function Welcome() {
  const action = "flex items-start gap-3 rounded-2xl border border-line p-4 text-fg no-underline transition hover:border-accent hover:bg-chip hover:no-underline";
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
      <div className="card mx-auto max-w-[620px] p-6">
        <h1 className="text-2xl font-bold tracking-tight">Welcome! Let&apos;s add your portfolio</h1>
        <p className="mt-1 text-muted">Your dashboard appears here after the first refresh. Only you can see it.</p>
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
              <b className="block">Add holdings by hand</b>
              <span className="text-sm text-muted">Stocks, funds, gold, your home, loans and CDs</span>
            </span>
          </Link>
        </div>
      </div>
    </>
  );
}
