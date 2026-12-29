"use client";

import { Check, Copy } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { Notice } from "@/components/AuthForm";
import { auth, fieldClass, inviteLink, type Invites, loadInvites, primaryClass } from "@/lib/auth";

const day = (seconds: number) => new Date(seconds * 1000).toLocaleDateString("en-US", { month: "short", day: "numeric" });

/** Owner only: make, share and cancel the links that let other people create an account. */
export function Invite() {
  const [list, setList] = useState<Invites | null>(null);
  const [name, setName] = useState("");
  const [link, setLink] = useState<{ name: string; url: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = (work: Promise<void>) => {
    setError(null);
    work.catch((e) => setError(e instanceof Error ? e.message : String(e)));
  };

  useEffect(() => run(loadInvites().then(setList)), []);

  const create = (e: FormEvent) => {
    e.preventDefault();
    run(
      auth<Invites>("invites", { name }).then((r) => {
        setList(r);
        setLink({ name: name.trim(), url: inviteLink(r.invite!) });
        setCopied(false);
        setName("");
      }),
    );
  };

  const cancel = (id: string) =>
    run(
      auth<Invites>("invites", { cancel: id }).then((r) => {
        setList(r);
        setLink(null);
      }),
    );

  const thisComputerOnly = typeof window !== "undefined" && ["127.0.0.1", "localhost"].includes(window.location.hostname);
  return (
    <div className="card">
      <h2>Invite family</h2>
      <p className="mt-0 mb-4 text-muted">Only people you invite can create an account. Each link works once, for 7 days.</p>
      {error && (
        <div className="mb-4">
          <Notice kind="error">{error}</Notice>
        </div>
      )}
      <form onSubmit={create} className="flex flex-col gap-3">
        <label className="block text-sm">
          <span className="mb-1 block font-medium">Who is it for?</span>
          <input className={fieldClass} value={name} onChange={(e) => setName(e.target.value)} placeholder="Their name" autoComplete="off" maxLength={60} required />
        </label>
        <button type="submit" className={primaryClass}>
          Create invite link
        </button>
      </form>

      {link && (
        <div className="mt-4 rounded-xl border border-line p-3">
          <label className="block text-sm">
            <span className="mb-1 block font-medium">Link for {link.name}</span>
            <input className={fieldClass} value={link.url} readOnly onFocus={(e) => e.target.select()} />
          </label>
          <button
            type="button"
            className="mt-2 inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-line px-3 py-1.5 text-sm font-semibold hover:bg-chip"
            onClick={() =>
              run(
                navigator.clipboard.writeText(link.url).then(
                  () => setCopied(true),
                  () => Promise.reject(new Error("Couldn't copy it. Select the link and copy it yourself.")),
                ),
              )
            }
          >
            {copied ? <Check size={15} /> : <Copy size={15} />} {copied ? "Copied" : "Copy link"}
          </button>
          <p className="mt-2 mb-0 text-sm text-muted">
            Copy it now; it won&apos;t be shown again.
            {thisComputerOnly && " For now it only opens on this computer, and you need to sign out first."}
          </p>
        </div>
      )}

      {!!list?.invites.length && (
        <>
          <h3 className="mt-5 mb-1 text-sm font-semibold">Not used yet</h3>
          <ul className="m-0 list-none p-0">
            {list.invites.map((i) => (
              <li key={i.id} className="flex items-center justify-between gap-3 border-t border-line py-2">
                <span className="min-w-0">
                  <span className="block truncate">{i.name}</span>
                  <span className="text-sm text-muted">Expires {day(i.expires)}</span>
                </span>
                <button type="button" aria-label={`Cancel the invite for ${i.name}`} className="cursor-pointer rounded-lg border border-line px-3 py-1 text-sm font-semibold hover:bg-chip" onClick={() => cancel(i.id)}>
                  Cancel
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      {list && (
        <>
          <h3 className="mt-5 mb-1 text-sm font-semibold">Has an account</h3>
          <ul className="m-0 list-none p-0">
            {list.people.map((p) => (
              <li key={p.email} className="border-t border-line py-2">
                <span className="block truncate">
                  {p.name}
                  {p.owner && <span className="text-muted"> (you)</span>}
                </span>
                <span className="block truncate text-sm text-muted">{p.email}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
