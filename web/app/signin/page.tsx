"use client";

import { Loader2 } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { GoogleButton, Notice, PasswordField } from "@/components/AuthForm";
import { Logo } from "@/components/Logo";
import { auth, continueWithGoogle, fieldClass, forgetPerson, GOOGLE_ERRORS, inviteFromAddress, loadMe, type Me, primaryClass } from "@/lib/auth";

export default function SignInPage() {
  const [me, setMe] = useState<Me | null>(null);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [next, setNext] = useState("/");
  const [invite, setInvite] = useState("");

  useEffect(() => {
    forgetPerson();
    const q = new URLSearchParams(window.location.search);
    setNext(q.get("next") ?? "/");
    setError(GOOGLE_ERRORS[q.get("error") ?? ""] ?? null);
    const open = async () => {
      const m = await loadMe();
      const token = m.first ? "" : inviteFromAddress();
      if (token) {
        try {
          setName((await auth<{ name: string }>("invited", { invite: token })).name);
          setInvite(token);
          setCreating(true);
        } catch (e) {
          setError(e instanceof Error ? e.message : String(e));
        }
      } else setCreating(m.first);
      setMe(m);
    };
    open().catch(() => setError("Money Lens isn't responding. Start it with .\\run.ps1 -ServeOnly, then reload."));
    // Pasting an invite link while already on this page only changes the part after #, which doesn't load it again.
    const reload = () => window.location.reload();
    window.addEventListener("hashchange", reload);
    return () => window.removeEventListener("hashchange", reload);
  }, []);

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    run(async () => {
      const done = await auth<{ next: string }>(creating ? "signup" : "signin", { email, password, next, ...(creating && { name, invite }) });
      window.location.replace(done.next);
    });
  };

  return (
    <div className="mx-auto mt-[6vh] w-full max-w-[400px]">
      <div className="mb-6 flex flex-col items-center gap-3 text-center">
        <span className="rounded-2xl shadow-md">
          <Logo size={56} />
        </span>
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{creating ? "Create your account" : "Sign in to Money Lens"}</h1>
          <p className="mt-1 mb-0 text-muted">{creating ? "Track your own portfolio, privately." : "Welcome back."}</p>
        </div>
      </div>

      <div className="card flex flex-col gap-4 p-6">
        {me?.first && <Notice kind="info">This is the first account on this computer, so it gets the portfolio that&apos;s already here.</Notice>}
        {invite && creating && <Notice kind="info">You&apos;re invited to Money Lens. Your portfolio will be your own: other people here can&apos;t see it in the app.</Notice>}
        {error && <Notice kind="error">{error}</Notice>}

        {me?.google && (
          <>
            <GoogleButton disabled={busy} onClick={() => run(() => continueWithGoogle({ next, invite }))} />
            <div className="flex items-center gap-3 text-xs text-muted" aria-hidden="true">
              <span className="h-px flex-1 bg-line" /> or <span className="h-px flex-1 bg-line" />
            </div>
          </>
        )}

        <form onSubmit={submit} className="flex flex-col gap-4">
          {creating && (
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Name</span>
              <input className={fieldClass} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} maxLength={60} />
            </label>
          )}
          <label className="block text-sm">
            <span className="mb-1 block font-medium">Email</span>
            <input className={fieldClass} type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </label>
          <PasswordField
            label="Password"
            value={password}
            onChange={setPassword}
            autoComplete={creating ? "new-password" : "current-password"}
            hint={creating ? "At least 10 characters. A few unrelated words work well." : undefined}
          />
          <button type="submit" className={primaryClass} disabled={busy || !me}>
            {busy && <Loader2 size={16} className="animate-spin" />}
            {creating ? "Create account" : "Sign in"}
          </button>
        </form>
      </div>

      {invite ? (
        <p className="text-center text-sm text-muted">
          {creating ? "Already have an account?" : "New to Money Lens?"}{" "}
          <button
            type="button"
            className="cursor-pointer font-semibold text-accent hover:underline"
            onClick={() => {
              setCreating(!creating);
              setError(null);
            }}
          >
            {creating ? "Sign in" : "Create an account"}
          </button>
        </p>
      ) : (
        me && !me.first && <p className="text-center text-sm text-muted">New here? Money Lens is invite-only, so ask its owner for an invite link.</p>
      )}
      <p className="mt-3 text-center text-xs text-muted">Your portfolio stays on this computer.</p>
    </div>
  );
}
