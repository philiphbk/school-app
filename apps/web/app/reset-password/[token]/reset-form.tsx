"use client";

import { useEffect, useState } from "react";

import { api, errorMessage } from "@/lib/api";

const MIN_LENGTH = 10;

export function ResetPasswordForm({ token }: { token: string }) {
  const [email, setEmail] = useState<string | null>(null);
  const [invalid, setInvalid] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  useEffect(() => {
    api<{ email: string }>(`/auth/password-reset/${encodeURIComponent(token)}`)
      .then((r) => setEmail(r.email))
      .catch((err) => setInvalid(errorMessage(err)));
  }, [token]);

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = String(form.get("password") ?? "");
    if (password.length < MIN_LENGTH) {
      setError(`Use a password of at least ${MIN_LENGTH} characters.`);
      return;
    }
    if (password !== form.get("confirm")) {
      setError("The two passwords don’t match.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api(`/auth/password-reset/${encodeURIComponent(token)}`, { body: { password } });
      setDone(true);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  if (invalid) {
    return (
      <div className="stack">
        <h1>Link not valid</h1>
        <div className="notice error" role="alert">{invalid}</div>
        <a href="/forgot-password">Ask for a new link</a>
      </div>
    );
  }
  if (done) {
    return (
      <div className="stack" role="status">
        <h1>Password changed</h1>
        <p>You’ve been signed out everywhere else. Sign in with your new password.</p>
        <a className="button" href="/sign-in">Sign in</a>
      </div>
    );
  }
  if (!email) return <p role="status">Checking your link…</p>;
  return (
    <>
      <div>
        <h1>Choose a new password</h1>
        <p className="lede">For {email}</p>
      </div>
      <form className="panel stack" onSubmit={onSubmit} noValidate>
        {error && <div className="notice error" role="alert">{error}</div>}
        <input type="email" name="username" autoComplete="username" value={email} readOnly hidden />
        <div className="field">
          <label htmlFor="password">New password</label>
          <input id="password" name="password" type="password" autoComplete="new-password" minLength={MIN_LENGTH} required aria-describedby="password-hint" />
          <span id="password-hint" className="hint">At least {MIN_LENGTH} characters. A short phrase is easy to remember.</span>
        </div>
        <div className="field">
          <label htmlFor="confirm">Type it again</label>
          <input id="confirm" name="confirm" type="password" autoComplete="new-password" required />
        </div>
        <button type="submit" disabled={busy}>{busy ? "Saving…" : "Save new password"}</button>
      </form>
    </>
  );
}
