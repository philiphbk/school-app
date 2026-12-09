"use client";

import { useState } from "react";

import { parseNaira, formatNaira } from "@/lib/format";

export type InvoiceDraft = {
  title: string;
  due_on: string | null;
  lines: { description: string; amount_kobo: number }[];
};

type Line = { description: string; amount: string };

/** Title, due date and fee lines; amounts are typed in naira and sent in kobo. */
export function InvoiceForm({
  idPrefix,
  submitLabel,
  busy,
  onSubmit,
  children,
}: {
  idPrefix: string;
  submitLabel: string;
  busy: boolean;
  onSubmit: (draft: InvoiceDraft) => Promise<boolean>;
  children?: React.ReactNode;
}) {
  const [title, setTitle] = useState("School fees");
  const [due, setDue] = useState("");
  const [lines, setLines] = useState<Line[]>([{ description: "Tuition", amount: "" }]);
  const [error, setError] = useState<string | null>(null);

  const amounts = lines.map((l) => parseNaira(l.amount));
  const total = amounts.reduce<number>((sum, a) => sum + (a ?? 0), 0);

  function update(index: number, patch: Partial<Line>) {
    setLines((all) => all.map((l, i) => (i === index ? { ...l, ...patch } : l)));
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const bad = lines.findIndex((l, i) => !l.description.trim() || !amounts[i]);
    if (bad >= 0) {
      setError(`Line ${bad + 1}: enter a description and an amount in naira, such as 45,000.`);
      return;
    }
    setError(null);
    const ok = await onSubmit({
      title: title.trim(),
      due_on: due || null,
      lines: lines.map((l, i) => ({ description: l.description.trim(), amount_kobo: amounts[i] as number })),
    });
    if (ok) setLines([{ description: "Tuition", amount: "" }]);
  }

  return (
    <form className="stack" onSubmit={submit} noValidate>
      {children}
      <div className="inline-fields">
        <div className="field">
          <label htmlFor={`${idPrefix}-title`}>Invoice title</label>
          <input id={`${idPrefix}-title`} value={title} onChange={(e) => setTitle(e.target.value)} required minLength={2} maxLength={120} />
        </div>
        <div className="field">
          <label htmlFor={`${idPrefix}-due`}>Due date <span className="hint">(optional)</span></label>
          <input id={`${idPrefix}-due`} type="date" value={due} onChange={(e) => setDue(e.target.value)} />
        </div>
      </div>
      <fieldset className="fee-lines">
        <legend>Fee lines</legend>
        {lines.map((line, i) => (
          <div key={i} className="fee-line">
            <div className="field">
              <label htmlFor={`${idPrefix}-desc-${i}`}>Description</label>
              <input id={`${idPrefix}-desc-${i}`} value={line.description} maxLength={200} onChange={(e) => update(i, { description: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor={`${idPrefix}-amt-${i}`}>Amount (₦)</label>
              <input
                id={`${idPrefix}-amt-${i}`}
                inputMode="decimal"
                value={line.amount}
                placeholder="45,000"
                aria-invalid={line.amount !== "" && amounts[i] === null}
                onChange={(e) => update(i, { amount: e.target.value })}
              />
            </div>
            <button
              type="button"
              className="secondary"
              disabled={lines.length === 1}
              onClick={() => setLines((all) => all.filter((_, j) => j !== i))}
            >
              Remove<span className="visually-hidden"> line {i + 1}</span>
            </button>
          </div>
        ))}
        <div className="row">
          <button type="button" className="secondary" onClick={() => setLines((all) => [...all, { description: "", amount: "" }])} disabled={lines.length >= 30}>
            Add a line
          </button>
          <span className="strong">Total {formatNaira(total)}</span>
        </div>
      </fieldset>
      {error && <div className="notice error" role="alert">{error}</div>}
      <div className="row">
        <button type="submit" disabled={busy}>{busy ? "Working…" : submitLabel}</button>
      </div>
    </form>
  );
}
