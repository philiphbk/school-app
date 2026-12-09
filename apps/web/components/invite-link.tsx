"use client";

import { useState } from "react";

/** Shows a one-time invitation link to copy. It isn't shown again. */
export function InviteLink({ token }: { token: string }) {
  const [copied, setCopied] = useState(false);
  const url = `${window.location.origin}/invite/${token}`;
  return (
    <div className="notice success" role="status">
      <strong>Invitation created</strong>
      Send this link to the person by a channel you trust. It works once, expires in 14 days and won’t be shown again.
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
