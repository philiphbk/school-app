"use client";

import { useState } from "react";

import type { InvitationResult } from "@/lib/types";

/** The result of an invitation: emailed, and a one-time link to copy. */
export function InviteLink({ result }: { result: InvitationResult }) {
  const [copied, setCopied] = useState(false);
  const url = `${window.location.origin}/invite/${result.token}`;
  return (
    <div className="notice success" role="status">
      <strong>{result.emailed ? `Invitation emailed to ${result.email}` : "Invitation created"}</strong>
      {result.emailed
        ? "If they need it sooner, you can also copy the link below. It works once, expires in 14 days and won’t be shown again."
        : "Send this link to the person by a channel you trust. It works once, expires in 14 days and won’t be shown again."}
      <div className="row" style={{ marginTop: 8 }}>
        <input readOnly value={url} aria-label="Invitation link" onFocus={(e) => e.currentTarget.select()} />
        <button
          type="button"
          className="secondary"
          onClick={async () => {
            await navigator.clipboard.writeText(url);
            setCopied(true);
          }}
        >
          {copied ? "Copied" : "Copy link"}
        </button>
      </div>
    </div>
  );
}
