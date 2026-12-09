"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api, errorMessage } from "@/lib/api";
import { downloadCsv, formatDate, formatNaira, METHOD_LABEL } from "@/lib/format";
import type { PupilSummary } from "@/lib/types";

type Listing = {
  start: string;
  end: string;
  total_kobo: number;
  by_method: Record<string, number>;
  payments: {
    id: string;
    receipt_number: string;
    pupil: PupilSummary;
    amount_kobo: number;
    method: string;
    reference: string | null;
    received_on: string;
    is_reversal: boolean;
  }[];
};

export function PaymentsReceived() {
  const [range, setRange] = useState<{ start: string; end: string } | null>(null);
  const [data, setData] = useState<Listing | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const query = range ? `?start=${range.start}&end=${range.end}` : "";
    api<Listing>(`/fees/payments${query}`)
      .then((d) => {
        setData(d);
        setError(null);
      })
      .catch((err) => setError(errorMessage(err)));
  }, [range]);

  function exportCsv() {
    if (!data) return;
    downloadCsv(`Payments ${data.start} to ${data.end}.csv`, [
      ["Receipt", "Date", "Admission no.", "Pupil", "Method", "Reference", "Amount (NGN)"],
      ...data.payments.map((p) => [
        p.receipt_number,
        p.received_on,
        p.pupil.admission_number,
        p.pupil.name,
        METHOD_LABEL[p.method] ?? p.method,
        p.reference,
        (p.amount_kobo / 100).toFixed(2),
      ]),
    ]);
  }

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <p className="eyebrow"><Link href="/staff/fees">Fees</Link></p>
          <h1>Payments received</h1>
          <p className="lede">Every receipt by the date the money was received. Reversals show as negative amounts.</p>
        </div>
      </div>
      {data && (
        <form
          className="inline-fields"
          onSubmit={(e) => {
            e.preventDefault();
            const form = new FormData(e.currentTarget);
            setRange({ start: String(form.get("start")), end: String(form.get("end")) });
          }}
        >
          <div className="field">
            <label htmlFor="from">From</label>
            <input id="from" name="start" type="date" defaultValue={data.start} required />
          </div>
          <div className="field">
            <label htmlFor="to">To</label>
            <input id="to" name="end" type="date" defaultValue={data.end} required />
          </div>
          <div className="row">
            <button type="submit" className="secondary">Show</button>
            <button type="button" className="secondary" onClick={exportCsv}>Download CSV</button>
          </div>
        </form>
      )}
      {error && <div className="notice error" role="alert">{error}</div>}
      {!data && !error && <p role="status">Loading…</p>}
      {data && (
        <>
          <dl className="stats">
            <div><dt>Total {formatDate(data.start)} – {formatDate(data.end)}</dt><dd>{formatNaira(data.total_kobo)}</dd></div>
            {Object.entries(data.by_method).map(([method, kobo]) => (
              <div key={method}><dt>{METHOD_LABEL[method] ?? method}</dt><dd>{formatNaira(kobo)}</dd></div>
            ))}
          </dl>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Receipt</th>
                  <th scope="col">Date</th>
                  <th scope="col">Pupil</th>
                  <th scope="col">Method</th>
                  <th scope="col" className="num">Amount</th>
                </tr>
              </thead>
              <tbody>
                {data.payments.map((p) => (
                  <tr key={p.id}>
                    <th scope="row">
                      <a href={`/api/v1/fees/payments/${p.id}/receipt.pdf`} download>{p.receipt_number}</a>
                    </th>
                    <td>{formatDate(p.received_on)}</td>
                    <td><Link href={`/staff/fees/pupils/${p.pupil.id}`}>{p.pupil.name}</Link></td>
                    <td>
                      {METHOD_LABEL[p.method] ?? p.method}
                      {p.reference && <span className="small muted" style={{ display: "block" }}>{p.reference}</span>}
                    </td>
                    <td className="num strong">{formatNaira(p.amount_kobo)}</td>
                  </tr>
                ))}
                {data.payments.length === 0 && (
                  <tr><td colSpan={5} className="muted">No payments in these dates.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
