"use client";

import { useState } from "react";

import { api, errorMessage } from "@/lib/api";

type Outcome = { status: "sent_if_known" | "unavailable"; email: string };

export function ForgotPasswordForm() {
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const email = String(new FormData(event.currentTarget).get("email") ?? "").trim();
    if (!email.includes("@")) {
      setError("Enter the email address you sign in with.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await api<{ status: Outcome["status"] }>("/auth/password-reset", { body: { email } });
      setOutcome({ status: result.status, email });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (outcome?.status === "sent_if_known") {
    return (
      <div className="panel stack" role="status">
        <h2>Check your email</h2>
        <p>
          If <strong>{outcome.email}</strong> belongs to a GISL Schools account, a reset link is on its way. It works once
          and expires in one hour.
        </p>
        <p className="small muted">No email after a few minutes? Check your spam folder, or ask your school administrator.</p>
        <a href="/sign-in">Back to sign in</a>
      </div>
    );
  }
  if (outcome?.status === "unavailable") {
    return (
      <div className="panel stack" role="status">
        <h2>Ask your school</h2>
        <p>This school hasn’t set up email yet. Ask your school administrator to send you a new invitation link.</p>
        <a href="/sign-in">Back to sign in</a>
      </div>
    );
  }
  return (
    <form className="panel stack" onSubmit={onSubmit} noValidate>
      {error && <div className="notice error" role="alert">{error}</div>}
      <div className="field">
        <label htmlFor="email">Email</label>
        <input id="email" name="email" type="email" autoComplete="username" required />
      </div>
      <button type="submit" disabled={busy}>{busy ? "Sending…" : "Email me a reset link"}</button>
      <a href="/sign-in" className="small">Back to sign in</a>
    </form>
  );
}
