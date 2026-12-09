import { formatDate, formatNaira, METHOD_LABEL } from "@/lib/format";
import type { InvoiceInfo, PaymentInfo } from "@/lib/types";

/** A pupil's invoices, with optional actions for each open one. */
export function InvoiceList({
  invoices,
  action,
}: {
  invoices: InvoiceInfo[];
  action?: (invoice: InvoiceInfo) => React.ReactNode;
}) {
  if (invoices.length === 0) return <p className="muted">No invoices yet.</p>;
  return (
    <ul className="card-list">
      {invoices.map((inv) => (
        <li key={inv.id} className="card" style={{ alignItems: "flex-start" }}>
          <div className="grow stack">
            <div className="row">
              <h3 className={inv.voided ? "voided" : undefined}>{inv.title}</h3>
              <span className="small muted">{inv.number}{inv.term ? ` · ${inv.term}` : ""}{inv.due_on ? ` · due ${formatDate(inv.due_on)}` : ""}</span>
              {inv.voided ? (
                <span className="badge void">Cancelled</span>
              ) : inv.balance_kobo > 0 ? (
                <span className="badge owing">{formatNaira(inv.balance_kobo)} to pay</span>
              ) : (
                <span className="badge paid">Paid</span>
              )}
            </div>
            {inv.voided && inv.void_reason && <p className="small muted">Cancelled: {inv.void_reason}</p>}
            <table className="small">
              <tbody>
                {inv.lines.map((line, i) => (
                  <tr key={i}>
                    <td>{line.description}</td>
                    <td className="num">{formatNaira(line.amount_kobo)}</td>
                  </tr>
                ))}
                <tr>
                  <th scope="row">Total</th>
                  <td className="num strong">{formatNaira(inv.total_kobo)}</td>
                </tr>
                {inv.paid_kobo !== 0 && (
                  <tr>
                    <td>Paid</td>
                    <td className="num">{formatNaira(inv.paid_kobo)}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {action && !inv.voided && <div className="stack">{action(inv)}</div>}
        </li>
      ))}
    </ul>
  );
}

/** Receipts, newest first, with a receipt link and optional actions. */
export function PaymentList({
  payments,
  receiptHref,
  action,
  showRecorder = false,
}: {
  payments: PaymentInfo[];
  receiptHref: (payment: PaymentInfo) => string;
  action?: (payment: PaymentInfo) => React.ReactNode;
  showRecorder?: boolean;
}) {
  if (payments.length === 0) return <p className="muted">No payments yet.</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th scope="col">Receipt</th>
            <th scope="col">Date</th>
            <th scope="col">Method</th>
            <th scope="col" className="num">Amount</th>
            <th scope="col">Applied to</th>
            {showRecorder && <th scope="col">Recorded by</th>}
            <th scope="col"><span className="visually-hidden">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {payments.map((p) => (
            <tr key={p.id}>
              <th scope="row">
                <span className={p.reversed ? "voided" : undefined}>{p.receipt_number}</span>
                {p.reversed && <span className="badge reversed" style={{ marginLeft: 6 }}>Reversed</span>}
                {p.is_reversal && <span className="badge returned" style={{ marginLeft: 6 }}>Reversal</span>}
              </th>
              <td>{formatDate(p.received_on)}</td>
              <td>
                {METHOD_LABEL[p.method] ?? p.method}
                {p.reference && <span className="small muted" style={{ display: "block" }}>{p.reference}</span>}
              </td>
              <td className="num strong">{formatNaira(p.amount_kobo)}</td>
              <td className="small">
                {p.allocations.length ? p.allocations.map((a) => `${a.invoice_number} (${formatNaira(a.amount_kobo)})`).join(", ") : "Credit"}
                {p.note && <span className="muted" style={{ display: "block" }}>{p.note}</span>}
              </td>
              {showRecorder && <td className="small">{p.recorded_by}</td>}
              <td>
                <div className="row">
                  <a className="button secondary" href={receiptHref(p)} download>
                    Receipt<span className="visually-hidden"> {p.receipt_number} (PDF)</span>
                  </a>
                  {action?.(p)}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
