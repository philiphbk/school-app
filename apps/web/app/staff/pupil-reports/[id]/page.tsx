import type { Metadata } from "next";

import { PdfLink } from "@/components/pdf-link";
import { PrintButton } from "@/components/print-button";
import { ReportCard } from "@/components/report-card";
import { serverApi } from "@/lib/server-api";
import { STATUS_LABEL } from "@/lib/format";
import type { Release, Report } from "@/lib/types";

export const metadata: Metadata = { title: "Report" };

export default async function PupilReportPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const { data } = await serverApi<{ report: Report; release: Release }>(`/pupil-reports/${encodeURIComponent(id)}`);
  if (!data) return <div className="notice error" role="alert">This report isn’t available.</div>;
  return (
    <div className="stack-lg">
      <div className="page-head no-print">
        <div>
          <h1>{data.report.pupil.name}</h1>
          <p className="lede">
            Version {data.release.revision} · {STATUS_LABEL[data.release.status]}
            {data.release.correction_reason ? ` · correction: ${data.release.correction_reason}` : ""}
          </p>
        </div>
        <div className="row">
          <PdfLink href={`/api/v1/pupil-reports/${id}/pdf`} />
          <PrintButton label="Print" />
        </div>
      </div>
      <ReportCard
        report={data.report}
        mode={data.release.status === "approved" ? "approved" : "published"}
        revision={data.release.revision}
        issuedAt={data.release.published_at}
      />
    </div>
  );
}
