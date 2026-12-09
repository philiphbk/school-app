"use client";

import { useState } from "react";

import { api, errorMessage } from "@/lib/api";

export function PasswordForm() {
  const [message, setMessage] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const form = new FormData(formEl);
    if (form.get("new_password") !== form.get("confirm")) {
      setMessage({ kind: "error", text: "The new passwords don't match." });
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      await api("/auth/password", {
        body: { current_password: form.get("current_password"), new_password: form.get("new_password") },
      });
      formEl.reset();
      setMessage({ kind: "success", text: "Password changed. You've been signed out on other devices." });
    } catch (err) {
      setMessage({ kind: "error", text: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="panel stack" onSubmit={onSubmit}>
      <h2>Change password</h2>
      {message && (
        <div className={`notice ${message.kind}`} role={message.kind === "error" ? "alert" : "status"}>
          {message.text}
        </div>
      )}
      <div className="field">
        <label htmlFor="current_password">Current password</label>
        <input id="current_password" name="current_password" type="password" autoComplete="current-password" required />
      </div>
      <div className="field">
        <label htmlFor="new_password">New password</label>
        <span className="hint">At least 10 characters.</span>
        <input id="new_password" name="new_password" type="password" autoComplete="new-password" minLength={10} required />
      </div>
      <div className="field">
        <label htmlFor="confirm">Confirm new password</label>
        <input id="confirm" name="confirm" type="password" autoComplete="new-password" required />
      </div>
      <button type="submit" disabled={busy}>{busy ? "Saving…" : "Change password"}</button>
    </form>
  );
}
