"use client";

import { useState } from "react";

import { api, errorMessage } from "@/lib/api";
import { formatDateTime } from "@/lib/format";

export function Acknowledge({ reportId, acknowledgedAt }: { reportId: string; acknowledgedAt: string | null }) {
  const [at, setAt] = useState(acknowledgedAt);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (at) {
    return <div className="notice success" role="status">You confirmed receipt on {formatDateTime(at)}.</div>;
  }
  return (
    <div className="panel stack">
      {error && <div className="notice error" role="alert">{error}</div>}
      <p>Let the school know you’ve received this report.</p>
      <div className="row">
        <button
          type="button"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            setError(null);
            try {
              const result = await api<{ acknowledged_at: string }>(`/family/reports/${reportId}/acknowledge`, { method: "POST" });
              setAt(result.acknowledged_at);
            } catch (err) {
              setError(errorMessage(err));
            } finally {
              setBusy(false);
            }
          }}
        >
          Confirm receipt
        </button>
      </div>
    </div>
  );
}
