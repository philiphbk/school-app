import type { Metadata } from "next";
import Link from "next/link";

import { PrintButton } from "@/components/print-button";
import { ReportCard } from "@/components/report-card";
import { serverApi } from "@/lib/server-api";
import type { Report } from "@/lib/types";

export const metadata: Metadata = { title: "Report preview" };

export default async function ReportPreviewPage({
  params,
  searchParams,
}: {
  params: Promise<{ pupilId: string }>;
  searchParams: Promise<{ term?: string }>;
}) {
  const { pupilId } = await params;
  const { term } = await searchParams;
  const { status, data } = await serverApi<{ report: Report }>(
    `/reports/preview?term_id=${encodeURIComponent(term ?? "")}&pupil_id=${encodeURIComponent(pupilId)}`,
  );
  if (!data) {
    return (
      <div className="notice error" role="alert">
        {status === 403 ? "You don't have access to this pupil's report." : "This report preview isn't available."}
      </div>
    );
  }
  return (
    <div className="stack-lg">
      <div className="page-head no-print">
        <div>
          <p className="eyebrow">
            <Link href={`/staff/results/${data.report.class_group.id}?term=${data.report.term.id}`}>
              {data.report.class_group.name}
            </Link>
          </p>
          <h1>Report preview</h1>
          <p className="lede">Calculated from the marks saved now. It isn’t an approved report.</p>
        </div>
        <PrintButton label="Print preview" />
      </div>
      <ReportCard report={data.report} mode="preview" />
    </div>
  );
}
