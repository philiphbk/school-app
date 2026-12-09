"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { InvoiceForm, type InvoiceDraft } from "@/components/invoice-form";
import { TermPicker } from "@/components/term-picker";
import { api, errorMessage } from "@/lib/api";
import { formatNaira, plural } from "@/lib/format";
import type { TermInfo } from "@/lib/types";

type Overview = {
  term: TermInfo;
  online: "off" | "test" | "live";
  totals: { invoiced_kobo: number; paid_kobo: number; outstanding_kobo: number };
  classes: {
    id: string;
    name: string;
    pupils: number;
    invoices: number;
    settled: number;
    invoiced_kobo: number;
    paid_kobo: number;
    outstanding_kobo: number;
  }[];
};

const ONLINE_LABEL = {
  off: "Online payment is off. Guardians pay at the school office.",
  test: "Paystack is in test mode. No real money moves.",
  live: "Paystack is live. Guardians can pay online.",
};

export function FeesOverview() {
  const [termId, setTermId] = useState<string | null>(null);
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [classId, setClassId] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ kind: "success" | "error"; text: string } | null>(null);

  const load = useCallback(async () => {
    if (!termId) return;
    try {
      setData(await api<Overview>(`/fees?term_id=${termId}`));
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, [termId]);

  useEffect(() => {
    setData(null);
    load();
  }, [load]);

  async function issue(draft: InvoiceDraft): Promise<boolean> {
    if (!classId || !termId) {
      setResult({ kind: "error", text: "Choose a class." });
      return false;
    }
    setBusy(true);
    setResult(null);
    try {
      const done = await api<{ created: number; skipped: number }>("/fees/invoices/bulk", {
        body: { ...draft, term_id: termId, class_group_id: classId },
      });
      const name = data?.classes.find((c) => c.id === classId)?.name ?? "the class";
      setResult({
        kind: "success",
        text: `Issued ${plural(done.created, "invoice")} to ${name}.${done.skipped ? ` ${plural(done.skipped, "pupil")} already had “${draft.title}” and ${done.skipped === 1 ? "was" : "were"} skipped.` : ""}`,
      });
      await load();
      return true;
    } catch (err) {
      setResult({ kind: "error", text: errorMessage(err) });
      return false;
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <h1>Fees</h1>
          <p className="lede">Invoices, payments and balances for the term. Amounts are in naira.</p>
        </div>
        <TermPicker value={termId} onChange={setTermId} />
      </div>
      <nav className="row" aria-label="Fees pages">
        <Link className="button secondary" href="/staff/fees/payments">Payments received</Link>
        <Link className="button secondary" href="/staff/fees/reconciliation">Online payments and reconciliation</Link>
      </nav>
      {error && <div className="notice error" role="alert">{error}</div>}
      {!data && !error && <p role="status">Loading…</p>}
      {data && (
        <>
          <p className={`notice ${data.online === "live" ? "success" : "info"}`}>{ONLINE_LABEL[data.online]}</p>
          <dl className="stats">
            <div><dt>Invoiced</dt><dd>{formatNaira(data.totals.invoiced_kobo)}</dd></div>
            <div><dt>Paid</dt><dd>{formatNaira(data.totals.paid_kobo)}</dd></div>
            <div><dt>Outstanding</dt><dd>{formatNaira(data.totals.outstanding_kobo)}</dd></div>
          </dl>
          <section className="stack">
            <h2>Classes</h2>
            {data.classes.length === 0 ? (
              <p className="muted">No pupils are enrolled this term.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Class</th>
                      <th scope="col" className="num">Pupils</th>
                      <th scope="col" className="num">Invoices settled</th>
                      <th scope="col" className="num">Invoiced</th>
                      <th scope="col" className="num">Paid</th>
                      <th scope="col" className="num">Outstanding</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.classes.map((c) => (
                      <tr key={c.id}>
                        <th scope="row">
                          <Link href={`/staff/fees/classes/${c.id}?term=${data.term.id}`}>{c.name}</Link>
                        </th>
                        <td className="num">{c.pupils}</td>
                        <td className="num">{c.invoices ? `${c.settled} of ${c.invoices}` : "None issued"}</td>
                        <td className="num">{formatNaira(c.invoiced_kobo)}</td>
                        <td className="num">{formatNaira(c.paid_kobo)}</td>
                        <td className="num strong">{formatNaira(c.outstanding_kobo)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
          {data.classes.length > 0 && (
            <section className="panel stack">
              <h2>Invoice a class</h2>
              <p className="muted small">
                Every pupil in the class gets their own numbered invoice for {data.term.label}. Pupils who already have an
                invoice with this title are skipped, so it is safe to run again after new pupils join.
              </p>
              <InvoiceForm idPrefix="bulk" submitLabel="Issue invoices" busy={busy} onSubmit={issue}>
                <div className="field">
                  <label htmlFor="bulk-class">Class</label>
                  <select id="bulk-class" value={classId} onChange={(e) => setClassId(e.target.value)} required>
                    <option value="">Choose a class</option>
                    {data.classes.map((c) => (
                      <option key={c.id} value={c.id}>{c.name} ({plural(c.pupils, "pupil")})</option>
                    ))}
                  </select>
                </div>
              </InvoiceForm>
              {result && <div className={`notice ${result.kind}`} role={result.kind === "error" ? "alert" : "status"}>{result.text}</div>}
            </section>
          )}
        </>
      )}
    </div>
  );
}
