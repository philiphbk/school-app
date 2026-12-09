import type { Metadata } from "next";
import Link from "next/link";

import { PdfLink } from "@/components/pdf-link";
import { PrintButton } from "@/components/print-button";
import { ReportCard } from "@/components/report-card";
import { serverApi } from "@/lib/server-api";
import { STATUS_LABEL, plural } from "@/lib/format";
import type { Release, Report } from "@/lib/types";

export const metadata: Metadata = { title: "Approved reports" };

export default async function ReleasePrintPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const { data } = await serverApi<{ release: Release; reports: { id: string; report: Report }[] }>(
    `/releases/${encodeURIComponent(id)}/reports`,
  );
  if (!data) return <div className="notice error" role="alert">These reports aren’t available.</div>;
  const first = data.reports[0]?.report;
  const { release } = data;
  return (
    <div className="stack-lg">
      <div className="page-head no-print">
        <div>
          {first && (
            <p className="eyebrow">
              <Link href={`/staff/results/${first.class_group.id}?term=${first.term.id}`}>{first.class_group.name}</Link> ·{" "}
              {first.term.name}, {first.term.academic_year}
            </p>
          )}
          <h1>Version {release.revision} · {plural(data.reports.length, "report")}</h1>
          <p className="lede">
            {STATUS_LABEL[release.status]}. Each report starts on a new A4 page. The PDF holds every report in this
            version, one page per pupil.
          </p>
        </div>
        <div className="row">
          <PdfLink href={`/api/v1/releases/${id}/pdf`} label="Download all as PDF" />
          <PrintButton label="Print" />
        </div>
      </div>
      <div className="report-batch">
        {data.reports.map((r) => (
          <ReportCard
            key={r.id}
            report={r.report}
            mode={release.status === "approved" ? "approved" : "published"}
            revision={release.revision}
            issuedAt={release.published_at}
          />
        ))}
      </div>
    </div>
  );
}
