import { apiUrl } from "@/lib/data";

export type User = { email: string; name: string; owner: boolean; password: boolean; google: boolean };
export type Me = { user: User | null; google: boolean; first: boolean };

const HEADERS = { "Content-Type": "application/json", "X-MoneyLens": "1" };

export const loadMe = (): Promise<Me> => fetch(apiUrl("auth/me"), { headers: HEADERS, cache: "no-store" }).then((r) => r.json());

export async function auth<T = unknown>(action: string, body: unknown = {}): Promise<T> {
  const r = await fetch(apiUrl(`auth/${action}`), { method: "POST", headers: HEADERS, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error ?? "Something went wrong; try again");
  return j as T;
}

/** What this browser remembers for one person and must not show the next. The light/dark choice stays. */
export function forgetPerson() {
  for (const key of Object.keys(localStorage)) if (key !== "theme") localStorage.removeItem(key);
  sessionStorage.clear();
}

export async function signOut(everywhere = false) {
  await auth("signout", { everywhere });
  forgetPerson();
  window.location.replace("/signin/");
}

export async function continueWithGoogle(options: { next?: string; link?: boolean }) {
  const { url } = await auth<{ url: string }>("google", options);
  window.location.assign(url);
}

/** Messages for ?error= codes set by the server after a Google sign-in (pipeline/serve.py). */
export const GOOGLE_ERRORS: Record<string, string> = {
  "google-cancelled": "Google sign-in was cancelled.",
  "google-expired": "That Google sign-in expired. Try again.",
  "google-failed": "Google sign-in didn't work. Try again.",
  "google-taken": "That Google account already belongs to another Money Lens account.",
  "use-password": "You already have an account with this email. Sign in with your password, then connect Google on your account page.",
};

export const fieldClass =
  "w-full rounded-xl border border-line bg-card px-3 py-2.5 text-[15px] text-fg outline-none transition placeholder:text-muted focus:border-accent focus:ring-3 focus:ring-sky-500/20";
export const primaryClass =
  "inline-flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl bg-brand px-4 py-2.5 text-[15px] font-semibold text-white shadow-sm transition hover:brightness-110 disabled:cursor-default disabled:opacity-60";
