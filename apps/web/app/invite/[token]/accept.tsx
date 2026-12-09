"use client";

import { useEffect, useState } from "react";

import { api, errorMessage } from "@/lib/api";
import { ROLE_LABEL } from "@/lib/format";
import type { Me } from "@/lib/types";

type Invitation = {
  email: string;
  full_name: string;
  role: string;
  school: string;
  pupil: string | null;
  has_account: boolean;
};

export function AcceptInvitation({ token }: { token: string }) {
  const [invitation, setInvitation] = useState<Invitation | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Invitation>(`/invitations/${encodeURIComponent(token)}`)
      .then(setInvitation)
      .catch((err) => setLoadError(errorMessage(err)));
  }, [token]);

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = String(form.get("password") ?? "");
    if (!invitation?.has_account && password !== form.get("confirm")) {
      setError("The passwords don't match.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const me = await api<Me>(`/invitations/${encodeURIComponent(token)}/accept`, { body: { password } });
      window.location.assign(me.roles.includes("guardian") && me.roles.length === 1 ? "/family" : "/");
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  if (loadError) {
    return (
      <div className="stack">
        <h1>Invitation unavailable</h1>
        <div className="notice error" role="alert">{loadError}</div>
      </div>
    );
  }
  if (!invitation) return <p role="status">Loading your invitation…</p>;

  return (
    <div className="stack-lg">
      <div>
        <p className="eyebrow">{invitation.school}</p>
        <h1>Welcome, {invitation.full_name}</h1>
        <p className="lede">
          {invitation.role === "guardian"
            ? `You've been invited to see ${invitation.pupil ?? "your child"}'s school reports.`
            : `You've been invited as ${ROLE_LABEL[invitation.role]?.toLowerCase() ?? invitation.role}.`}
        </p>
      </div>
      <form className="panel stack" onSubmit={onSubmit} noValidate>
        {error && <div className="notice error" role="alert">{error}</div>}
        <div className="field">
          <label htmlFor="email">Email</label>
          <input id="email" value={invitation.email} readOnly autoComplete="username" />
        </div>
        {invitation.has_account ? (
          <div className="field">
            <label htmlFor="password">Your current password</label>
            <span className="hint">You already have an account. Confirm it to add this access.</span>
            <input id="password" name="password" type="password" autoComplete="current-password" required />
          </div>
        ) : (
          <>
            <div className="field">
              <label htmlFor="password">Choose a password</label>
              <span className="hint">At least 10 characters. A short sentence is easy to remember.</span>
              <input id="password" name="password" type="password" autoComplete="new-password" minLength={10} required />
            </div>
            <div className="field">
              <label htmlFor="confirm">Confirm password</label>
              <input id="confirm" name="confirm" type="password" autoComplete="new-password" required />
            </div>
          </>
        )}
        <button type="submit" disabled={busy}>{busy ? "Setting up…" : "Accept invitation"}</button>
      </form>
    </div>
  );
}
