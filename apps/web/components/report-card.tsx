import type { Report, SubjectLine } from "@/lib/types";
import { formatDate } from "@/lib/format";

// One renderer for every surface: staff preview, approved reports, batch
// print and the guardian view. It only displays the values in the payload;
// all calculation happens in the API before the report is frozen.

type Props = {
  report: Report;
  /** "preview" shows an unmistakable unpublished label. */
  mode: "preview" | "approved" | "published";
  revision?: number;
  issuedAt?: string | null;
};

function scoreCell(line: SubjectLine, key: string): string {
  if (line.status === "absent") return "ABS";
  if (line.status === "exempt") return "EX";
  if (line.status === "missing") return "—";
  return line.components[key] ?? "—";
}

export function ReportCard({ report, mode, revision, issuedAt }: Props) {
  const { summary, policy } = report;
  const contact = [report.school.address, report.school.phone, report.school.email].filter(Boolean).join(" · ");
  const attendance = report.attendance;
  return (
    <article className="report-card" aria-label={`Report for ${report.pupil.name}`}>
      {mode === "preview" && (
        <p className="watermark" role="note">
          Preview · unpublished
        </p>
      )}
      <header className="report-head">
        <div className="report-brand">
          {report.school.has_logo !== false && (
            <img className="report-logo" src="/api/v1/school/logo" alt={`${report.school.name} logo`} width={88} height={88} />
          )}
          <div>
            <p className="report-school">{report.school.name}</p>
            {report.school.tagline && <p className="report-tagline">{report.school.tagline}</p>}
            {contact && <p className="report-contact">{contact}</p>}
            {report.school.motto && <p className="report-contact">Motto: {report.school.motto}</p>}
          </div>
        </div>
        <p className="report-band">
          Terminal report · {report.term.name}, {report.term.academic_year}
        </p>
        <dl className="report-meta">
          <div><dt>Pupil</dt><dd>{report.pupil.name}</dd></div>
          <div><dt>Admission no.</dt><dd>{report.pupil.admission_number}</dd></div>
          <div><dt>Class</dt><dd>{report.class_group.name}</dd></div>
          <div><dt>Pupils in class</dt><dd>{summary.cohort_size}</dd></div>
          {attendance && attendance.days_open > 0 && (
            <div><dt>Attendance</dt><dd>{attendance.days_present} of {attendance.days_open} days</dd></div>
          )}
          {report.term.next_term_begins && (
            <div><dt>Next term begins</dt><dd>{formatDate(report.term.next_term_begins)}</dd></div>
          )}
        </dl>
      </header>

      <table className="report-table">
        <caption className="visually-hidden">Subject results</caption>
        <thead>
          <tr>
            <th scope="col">Subject</th>
            {policy.components.map((c) => (
              <th scope="col" className="num" key={c.key}>
                {c.label}
                <span className="max"> /{c.max}</span>
              </th>
            ))}
            <th scope="col" className="num">Total</th>
            <th scope="col">Grade</th>
            <th scope="col" className="num">Position</th>
            <th scope="col" className="num">Class avg.</th>
            <th scope="col">Remark</th>
          </tr>
        </thead>
        <tbody>
          {report.subjects.map((line) => (
            <tr key={line.subject_id}>
              <th scope="row">{line.subject}</th>
              {policy.components.map((c) => (
                <td className="num" key={c.key}>{scoreCell(line, c.key)}</td>
              ))}
              <td className="num strong">{line.total ?? scoreCell(line, "")}</td>
              <td>{line.grade ?? ""}</td>
              <td className="num">{line.position ?? ""}</td>
              <td className="num">{line.class_average ?? ""}</td>
              <td>{line.remark ?? (line.status === "exempt" ? "Exempt" : line.status === "absent" ? "Absent" : "")}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <dl className="report-summary">
        <div><dt>Total</dt><dd>{summary.total ? `${summary.total} / ${summary.max_total}` : "—"}</dd></div>
        <div><dt>Average</dt><dd>{summary.average ? `${summary.average}%` : "—"}</dd></div>
        <div><dt>Grade</dt><dd>{summary.grade ?? "—"}</dd></div>
        <div><dt>Position</dt><dd>{summary.position ? `${summary.position} of ${summary.cohort_size}` : "—"}</dd></div>
        <div><dt>Class average</dt><dd>{summary.class_average ? `${summary.class_average}%` : "—"}</dd></div>
      </dl>

      {report.cumulative && (
        <section className="report-section">
          <h3>Cumulative results</h3>
          <table className="report-table compact">
            <thead>
              <tr>
                <th scope="col">Subject</th>
                {report.cumulative.term_names.map((t) => (
                  <th scope="col" className="num" key={t}>{t}</th>
                ))}
                <th scope="col" className="num">Average</th>
              </tr>
            </thead>
            <tbody>
              {report.cumulative.subjects.map((s) => (
                <tr key={s.subject_id}>
                  <th scope="row">{s.subject}</th>
                  {s.terms.map((v, i) => (
                    <td className="num" key={i}>{v ?? "—"}</td>
                  ))}
                  <td className="num strong">{s.average ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {report.cumulative.overall && (
            <p>
              Cumulative average {report.cumulative.overall.average}, grade {report.cumulative.overall.grade}.
            </p>
          )}
        </section>
      )}

      <section className="report-section comments">
        <div>
          <h3>Class teacher’s comment</h3>
          <p>{report.comments.class_teacher || "—"}</p>
        </div>
        <div>
          <h3>Head teacher’s comment</h3>
          <p>{report.comments.head || "—"}</p>
        </div>
      </section>

      <footer className="report-foot">
        <p className="grade-key">
          Grades:{" "}
          {[...policy.bands]
            .sort((a, b) => b.min - a.min)
            .map((b) => `${b.grade} ${b.min}+ ${b.remark}`)
            .join(" · ")}
          . ABS absent, EX exempt.
        </p>
        <p className="report-version">
          {mode === "preview"
            ? "Unpublished preview from saved marks. Values can still change."
            : `Report version ${revision ?? 1}${issuedAt ? ` · issued ${formatDate(issuedAt)}` : " · approved, awaiting release"}`}
          {" · "}grading policy v{policy.version} · template {report.template_version}
        </p>
      </footer>
    </article>
  );
}
