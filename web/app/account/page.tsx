"use client";

import { ArrowLeft, CheckCircle2 } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useEffect, useState } from "react";
import { GoogleButton, Notice, PasswordField } from "@/components/AuthForm";
import { Invite } from "@/components/Invite";
import { auth, continueWithGoogle, GOOGLE_ERRORS, loadMe, type Me, primaryClass, signOut } from "@/lib/auth";

export default function AccountPage() {
  const [me, setMe] = useState<Me | null>(null);
  const [current, setCurrent] = useState("");
  const [fresh, setFresh] = useState("");
  const [note, setNote] = useState<{ kind: "error" | "success"; text: string } | null>(null);

  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    if (q.get("connected")) setNote({ kind: "success", text: "Google is connected. You can now sign in either way." });
    const failed = GOOGLE_ERRORS[q.get("error") ?? ""];
    if (failed) setNote({ kind: "error", text: failed });
    loadMe().then(setMe).catch((e) => setNote({ kind: "error", text: String(e) }));
  }, []);

  const run = (work: Promise<unknown>) => work.catch((e) => setNote({ kind: "error", text: e instanceof Error ? e.message : String(e) }));

  const changePassword = (e: FormEvent) => {
    e.preventDefault();
    run(
      auth("password", { current, new: fresh }).then(async () => {
        setCurrent("");
        setFresh("");
        setNote({ kind: "success", text: "Password saved. Your other devices are signed out." });
        setMe(await loadMe());
      }),
    );
  };

  const user = me?.user;
  const quiet = "cursor-pointer rounded-xl border border-line px-4 py-2 font-semibold hover:bg-chip";
  return (
    <div className="mx-auto max-w-[520px]">
      <Link href="/" className="inline-flex items-center gap-1.5 text-sm font-medium">
        <ArrowLeft size={15} /> Back to dashboard
      </Link>
      <h1 className="mt-4 mb-4 text-2xl font-bold tracking-tight">Your account</h1>
      {note && (
        <div className="mb-4">
          <Notice kind={note.kind}>{note.text}</Notice>
        </div>
      )}
      {user && (
        <>
          <div className="card">
            <div className="font-semibold">{user.name}</div>
            <div className="text-muted">{user.email}</div>
          </div>
          {user.owner && <Invite />}
          <div className="card">
            <h2>Google</h2>
            {user.google ? (
              <p className="m-0 flex items-center gap-2">
                <CheckCircle2 size={16} className="text-up" /> Connected
              </p>
            ) : me.google ? (
              <GoogleButton label="Connect Google" onClick={() => run(continueWithGoogle({ link: true }))} />
            ) : (
              <p className="m-0 text-muted">Google sign-in isn&apos;t set up on this computer yet.</p>
            )}
          </div>
          <div className="card">
            <h2>{user.password ? "Change password" : "Add a password"}</h2>
            <form onSubmit={changePassword} className="flex flex-col gap-4">
              {user.password && <PasswordField label="Current password" value={current} onChange={setCurrent} autoComplete="current-password" />}
              <PasswordField label="New password" value={fresh} onChange={setFresh} autoComplete="new-password" hint="At least 10 characters." />
              <button type="submit" className={primaryClass}>
                Save password
              </button>
            </form>
          </div>
          <div className="card">
            <h2>Sign out</h2>
            <div className="flex flex-wrap gap-3">
              <button type="button" className={quiet} onClick={() => run(signOut())}>
                Sign out
              </button>
              <button type="button" className={quiet} onClick={() => run(signOut(true))}>
                Sign out everywhere
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
