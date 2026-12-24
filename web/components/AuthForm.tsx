"use client";

import { Eye, EyeOff } from "lucide-react";
import { useId, useState } from "react";
import { fieldClass } from "@/lib/auth";

/** Google's own multicolor "G", as its sign-in branding rules require. */
export function GoogleButton({ label = "Continue with Google", disabled, onClick }: { label?: string; disabled?: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="inline-flex w-full cursor-pointer items-center justify-center gap-3 rounded-xl border border-[#747775] bg-white px-4 py-2.5 text-[15px] font-medium text-[#1f1f1f] transition hover:bg-slate-50 disabled:cursor-default disabled:opacity-60"
    >
      <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true">
        <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
        <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
        <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
        <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
      </svg>
      {label}
    </button>
  );
}

export function PasswordField({ label, value, onChange, autoComplete, hint }: { label: string; value: string; onChange: (v: string) => void; autoComplete: "current-password" | "new-password"; hint?: string }) {
  const [shown, setShown] = useState(false);
  const id = useId();
  return (
    <div className="text-sm">
      <label htmlFor={id} className="mb-1 block font-medium">
        {label}
      </label>
      <div className="relative">
        <input
          id={id}
          aria-describedby={hint ? `${id}-hint` : undefined}
          className={`${fieldClass} pr-11`}
          type={shown ? "text" : "password"}
          autoComplete={autoComplete}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          minLength={autoComplete === "new-password" ? 10 : undefined}
          maxLength={128}
          required
        />
        <button
          type="button"
          onClick={() => setShown(!shown)}
          aria-label={shown ? "Hide password" : "Show password"}
          className="absolute inset-y-0 right-0 grid w-11 cursor-pointer place-items-center text-muted hover:text-fg"
        >
          {shown ? <EyeOff size={17} /> : <Eye size={17} />}
        </button>
      </div>
      {hint && (
        <div id={`${id}-hint`} className="mt-1 text-xs text-muted">
          {hint}
        </div>
      )}
    </div>
  );
}

export function Notice({ kind, children }: { kind: "error" | "info" | "success"; children: React.ReactNode }) {
  const color = {
    error: "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300",
    info: "bg-chip text-fg",
    success: "bg-emerald-50 text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300",
  }[kind];
  return (
    <p role={kind === "error" ? "alert" : "status"} className={`m-0 rounded-xl px-3 py-2.5 text-sm ${color}`}>
      {children}
    </p>
  );
}
