"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { api, errorMessage } from "@/lib/api";
import { downloadCsv, formatNaira } from "@/lib/format";
import type { PupilSummary, TermInfo } from "@/lib/types";

type ClassData = {
  term: TermInfo;
  class_group: { id: string; name: string };
  titles: string[];
  pupils: {
    pupil: PupilSummary;
    invoices: { id: string; number: string; title: string }[];
    invoiced_kobo: number;
    paid_kobo: number;
    balance_kobo: number;
  }[];
};

export function ClassFees({ classId, termId }: { classId: string; termId: string | null }) {
  const [data, setData] = useState<ClassData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [owingOnly, setOwingOnly] = useState(false);

  useEffect(() => {
    api<ClassData>(`/fees/classes/${classId}${termId ? `?term_id=${termId}` : ""}`)
      .then(setData)
      .catch((err) => setError(errorMessage(err)));
  }, [classId, termId]);

  const rows = useMemo(
    () => (data ? data.pupils.filter((r) => !owingOnly || r.balance_kobo > 0) : []),
    [data, owingOnly],
  );

  if (error) return <div className="notice error" role="alert">{error}</div>;
  if (!data) return <p role="status">Loading…</p>;

  const total = (key: "invoiced_kobo" | "paid_kobo" | "balance_kobo") => data.pupils.reduce((s, r) => s + r[key], 0);

  function exportCsv() {
    if (!data) return;
    downloadCsv(`${data.class_group.name} fees ${data.term.label}.csv`, [
      ["Admission no.", "Pupil", "Invoices", "Invoiced (NGN)", "Paid (NGN)", "Balance (NGN)"],
      ...data.pupils.map((r) => [
        r.pupil.admission_number,
        r.pupil.name,
        r.invoices.map((i) => i.number).join(" "),
        (r.invoiced_kobo / 100).toFixed(2),
        (r.paid_kobo / 100).toFixed(2),
        (r.balance_kobo / 100).toFixed(2),
      ]),
    ]);
  }

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <p className="eyebrow"><Link href="/staff/fees">Fees</Link> · {data.term.label}</p>
          <h1>{data.class_group.name}</h1>
          <p className="lede">
            {data.titles.length ? `Invoices this term: ${data.titles.join(", ")}.` : "No invoices issued to this class this term."}
          </p>
        </div>
      </div>
      <dl className="stats">
        <div><dt>Invoiced</dt><dd>{formatNaira(total("invoiced_kobo"))}</dd></div>
        <div><dt>Paid</dt><dd>{formatNaira(total("paid_kobo"))}</dd></div>
        <div><dt>Outstanding</dt><dd>{formatNaira(total("balance_kobo"))}</dd></div>
      </dl>
      <div className="row">
        <label className="check">
          <input type="checkbox" checked={owingOnly} onChange={(e) => setOwingOnly(e.target.checked)} />
          Only pupils who owe
        </label>
        <button type="button" className="secondary" onClick={exportCsv}>Download CSV</button>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th scope="col">Pupil</th>
              <th scope="col">Admission no.</th>
              <th scope="col" className="num">Invoiced</th>
              <th scope="col" className="num">Paid</th>
              <th scope="col" className="num">Balance</th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.pupil.id}>
                <th scope="row"><Link href={`/staff/fees/pupils/${r.pupil.id}`}>{r.pupil.name}</Link></th>
                <td>{r.pupil.admission_number}</td>
                <td className="num">{formatNaira(r.invoiced_kobo)}</td>
                <td className="num">{formatNaira(r.paid_kobo)}</td>
                <td className="num strong">{formatNaira(r.balance_kobo)}</td>
                <td>
                  {r.invoices.length === 0 ? (
                    <span className="muted small">No invoice</span>
                  ) : r.balance_kobo > 0 ? (
                    <span className="badge owing">Owing</span>
                  ) : (
                    <span className="badge paid">Paid</span>
                  )}
                </td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr><td colSpan={6} className="muted">Every pupil in this class has paid.</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
