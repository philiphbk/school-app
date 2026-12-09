"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { InvoiceList, PaymentList } from "@/components/fee-statement";
import { InvoiceForm, type InvoiceDraft } from "@/components/invoice-form";
import { TermPicker } from "@/components/term-picker";
import { api, errorMessage } from "@/lib/api";
import { formatNaira, parseNaira, METHOD_LABEL } from "@/lib/format";
import type { FeeAccount, PupilSummary } from "@/lib/types";

type Account = FeeAccount & { pupil: PupilSummary };
type Message = { kind: "success" | "error"; text: string } | null;

function localToday(): string {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
}

const MANUAL_METHODS = ["cash", "transfer", "pos", "cheque"] as const;

export function PupilAccount({ pupilId }: { pupilId: string }) {
  const [data, setData] = useState<Account | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<Message>(null);
  const [busy, setBusy] = useState(false);
  const [termId, setTermId] = useState<string | null>(null);
  const [payment, setPayment] = useState({ amount: "", method: "cash", reference: "", received_on: localToday(), invoice_id: "", note: "" });

  const load = useCallback(async () => {
    try {
      setData(await api<Account>(`/fees/pupils/${pupilId}`));
    } catch (err) {
      setError(errorMessage(err));
    }
  }, [pupilId]);

  useEffect(() => {
    load();
  }, [load]);

  async function run(action: () => Promise<string>) {
    setBusy(true);
    setMessage(null);
    try {
      const text = await action();
      setMessage({ kind: "success", text });
      await load();
      return true;
    } catch (err) {
      setMessage({ kind: "error", text: errorMessage(err) });
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function recordPayment(event: React.FormEvent) {
    event.preventDefault();
    const amount = parseNaira(payment.amount);
    if (!amount) {
      setMessage({ kind: "error", text: "Enter the amount received in naira, such as 25,000." });
      return;
    }
    const ok = await run(async () => {
      const done = await api<{ receipt_number: string; credit_kobo: number }>(`/fees/pupils/${pupilId}/payments`, {
        body: {
          amount_kobo: amount,
          method: payment.method,
          received_on: payment.received_on,
          reference: payment.reference.trim() || null,
          invoice_id: payment.invoice_id || null,
          note: payment.note.trim() || null,
        },
      });
      return `Recorded ${formatNaira(amount)} as receipt ${done.receipt_number}.${done.credit_kobo ? ` ${formatNaira(done.credit_kobo)} is held as credit for the next invoice.` : ""}`;
    });
    if (ok) setPayment((p) => ({ ...p, amount: "", reference: "", note: "", invoice_id: "" }));
  }

  async function issue(draft: InvoiceDraft) {
    if (!termId) return false;
    return run(async () => {
      const done = await api<{ number: string }>(`/fees/pupils/${pupilId}/invoices`, { body: { ...draft, term_id: termId } });
      return `Issued invoice ${done.number}.`;
    });
  }

  function voidInvoice(id: string, number: string) {
    const reason = window.prompt(`Why is invoice ${number} being cancelled? This is kept in the record.`);
    if (!reason || reason.trim().length < 3) return;
    run(async () => {
      await api(`/fees/invoices/${id}/void`, { body: { reason } });
      return `Invoice ${number} cancelled.`;
    });
  }

  function reverse(id: string, number: string, amount: number) {
    const reason = window.prompt(
      `Reverse receipt ${number} for ${formatNaira(amount)}? A reversal receipt is added and the money is owed again. Give the reason:`,
    );
    if (!reason || reason.trim().length < 3) return;
    run(async () => {
      const done = await api<{ receipt_number: string }>(`/fees/payments/${id}/reverse`, { body: { reason } });
      return `Receipt ${number} reversed by ${done.receipt_number}.`;
    });
  }

  if (error) return <div className="notice error" role="alert">{error}</div>;
  if (!data) return <p role="status">Loading…</p>;
  const open = data.invoices.filter((i) => !i.voided && i.balance_kobo > 0);
  const needsReference = payment.method !== "cash";

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <p className="eyebrow"><Link href="/staff/fees">Fees</Link></p>
          <h1>{data.pupil.name}</h1>
          <p className="lede">{data.pupil.admission_number}</p>
        </div>
      </div>
      <dl className="stats">
        <div><dt>Balance owed</dt><dd>{formatNaira(data.balance_kobo)}</dd></div>
        <div><dt>Credit held</dt><dd>{formatNaira(data.credit_kobo)}</dd></div>
      </dl>
      {message && <div className={`notice ${message.kind}`} role={message.kind === "error" ? "alert" : "status"}>{message.text}</div>}

      <section className="panel stack">
        <h2>Record a payment</h2>
        <form className="stack" onSubmit={recordPayment} noValidate>
          <div className="inline-fields">
            <div className="field">
              <label htmlFor="pay-amount">Amount received (₦)</label>
              <input id="pay-amount" inputMode="decimal" placeholder="25,000" value={payment.amount} onChange={(e) => setPayment({ ...payment, amount: e.target.value })} required />
            </div>
            <div className="field">
              <label htmlFor="pay-method">Method</label>
              <select id="pay-method" value={payment.method} onChange={(e) => setPayment({ ...payment, method: e.target.value })}>
                {MANUAL_METHODS.map((m) => <option key={m} value={m}>{METHOD_LABEL[m]}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="pay-ref">Reference {needsReference ? "" : <span className="hint">(optional)</span>}</label>
              <input id="pay-ref" value={payment.reference} maxLength={120} required={needsReference} onChange={(e) => setPayment({ ...payment, reference: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor="pay-date">Date received</label>
              <input id="pay-date" type="date" max={localToday()} value={payment.received_on} onChange={(e) => setPayment({ ...payment, received_on: e.target.value })} required />
            </div>
          </div>
          <div className="inline-fields">
            <div className="field">
              <label htmlFor="pay-invoice">Pay first towards</label>
              <select id="pay-invoice" value={payment.invoice_id} onChange={(e) => setPayment({ ...payment, invoice_id: e.target.value })}>
                <option value="">Oldest invoice first</option>
                {open.map((i) => <option key={i.id} value={i.id}>{i.number} · {i.title} ({formatNaira(i.balance_kobo)} owed)</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="pay-note">Note <span className="hint">(optional)</span></label>
              <input id="pay-note" value={payment.note} maxLength={500} onChange={(e) => setPayment({ ...payment, note: e.target.value })} />
            </div>
          </div>
          <p className="small muted">Anything paid beyond the open invoices is held as credit and used on the next invoice.</p>
          <div className="row"><button type="submit" disabled={busy}>Record payment</button></div>
        </form>
      </section>

      <section className="stack">
        <h2>Invoices</h2>
        <InvoiceList
          invoices={data.invoices}
          action={(inv) =>
            inv.paid_kobo === 0 ? (
              <button type="button" className="secondary" disabled={busy} onClick={() => voidInvoice(inv.id, inv.number)}>
                Cancel invoice<span className="visually-hidden"> {inv.number}</span>
              </button>
            ) : null
          }
        />
      </section>

      <section className="stack">
        <h2>Payments</h2>
        <PaymentList
          payments={data.payments}
          showRecorder
          receiptHref={(p) => `/api/v1/fees/payments/${p.id}/receipt.pdf`}
          action={(p) =>
            !p.is_reversal && !p.reversed ? (
              <button type="button" className="secondary" disabled={busy} onClick={() => reverse(p.id, p.receipt_number, p.amount_kobo)}>
                Reverse<span className="visually-hidden"> {p.receipt_number}</span>
              </button>
            ) : null
          }
        />
      </section>

      <details className="panel">
        <summary><strong>Add an invoice for {data.pupil.first_name} only</strong></summary>
        <div className="stack" style={{ marginTop: "var(--s2)" }}>
          <TermPicker value={termId} onChange={setTermId} />
          <InvoiceForm idPrefix="one" submitLabel="Issue invoice" busy={busy} onSubmit={issue} />
        </div>
      </details>
    </div>
  );
}
