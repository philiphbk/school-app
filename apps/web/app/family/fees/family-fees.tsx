"use client";

import { useEffect, useState } from "react";

import { InvoiceList, PaymentList } from "@/components/fee-statement";
import { api, errorMessage } from "@/lib/api";
import { formatNaira, parseNaira } from "@/lib/format";
import type { FeeAccount, InvoiceInfo } from "@/lib/types";

type ChildFees = FeeAccount & { pupil: { id: string; name: string; first_name: string }; online: boolean };

function PayOnline({ invoice }: { invoice: InvoiceInfo }) {
  const [amount, setAmount] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function pay(event: React.FormEvent) {
    event.preventDefault();
    const kobo = amount.trim() ? parseNaira(amount) : null;
    if (amount.trim() && !kobo) {
      setError("Enter an amount in naira, such as 20,000, or leave it empty to pay the full balance.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const started = await api<{ authorization_url: string }>(`/family/invoices/${invoice.id}/pay`, {
        body: { amount_kobo: kobo },
      });
      window.location.assign(started.authorization_url);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <form className="stack" onSubmit={pay} noValidate style={{ minWidth: "14rem" }}>
      <div className="field">
        <label htmlFor={`amount-${invoice.id}`}>
          Amount to pay <span className="hint">(leave empty for {formatNaira(invoice.balance_kobo)})</span>
        </label>
        <input id={`amount-${invoice.id}`} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
      </div>
      <button type="submit" disabled={busy}>
        {busy ? "Opening Paystack…" : "Pay online"}
        <span className="visually-hidden"> for {invoice.number}</span>
      </button>
      {error && <p className="field-error" role="alert">{error}</p>}
    </form>
  );
}

export function FamilyFees() {
  const [children, setChildren] = useState<ChildFees[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      const list = await api<{ children: { pupil: { id: string } }[] }>("/family/children");
      return Promise.all(list.children.map((c) => api<ChildFees>(`/family/children/${c.pupil.id}/fees`)));
    })()
      .then(setChildren)
      .catch((err) => setError(errorMessage(err)));
  }, []);

  if (error) return <div className="notice error" role="alert">{error}</div>;
  if (!children) return <p role="status">Loading…</p>;

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <h1>School fees</h1>
          <p className="lede">Invoices, payments and receipts for each child.</p>
        </div>
      </div>
      {children.length === 0 && <div className="notice info">No children are linked to your account.</div>}
      {children.map((child) => (
        <section key={child.pupil.id} className="panel stack">
          <div className="row">
            <h2 className="grow">{child.pupil.name}</h2>
            {child.balance_kobo > 0 ? (
              <span className="badge owing">{formatNaira(child.balance_kobo)} to pay</span>
            ) : (
              <span className="badge paid">Nothing to pay</span>
            )}
          </div>
          {child.credit_kobo > 0 && (
            <p className="notice info">{formatNaira(child.credit_kobo)} paid in advance will be used on the next invoice.</p>
          )}
          {!child.online && child.balance_kobo > 0 && (
            <p className="small muted">Pay at the school office. Bring your invoice number; you will get a receipt.</p>
          )}
          <InvoiceList
            invoices={child.invoices}
            action={(inv) => (child.online && inv.balance_kobo > 0 ? <PayOnline invoice={inv} /> : null)}
          />
          <h3>Payments</h3>
          <PaymentList payments={child.payments} receiptHref={(p) => `/api/v1/family/payments/${p.id}/receipt.pdf`} />
        </section>
      ))}
    </div>
  );
}
