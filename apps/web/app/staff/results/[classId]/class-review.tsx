"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { StatusBadge } from "@/components/status-badge";
import { api, errorMessage } from "@/lib/api";
import { formatDateTime, plural } from "@/lib/format";
import type { PupilSummary, Release, ReportSummary, SubjectLine, TermInfo } from "@/lib/types";
import { useMe } from "@/lib/use-me";

type Blocker = { kind: string; message: string; marksheet_id?: string; subject?: string };
type SheetRow = { id: string; subject: string; status: string; return_reason: string | null; submitted_at: string | null };
type Review = {
  term: TermInfo;
  class_group: { id: string; name: string };
  blockers: Blocker[];
  can_approve: boolean;
  needs_correction_reason: boolean;
  marksheets: SheetRow[];
  broadsheet: { pupil: PupilSummary; subjects: SubjectLine[]; summary: ReportSummary }[];
  releases: Release[];
};
type ReleaseDetail = Release & {
  pupils_with_guardian: number;
  pupils_needing_print: PupilSummary[];
};

type Notice = { kind: "success" | "error" | "warning" | "info"; text: string };

export function ClassReview({ classId, termId }: { classId: string; termId: string }) {
  const { has } = useMe();
  const [review, setReview] = useState<Review | null>(null);
  const [pending, setPending] = useState<ReleaseDetail | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [busy, setBusy] = useState(false);
  const [correctionReason, setCorrectionReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [returning, setReturning] = useState<SheetRow | null>(null);
  const [reopen, setReopen] = useState<Set<string>>(new Set());
  const returnDialog = useRef<HTMLDialogElement>(null);
  const correctionDialog = useRef<HTMLDialogElement>(null);
  const withdrawDialog = useRef<HTMLDialogElement>(null);

  const load = useCallback(async () => {
    const data = await api<Review>(`/results/${classId}/review?term_id=${termId}`);
    setReview(data);
    const waiting = data.releases.find((r) => r.status === "approved");
    setPending(waiting ? await api<ReleaseDetail>(`/releases/${waiting.id}`) : null);
    setConfirmed(false);
  }, [classId, termId]);

  useEffect(() => {
    load().catch((err) => setNotice({ kind: "error", text: errorMessage(err) }));
  }, [load]);

  async function act(action: () => Promise<string>) {
    setBusy(true);
    setNotice(null);
    try {
      const text = await action();
      await load();
      setNotice({ kind: "success", text });
    } catch (err) {
      setNotice({ kind: "error", text: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  if (!review) {
    return notice ? <div className="notice error" role="alert">{notice.text}</div> : <p role="status">Loading class…</p>;
  }

  const approver = has("admin", "approver");
  const published = review.releases.find((r) => r.status === "published");
  const subjects = review.broadsheet[0]?.subjects.map((s) => s.subject) ?? review.marksheets.map((m) => m.subject);

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <p className="eyebrow">
            <Link href="/staff/results">Results overview</Link> · {review.term.label}
          </p>
          <h1>{review.class_group.name}</h1>
          <p className="lede">
            {plural(review.broadsheet.length, "pupil")} · {plural(review.marksheets.length, "subject")}
            {published ? ` · version ${published.revision} released ${formatDateTime(published.published_at)}` : ""}
          </p>
        </div>
      </div>

      {notice && (
        <div className={`notice ${notice.kind}`} role={notice.kind === "error" ? "alert" : "status"}>
          {notice.text}
        </div>
      )}

      {pending && (
        <section className="panel stack" aria-labelledby="release-title">
          <h2 id="release-title">Release version {pending.revision} to guardians</h2>
          <p>
            Approved by {pending.approved_by} on {formatDateTime(pending.approved_at)}.{" "}
            <strong>Approved. Guardians are still waiting for release.</strong>
          </p>
          {pending.correction_reason && (
            <p>
              Correction: {pending.correction_reason} This version replaces version {pending.revision - 1} for guardians
              when released.
            </p>
          )}
          <dl className="report-summary">
            <div><dt>Class</dt><dd>{review.class_group.name}</dd></div>
            <div><dt>Term</dt><dd>{review.term.label}</dd></div>
            <div><dt>Reports</dt><dd>{pending.report_count}</dd></div>
            <div><dt>Pupils with a verified guardian</dt><dd>{pending.pupils_with_guardian}</dd></div>
            <div><dt>Need printed copies</dt><dd>{pending.pupils_needing_print.length}</dd></div>
          </dl>
          {pending.pupils_needing_print.length > 0 && (
            <details>
              <summary>Pupils who need printed copies</summary>
              <ul>
                {pending.pupils_needing_print.map((p) => (
                  <li key={p.id}>
                    <Link href={`/staff/pupils/${p.id}`}>{p.name}</Link> ({p.admission_number})
                  </li>
                ))}
              </ul>
            </details>
          )}
          <div className="row">
            <Link className="button secondary" href={`/staff/releases/${pending.id}/print`}>Print approved reports</Link>
            <a className="button secondary" href={`/api/v1/releases/${pending.id}/export.csv`}>Export CSV</a>
          </div>
          {approver && (
            <>
              <label className="check">
                <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
                I’ve checked these reports. Release {plural(pending.report_count, "report")} for {review.class_group.name},{" "}
                {review.term.label}.
              </label>
              <div className="row">
                <button
                  type="button"
                  disabled={!confirmed || busy}
                  onClick={() =>
                    act(async () => {
                      const result = await api<ReleaseDetail & { guardians_emailed?: number }>(
                        `/releases/${pending.id}/publish`,
                        { body: { expected_reports: pending.report_count } },
                      );
                      const emailed = result.guardians_emailed
                        ? ` Emailing ${plural(result.guardians_emailed, "guardian")}.`
                        : "";
                      return `Released ${plural(result.report_count, "report")}. ${plural(result.pupils_needing_print.length, "pupil needs", "pupils need")} printed copies.${emailed}`;
                    })
                  }
                >
                  Release to guardians
                </button>
                <button type="button" className="secondary" disabled={busy} onClick={() => withdrawDialog.current?.showModal()}>
                  Withdraw approval
                </button>
              </div>
            </>
          )}
        </section>
      )}

      {review.blockers.length > 0 && (
        <section className="notice warning" aria-labelledby="blockers-title">
          <strong id="blockers-title">Not ready to approve</strong>
          <ul style={{ margin: "4px 0 0", paddingLeft: "1.25rem" }}>
            {review.blockers.map((b, i) => (
              <li key={i}>
                {b.marksheet_id ? <Link href={`/staff/marksheets/${b.marksheet_id}`}>{b.message}</Link> : b.message}
              </li>
            ))}
          </ul>
          {review.blockers.some((b) => b.kind === "mixed_policy") && has("admin", "coordinator") && (
            <div className="row" style={{ marginTop: 8 }}>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() =>
                  act(async () => {
                    const open = review.marksheets.filter((m) => m.status !== "approved");
                    for (const m of open) await api(`/marksheets/${m.id}/adopt-policy`, { method: "POST" });
                    return `Moved ${plural(open.length, "subject")} to the current grading policy.`;
                  })
                }
              >
                Move unapproved subjects to the current policy
              </button>
            </div>
          )}
        </section>
      )}

      <section className="stack" aria-labelledby="subjects-title">
        <h2 id="subjects-title">Subjects</h2>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Subject</th>
                <th scope="col">Status</th>
                <th scope="col">Submitted</th>
                <th scope="col"><span className="visually-hidden">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {review.marksheets.map((m) => (
                <tr key={m.id}>
                  <th scope="row"><Link href={`/staff/marksheets/${m.id}`}>{m.subject}</Link></th>
                  <td>
                    <StatusBadge status={m.status} />
                    {m.return_reason && <span className="small muted" style={{ display: "block" }}>{m.return_reason}</span>}
                  </td>
                  <td>{formatDateTime(m.submitted_at)}</td>
                  <td className="num">
                    {approver && m.status === "submitted" && (
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => {
                          setReturning(m);
                          returnDialog.current?.showModal();
                        }}
                      >
                        Return for correction
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {approver && !pending && (
        <section className="panel stack" aria-labelledby="approve-title">
          <h2 id="approve-title">{published ? "Approve a corrected version" : "Approve reports"}</h2>
          {review.can_approve ? (
            <>
              <p>
                Approving freezes {plural(review.broadsheet.length, "report")} exactly as shown below. Guardians see nothing
                until you release them.
              </p>
              {review.needs_correction_reason && (
                <div className="field">
                  <label htmlFor="correction-reason">Reason for the correction</label>
                  <span className="hint">Kept with the new version and shown to staff in the report history.</span>
                  <textarea
                    id="correction-reason"
                    value={correctionReason}
                    onChange={(e) => setCorrectionReason(e.target.value)}
                    maxLength={1000}
                  />
                </div>
              )}
              <div className="row">
                <button
                  type="button"
                  disabled={busy || (review.needs_correction_reason && correctionReason.trim().length < 3)}
                  onClick={() =>
                    act(async () => {
                      const release = await api<Release>(`/results/${classId}/approve`, {
                        body: { term_id: termId, correction_reason: correctionReason || undefined },
                      });
                      setCorrectionReason("");
                      return `Approved version ${release.revision}: ${plural(release.report_count, "report")}. Guardians are still waiting for release.`;
                    })
                  }
                >
                  Approve reports
                </button>
              </div>
            </>
          ) : (
            <p className="muted">
              {review.blockers.length
                ? "Resolve the items above first."
                : published
                  ? "Everything submitted has been released. To change a released report, open a correction."
                  : "Waiting for teachers to submit."}
            </p>
          )}
          {published && !review.can_approve && review.blockers.length === 0 && (
            <div className="row">
              <button type="button" className="secondary" onClick={() => correctionDialog.current?.showModal()}>
                Open a correction
              </button>
            </div>
          )}
        </section>
      )}

      <section className="stack" aria-labelledby="broadsheet-title">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h2 id="broadsheet-title">Broadsheet</h2>
          <span className="small muted">Live from saved marks · select a pupil to preview their report</span>
        </div>
        {review.broadsheet.length === 0 ? (
          <p className="muted">No pupils or subjects yet.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col" className="sticky-col">Pupil</th>
                  {subjects.map((s) => (
                    <th scope="col" className="num" key={s}>{s}</th>
                  ))}
                  <th scope="col" className="num">Average</th>
                  <th scope="col">Grade</th>
                  <th scope="col" className="num">Position</th>
                </tr>
              </thead>
              <tbody>
                {review.broadsheet.map((row) => (
                  <tr key={row.pupil.id}>
                    <th scope="row" className="sticky-col">
                      <Link href={`/staff/reports/${row.pupil.id}?term=${termId}`}>{row.pupil.name}</Link>
                    </th>
                    {row.subjects.map((s) => (
                      <td className="num" key={s.subject_id}>
                        {s.total ?? (s.status === "absent" ? "ABS" : s.status === "exempt" ? "EX" : <span className="cell-error">Missing</span>)}
                      </td>
                    ))}
                    <td className="num strong">{row.summary.average ?? "—"}</td>
                    <td>{row.summary.grade ?? ""}</td>
                    <td className="num">{row.summary.position ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {review.releases.length > 0 && (
        <section className="stack" aria-labelledby="history-title">
          <h2 id="history-title">Versions</h2>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Version</th>
                  <th scope="col">Status</th>
                  <th scope="col">Approved</th>
                  <th scope="col">Released</th>
                  <th scope="col">Reason</th>
                  <th scope="col"><span className="visually-hidden">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {review.releases.map((r) => (
                  <tr key={r.id}>
                    <th scope="row">{r.revision}</th>
                    <td><StatusBadge status={r.status} /></td>
                    <td>{r.approved_by} · {formatDateTime(r.approved_at)}</td>
                    <td>{r.published_at ? `${r.published_by} · ${formatDateTime(r.published_at)}` : "—"}</td>
                    <td>{r.correction_reason ?? ""}</td>
                    <td className="num">
                      {r.status !== "withdrawn" && (
                        <div className="row row-end">
                          <Link href={`/staff/releases/${r.id}/print`}>Print</Link>
                          <a href={`/api/v1/releases/${r.id}/export.csv`}>CSV</a>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <dialog ref={returnDialog} aria-labelledby="return-title">
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            const reason = String(new FormData(e.currentTarget).get("reason") ?? "");
            const sheet = returning;
            returnDialog.current?.close();
            if (sheet)
              act(async () => {
                await api(`/marksheets/${sheet.id}/return`, { body: { reason } });
                return `${sheet.subject} returned to the teacher with your note.`;
              });
          }}
        >
          <h2 id="return-title">Return {returning?.subject} for correction</h2>
          <div className="field">
            <label htmlFor="return-reason">What needs changing?</label>
            <span className="hint">The teacher sees this next to the marksheet.</span>
            <textarea id="return-reason" name="reason" required minLength={3} maxLength={1000} />
          </div>
          <div className="row row-end">
            <button type="button" className="secondary" onClick={() => returnDialog.current?.close()}>Cancel</button>
            <button type="submit">Return marksheet</button>
          </div>
        </form>
      </dialog>

      <dialog ref={correctionDialog} aria-labelledby="correction-title">
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            const reason = String(new FormData(e.currentTarget).get("reason") ?? "");
            correctionDialog.current?.close();
            act(async () => {
              await api(`/results/${classId}/corrections`, {
                body: { term_id: termId, marksheet_ids: [...reopen], reason },
              });
              setReopen(new Set());
              return `Reopened ${plural(reopen.size, "subject")}. Guardians keep the current version until you release a corrected one.`;
            });
          }}
        >
          <h2 id="correction-title">Open a correction</h2>
          <p>Reopened subjects go back to their teachers. Released reports stay unchanged until the corrected version is approved and released.</p>
          <fieldset>
            <legend>Subjects to reopen</legend>
            {review.marksheets
              .filter((m) => m.status === "approved")
              .map((m) => (
                <label className="check" key={m.id}>
                  <input
                    type="checkbox"
                    checked={reopen.has(m.id)}
                    onChange={(e) => {
                      const next = new Set(reopen);
                      if (e.target.checked) next.add(m.id);
                      else next.delete(m.id);
                      setReopen(next);
                    }}
                  />
                  {m.subject}
                </label>
              ))}
          </fieldset>
          <div className="field">
            <label htmlFor="reopen-reason">Reason</label>
            <textarea id="reopen-reason" name="reason" required minLength={3} maxLength={1000} />
          </div>
          <div className="row row-end">
            <button type="button" className="secondary" onClick={() => correctionDialog.current?.close()}>Cancel</button>
            <button type="submit" disabled={reopen.size === 0}>Reopen subjects</button>
          </div>
        </form>
      </dialog>

      <dialog ref={withdrawDialog} aria-labelledby="withdraw-title">
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            const reason = String(new FormData(e.currentTarget).get("reason") ?? "");
            withdrawDialog.current?.close();
            if (pending)
              act(async () => {
                await api(`/releases/${pending.id}/withdraw`, { body: { reason } });
                return "Approval withdrawn. The subjects are back in review.";
              });
          }}
        >
          <h2 id="withdraw-title">Withdraw approval</h2>
          <p>Nothing has been released yet. The subjects go back to “Submitted” so you can return or re-approve them.</p>
          <div className="field">
            <label htmlFor="withdraw-reason">Reason</label>
            <textarea id="withdraw-reason" name="reason" required minLength={3} maxLength={1000} />
          </div>
          <div className="row row-end">
            <button type="button" className="secondary" onClick={() => withdrawDialog.current?.close()}>Cancel</button>
            <button type="submit" className="danger">Withdraw approval</button>
          </div>
        </form>
      </dialog>
    </div>
  );
}
