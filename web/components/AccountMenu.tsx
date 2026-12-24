"use client";

import { LogOut, UserRound } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { loadMe, signOut, type User } from "@/lib/auth";

/** Who is signed in, with account and sign-out links. The browser's popover handles Escape and clicks outside. */
export function AccountMenu() {
  const [user, setUser] = useState<User | null>(null);
  const [at, setAt] = useState({ top: 0, right: 0 });
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!process.env.NEXT_PUBLIC_DEMO) loadMe().then((m) => setUser(m.user)).catch(() => {});
  }, []);

  if (!user) return null;
  const item = "flex w-full cursor-pointer items-center gap-2 rounded-lg px-3 py-2 text-left text-sm font-medium text-fg no-underline hover:bg-chip hover:no-underline";
  return (
    <>
      <button
        ref={button}
        popoverTarget="account-menu"
        aria-label={`Account: ${user.email}`}
        onClick={() => {
          const r = button.current!.getBoundingClientRect();
          setAt({ top: r.bottom + 8, right: document.documentElement.clientWidth - r.right });
        }}
        className="grid size-9 cursor-pointer place-items-center rounded-full bg-white text-sm font-bold text-sky-800 ring-1 ring-white/40 transition hover:bg-white/90"
      >
        {user.name.charAt(0).toUpperCase()}
      </button>
      <div id="account-menu" popover="auto" style={{ position: "fixed", inset: "auto", margin: 0, ...at }} className="w-60 rounded-2xl border border-line bg-card p-1.5 text-fg shadow-lg">
        <div className="mb-1 border-b border-line px-3 py-2">
          <div className="truncate font-semibold">{user.name}</div>
          <div className="truncate text-xs text-muted">{user.email}</div>
        </div>
        <Link href="/account/" className={item}>
          <UserRound size={15} /> Your account
        </Link>
        <button type="button" className={item} onClick={() => signOut()}>
          <LogOut size={15} /> Sign out
        </button>
      </div>
    </>
  );
}
