"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api, errorMessage } from "@/lib/api";
import { formatNaira } from "@/lib/format";

type Status = {
  reference: string;
  status: "initialized" | "succeeded" | "failed" | "abandoned" | "mismatch";
  amount_kobo: number;
  invoice: { number: string; title: string };
  payment: { id: string; receipt_number: string } | null;
};

const CHECKS = [0, 3000, 6000, 12000, 20000];

/** Paystack sends the guardian here. The API asks Paystack before anything is shown as paid. */
export function PaymentReturn({ reference }: { reference: string }) {
  const [data, setData] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (data && data.status !== "initialized") return;
    if (attempt >= CHECKS.length) return;
    const timer = window.setTimeout(() => {
      api<Status>(`/family/payments/${encodeURIComponent(reference)}`)
        .then((d) => {
          setData(d);
          setError(null);
        })
        .catch((err) => setError(errorMessage(err)))
        .finally(() => setAttempt((n) => n + 1));
    }, CHECKS[attempt]);
    return () => window.clearTimeout(timer);
  }, [attempt, data, reference]);

  const waiting = !data || data.status === "initialized";
  const gaveUp = waiting && attempt >= CHECKS.length;

  return (
    <div className="narrow stack-lg" style={{ marginBlock: "var(--s4, 2rem)" }}>
      <h1>Payment</h1>
      {error && <div className="notice error" role="alert">{error}</div>}
      <div role="status" aria-live="polite">
        {waiting && !gaveUp && <p className="notice info">Checking your payment with Paystack…</p>}
        {gaveUp && (
          <div className="notice warning">
            Paystack hasn’t confirmed this payment yet. If money left your account, it will show here once Paystack confirms
            it, usually within a few minutes. You don’t need to pay again.{" "}
            <button type="button" className="link" onClick={() => setAttempt(0)}>Check again</button>
          </div>
        )}
        {data?.status === "succeeded" && data.payment && (
          <div className="notice success stack">
            <p>
              <strong>Payment received.</strong> {formatNaira(data.amount_kobo)} for {data.invoice.title} ({data.invoice.number}).
              Receipt {data.payment.receipt_number}.
            </p>
            <a className="button" href={`/api/v1/family/payments/${data.payment.id}/receipt.pdf`} download>
              Download receipt (PDF)
            </a>
          </div>
        )}
        {(data?.status === "failed" || data?.status === "abandoned") && (
          <p className="notice error">The payment didn’t go through and nothing was taken. You can try again from the fees page.</p>
        )}
        {data?.status === "mismatch" && (
          <p className="notice warning">
            Paystack reported a different amount for this payment, so the school office will check it before issuing a receipt.
            Quote reference {data.reference} if you contact them.
          </p>
        )}
      </div>
      <p><Link href="/family/fees">Back to school fees</Link></p>
    </div>
  );
}
