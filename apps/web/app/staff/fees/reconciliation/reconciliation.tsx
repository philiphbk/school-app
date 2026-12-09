"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { api, errorMessage } from "@/lib/api";
import { formatDateTime, formatNaira } from "@/lib/format";
import type { PupilSummary } from "@/lib/types";

type Attempt = {
  id?: string;
  reference: string;
  pupil: PupilSummary;
  invoice: string;
  amount_kobo: number;
  status: string;
  detail?: string | null;
  created_at: string;
};

type Report = {
  mode: "off" | "test" | "live";
  counts: Record<string, number>;
  needs_attention: Attempt[];
  attempts: Attempt[];
  events: {
    event: string;
    reference: string | null;
    amount_kobo: number | null;
    currency: string | null;
    signature_valid: boolean;
    outcome: string;
    detail: string | null;
    received_at: string;
  }[];
};

const STATUS: Record<string, string> = {
  initialized: "Started",
  succeeded: "Paid",
  failed: "Failed",
  abandoned: "Abandoned",
  mismatch: "Amount mismatch",
};

const OUTCOME: Record<string, string> = {
  bad_signature: "Bad signature",
  unknown_reference: "Unknown reference",
  unreachable: "Paystack unreachable",
  review: "Refund or dispute",
  mismatch: "Amount mismatch",
  failed: "Not successful",
  pending: "Pending",
};

export function Reconciliation() {
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await api<Report>("/fees/reconciliation"));
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function check(reference: string) {
    setBusy(reference);
    setMessage(null);
    try {
      const result = await api<{ status: string }>(`/fees/online/${encodeURIComponent(reference)}/check`, { body: {} });
      setMessage(`${reference}: ${STATUS[result.status] ?? result.status}.`);
      await load();
    } catch (err) {
      setMessage(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  if (error) return <div className="notice error" role="alert">{error}</div>;
  if (!data) return <p role="status">Loading…</p>;

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <p className="eyebrow"><Link href="/staff/fees">Fees</Link></p>
          <h1>Online payments</h1>
          <p className="lede">
            A receipt is made only after the school’s server asks Paystack and the amount, currency and reference match.
          </p>
        </div>
      </div>
      <p className="notice info">
        Paystack mode:{" "}
        <span className="strong">{data.mode === "off" ? "off" : data.mode === "test" ? "test (no real money)" : "live"}</span>.
        Compare the paid list below with the Paystack dashboard’s transactions and settlements.
      </p>
      {message && <div className="notice info" role="status">{message}</div>}

      <section className="stack">
        <h2>Needs attention</h2>
        {data.needs_attention.length === 0 ? (
          <p className="muted">Nothing to check. Payments started over an hour ago and not finished, and amount mismatches, appear here.</p>
        ) : (
          <ul className="card-list">
            {data.needs_attention.map((a) => (
              <li key={a.reference} className="card">
                <div className="grow">
                  <strong>{a.pupil.name}</strong> · {a.invoice} · {formatNaira(a.amount_kobo)}{" "}
                  <span className={`badge ${a.status}`}>{STATUS[a.status] ?? a.status}</span>
                  <span className="small muted" style={{ display: "block" }}>{a.reference} · started {formatDateTime(a.created_at)}</span>
                  {a.detail && <span className="small" style={{ display: "block" }}>{a.detail}</span>}
                </div>
                {a.status === "initialized" ? (
                  <button type="button" className="secondary" disabled={busy === a.reference} onClick={() => check(a.reference)}>
                    Ask Paystack again
                  </button>
                ) : (
                  <span className="small muted">Check the Paystack dashboard, then record or refund by hand.</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="stack">
        <h2>Webhook events to review</h2>
        {data.events.length === 0 ? (
          <p className="muted">No rejected or unusual Paystack notifications.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Received</th>
                  <th scope="col">Event</th>
                  <th scope="col">Reference</th>
                  <th scope="col" className="num">Amount</th>
                  <th scope="col">Outcome</th>
                </tr>
              </thead>
              <tbody>
                {data.events.map((e, i) => (
                  <tr key={i}>
                    <td>{formatDateTime(e.received_at)}</td>
                    <td>{e.event}</td>
                    <td className="small">{e.reference ?? "—"}</td>
                    <td className="num">{e.amount_kobo != null ? `${e.currency ?? ""} ${formatNaira(e.amount_kobo)}` : "—"}</td>
                    <td>
                      <span className={`badge ${e.outcome}`}>{OUTCOME[e.outcome] ?? e.outcome}</span>
                      {e.detail && <span className="small muted" style={{ display: "block" }}>{e.detail}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="stack">
        <h2>Recent online payments</h2>
        {data.attempts.length === 0 ? (
          <p className="muted">No guardian has paid online yet.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Started</th>
                  <th scope="col">Pupil</th>
                  <th scope="col">Invoice</th>
                  <th scope="col">Reference</th>
                  <th scope="col" className="num">Amount</th>
                  <th scope="col">Status</th>
                </tr>
              </thead>
              <tbody>
                {data.attempts.map((a) => (
                  <tr key={a.reference}>
                    <td>{formatDateTime(a.created_at)}</td>
                    <td><Link href={`/staff/fees/pupils/${a.pupil.id}`}>{a.pupil.name}</Link></td>
                    <td>{a.invoice}</td>
                    <td className="small">{a.reference}</td>
                    <td className="num">{formatNaira(a.amount_kobo)}</td>
                    <td><span className={`badge ${a.status}`}>{STATUS[a.status] ?? a.status}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
