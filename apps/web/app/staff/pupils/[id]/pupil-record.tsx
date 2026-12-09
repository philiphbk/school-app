"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { DeliveryStatus } from "@/components/delivery-status";
import { InviteLink } from "@/components/invite-link";
import { StatusBadge } from "@/components/status-badge";
import { api, errorMessage } from "@/lib/api";
import { formatDate, formatDateTime } from "@/lib/format";
import type { Delivery, InvitationResult, PupilSummary, Release, ReportSummary } from "@/lib/types";

type History = {
  pupil: PupilSummary;
  enrollments: { year: string; class_group: string; status: string }[];
  reports: {
    report_id: string;
    term: { name: string; academic_year: string };
    class_group: { name: string };
    summary: ReportSummary;
    release: Release;
    acknowledgments: number;
  }[];
};
type Guardians = {
  guardians: { link_id: string; full_name: string; email: string; verified_at: string }[];
  pending_invitations: { id: string; email: string; full_name: string; expires_at: string; delivery: Delivery | null }[];
  email_enabled: boolean;
};

export function PupilRecord({ id }: { id: string }) {
  const [history, setHistory] = useState<History | null>(null);
  const [guardians, setGuardians] = useState<Guardians | null>(null);
  const [notice, setNotice] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [inviteResult, setInviteResult] = useState<InvitationResult | null>(null);

  const load = useCallback(async () => {
    const [h, g] = await Promise.all([api<History>(`/pupils/${id}/history`), api<Guardians>(`/pupils/${id}/guardians`)]);
    setHistory(h);
    setGuardians(g);
  }, [id]);

  useEffect(() => {
    load().catch((err) => setNotice({ kind: "error", text: errorMessage(err) }));
  }, [load]);

  async function invite(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const form = new FormData(formEl);
    setNotice(null);
    try {
      const result = await api<InvitationResult>(`/pupils/${id}/guardian-invitations`, {
        body: { email: form.get("email"), full_name: form.get("full_name") },
      });
      setInviteResult(result);
      formEl.reset();
      await load();
    } catch (err) {
      setNotice({ kind: "error", text: errorMessage(err) });
    }
  }

  async function revokeLink(linkId: string, name: string) {
    if (!window.confirm(`Remove ${name}'s access to this pupil's reports?`)) return;
    try {
      await api(`/guardian-links/${linkId}/revoke`, { method: "POST" });
      setNotice({ kind: "success", text: `${name} no longer has access.` });
      await load();
    } catch (err) {
      setNotice({ kind: "error", text: errorMessage(err) });
    }
  }

  async function resendInvitation(invitationId: string, name: string) {
    setNotice(null);
    try {
      setInviteResult(await api<InvitationResult>(`/invitations/${invitationId}/resend`, { method: "POST" }));
      setNotice({ kind: "success", text: `Made a new link for ${name}. The earlier link no longer works.` });
      await load();
    } catch (err) {
      setNotice({ kind: "error", text: errorMessage(err) });
    }
  }

  async function revokeInvitation(invitationId: string) {
    try {
      await api(`/invitations/${invitationId}/revoke`, { method: "POST" });
      await load();
    } catch (err) {
      setNotice({ kind: "error", text: errorMessage(err) });
    }
  }

  if (!history || !guardians) {
    return notice ? <div className="notice error" role="alert">{notice.text}</div> : <p role="status">Loading pupil…</p>;
  }

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <p className="eyebrow">{history.pupil.admission_number}</p>
          <h1>{history.pupil.name}</h1>
          <p className="lede">
            {history.enrollments.map((e) => `${e.class_group} (${e.year})`).join(" · ") || "Not enrolled"}
            {history.pupil.status !== "active" ? ` · ${history.pupil.status}` : ""}
          </p>
        </div>
      </div>
      {notice && <div className={`notice ${notice.kind}`} role={notice.kind === "error" ? "alert" : "status"}>{notice.text}</div>}

      <section className="stack" aria-labelledby="reports-title">
        <h2 id="reports-title">Reports</h2>
        {history.reports.length === 0 ? (
          <p className="muted">No reports have been approved for this pupil yet.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Term</th>
                  <th scope="col">Class</th>
                  <th scope="col">Version</th>
                  <th scope="col" className="num">Average</th>
                  <th scope="col" className="num">Position</th>
                  <th scope="col">Receipt confirmed</th>
                </tr>
              </thead>
              <tbody>
                {history.reports.map((r) => (
                  <tr key={r.report_id}>
                    <th scope="row">
                      <Link href={`/staff/pupil-reports/${r.report_id}`}>
                        {r.term.name}, {r.term.academic_year}
                      </Link>
                    </th>
                    <td>{r.class_group.name}</td>
                    <td>
                      {r.release.revision} <StatusBadge status={r.release.status} />
                      {r.release.correction_reason && (
                        <span className="small muted" style={{ display: "block" }}>{r.release.correction_reason}</span>
                      )}
                      <span className="small muted" style={{ display: "block" }}>
                        Approved by {r.release.approved_by} {formatDateTime(r.release.approved_at)}
                      </span>
                    </td>
                    <td className="num">{r.summary.average ?? "—"}</td>
                    <td className="num">{r.summary.position ? `${r.summary.position} of ${r.summary.cohort_size}` : "—"}</td>
                    <td>{r.acknowledgments > 0 ? "Yes" : "No"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="panel stack" aria-labelledby="guardians-title">
        <h2 id="guardians-title">Guardians</h2>
        <p className="muted small">
          Guardians see only this pupil’s released reports. Check identity before you invite; each invitation works once and
          expires after 14 days.
        </p>
        {guardians.guardians.length === 0 && <p>No verified guardians. Released reports for this pupil need a printed copy.</p>}
        <ul className="card-list">
          {guardians.guardians.map((g) => (
            <li key={g.link_id} className="card">
              <div className="grow">
                <strong>{g.full_name}</strong>
                <span className="small muted" style={{ display: "block" }}>
                  {g.email} · linked {formatDate(g.verified_at)}
                </span>
              </div>
              <button type="button" className="secondary" onClick={() => revokeLink(g.link_id, g.full_name)}>
                Remove access
              </button>
            </li>
          ))}
          {guardians.pending_invitations.map((i) => (
            <li key={i.id} className="card">
              <div className="grow">
                <strong>{i.full_name}</strong>
                <span className="small muted" style={{ display: "block" }}>
                  {i.email} · invitation pending until {formatDate(i.expires_at)}
                </span>
                <DeliveryStatus delivery={i.delivery} />
              </div>
              <button type="button" className="secondary" onClick={() => resendInvitation(i.id, i.full_name)}>
                Send new link
              </button>
              <button type="button" className="secondary" onClick={() => revokeInvitation(i.id)}>
                Cancel invitation
              </button>
            </li>
          ))}
        </ul>
        {inviteResult && <InviteLink result={inviteResult} />}
        <form className="inline-fields" onSubmit={invite}>
          <div className="field">
            <label htmlFor="g-name">Guardian’s name</label>
            <input id="g-name" name="full_name" required maxLength={200} />
          </div>
          <div className="field">
            <label htmlFor="g-email">Email</label>
            <input id="g-email" name="email" type="email" required maxLength={320} />
          </div>
          <button type="submit">Invite guardian</button>
        </form>
      </section>
    </div>
  );
}
