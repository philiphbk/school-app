import type { Metadata } from "next";
import Link from "next/link";

import { PdfLink } from "@/components/pdf-link";
import { PrintButton } from "@/components/print-button";
import { ReportCard } from "@/components/report-card";
import { serverApi } from "@/lib/server-api";
import { formatDate } from "@/lib/format";
import type { Report } from "@/lib/types";

import { Acknowledge } from "./acknowledge";

export const metadata: Metadata = { title: "Report" };

type ReportView = {
  report_id: string;
  report: Report;
  release: { revision: number; published_at: string; is_correction: boolean };
  acknowledged_at: string | null;
};
type Children = {
  school: string;
  children: {
    pupil: { id: string; name: string; first_name: string };
    latest: { term_id: string } | null;
    terms: { term_id: string; term: string }[];
    current_term: { id: string; name: string } | null;
    current_term_released: boolean;
  }[];
};

export default async function GuardianReportPage({ params }: { params: Promise<{ id: string; termId: string }> }) {
  const { id, termId } = await params;
  const [view, family] = await Promise.all([
    serverApi<ReportView>(`/family/children/${encodeURIComponent(id)}/reports/${encodeURIComponent(termId)}`),
    serverApi<Children>("/family/children"),
  ]);
  const child = family.data?.children.find((c) => c.pupil.id === id);
  const siblings = family.data?.children.filter((c) => c.pupil.id !== id && c.latest) ?? [];

  if (!view.data || !child) {
    return (
      <div className="stack">
        <h1>Report not available</h1>
        <div className="notice info">
          The school hasn’t released this report, or it isn’t linked to your account. <Link href="/family?all=1">Back to my children</Link>
        </div>
      </div>
    );
  }
  const { report, release } = view.data;

  return (
    <div className="stack-lg">
      <div className="page-head no-print">
        <div>
          <p className="eyebrow">
            <Link href="/family?all=1">My children</Link>
          </p>
          <h1>{child.pupil.name}</h1>
          <p className="lede">
            {report.term.name}, {report.term.academic_year} · released {formatDate(release.published_at)}
          </p>
        </div>
        <div className="row no-print">
          <PdfLink href={`/api/v1/family/children/${id}/reports/${termId}/pdf`} />
          <PrintButton label="Print" />
        </div>
      </div>

      <div className="row no-print">
        {child.terms.length > 1 && (
          <nav aria-label="Other terms" className="row">
            <span className="muted small">Terms:</span>
            {child.terms.map((t) =>
              t.term_id === termId ? (
                <strong key={t.term_id} aria-current="page" className="small">{t.term}</strong>
              ) : (
                <Link key={t.term_id} className="small" href={`/family/children/${id}/reports/${t.term_id}`}>{t.term}</Link>
              ),
            )}
          </nav>
        )}
        {siblings.length > 0 && (
          <nav aria-label="Other children" className="row">
            <span className="muted small">Other children:</span>
            {siblings.map((s) => (
              <Link key={s.pupil.id} className="small" href={`/family/children/${s.pupil.id}/reports/${s.latest!.term_id}`}>
                {s.pupil.first_name}
              </Link>
            ))}
          </nav>
        )}
      </div>

      {child.current_term && !child.current_term_released && child.current_term.id !== termId && (
        <div className="notice info no-print">The school hasn’t released this term’s report yet. This is the latest released report.</div>
      )}
      {release.is_correction && (
        <div className="notice info no-print">The school corrected this report after it was first released. This is the current version.</div>
      )}

      <ReportCard report={report} mode="published" revision={release.revision} issuedAt={release.published_at} />

      <div className="no-print">
        <Acknowledge reportId={view.data.report_id} acknowledgedAt={view.data.acknowledged_at} />
      </div>
      <p className="muted small no-print">
        Questions about this report? Contact the school office. Confirming receipt tells the school you’ve seen it; it
        doesn’t mean you agree with the marks.
      </p>
    </div>
  );
}
