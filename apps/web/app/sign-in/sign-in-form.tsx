"use client";

import { useState } from "react";

import { api, ApiError, errorMessage } from "@/lib/api";
import type { Me } from "@/lib/types";

function homeFor(me: Me): string {
  if (me.roles.some((r) => r === "admin" || r === "coordinator" || r === "approver")) return "/staff/results";
  if (me.roles.includes("teacher")) return "/staff/marksheets";
  if (me.roles.includes("bursar")) return "/staff/fees";
  return "/family";
}

export function SignInForm({ next }: { next?: string }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [schools, setSchools] = useState<string[] | null>(null);

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const me = await api<Me>("/auth/login", {
        body: {
          email: form.get("email"),
          password: form.get("password"),
          school_slug: form.get("school") || undefined,
        },
      });
      window.location.assign(next ?? homeFor(me));
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && Array.isArray(err.data.schools)) {
        setSchools(err.data.schools as string[]);
        setError("Your account belongs to more than one school. Choose one.");
      } else {
        setError(errorMessage(err));
      }
      setBusy(false);
    }
  }

  return (
    <form className="panel stack" onSubmit={onSubmit} noValidate>
      {error && (
        <div className="notice error" role="alert">
          {error}
        </div>
      )}
      <div className="field">
        <label htmlFor="email">Email</label>
        <input id="email" name="email" type="email" autoComplete="username" required />
      </div>
      <div className="field">
        <label htmlFor="password">Password</label>
        <input id="password" name="password" type="password" autoComplete="current-password" required />
      </div>
      {schools && (
        <div className="field">
          <label htmlFor="school">School</label>
          <select id="school" name="school" required>
            {schools.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
        </div>
      )}
      <button type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      <p className="small">
        <a href="/forgot-password">Forgotten your password?</a>
      </p>
    </form>
  );
}
