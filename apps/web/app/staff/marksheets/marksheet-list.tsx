"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { StatusBadge } from "@/components/status-badge";
import { TermPicker } from "@/components/term-picker";
import { api, errorMessage } from "@/lib/api";
import { formatDateTime, plural } from "@/lib/format";
import type { MarksheetSummary, TermInfo } from "@/lib/types";

type ListResponse = { term: TermInfo | null; marksheets: MarksheetSummary[] };

export function MarksheetList() {
  const [termId, setTermId] = useState<string | null>(null);
  const [data, setData] = useState<ListResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setError(null);
    api<ListResponse>(`/marksheets${termId ? `?term_id=${termId}` : ""}`)
      .then(setData)
      .catch((err) => setError(errorMessage(err)));
  }, [termId]);

  const sheets = data?.marksheets ?? [];
  const returned = sheets.filter((s) => s.status === "returned");
  const byClass = new Map<string, MarksheetSummary[]>();
  for (const sheet of sheets) {
    const list = byClass.get(sheet.class_group.name) ?? [];
    list.push(sheet);
    byClass.set(sheet.class_group.name, list);
  }

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <h1>My marksheets</h1>
          {data?.term && (
            <p className="lede">
              {data.term.label} · {sheets.filter((s) => s.status === "submitted" || s.status === "approved").length} of{" "}
              {plural(sheets.length, "subject")} submitted
            </p>
          )}
        </div>
        <TermPicker value={termId} onChange={setTermId} />
      </div>

      {error && <div className="notice error" role="alert">{error}</div>}
      {!data && !error && <p role="status">Loading your marksheets…</p>}

      {data && !data.term && (
        <div className="notice info">No term has been set up yet. Ask your school administrator.</div>
      )}
      {data?.term && sheets.length === 0 && (
        <div className="notice info">
          You haven’t been assigned a class for this term. Ask your school administrator to check your assignment.
        </div>
      )}

      {returned.length > 0 && (
        <div className="notice warning" role="status">
          <strong>Changes requested on {plural(returned.length, "marksheet")}</strong>
          {returned.map((s) => (
            <span key={s.id} style={{ display: "block" }}>
              <Link href={`/staff/marksheets/${s.id}`}>{s.class_group.name} · {s.subject.name}</Link>: {s.return_reason}
            </span>
          ))}
        </div>
      )}

      {[...byClass.entries()].map(([className, list]) => (
        <section key={className} className="stack" aria-labelledby={`class-${list[0].class_group.id}`}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <h2 id={`class-${list[0].class_group.id}`}>{className}</h2>
            <Link
              className="button secondary"
              href={`/staff/comments?term=${list[0].term.id}&class=${list[0].class_group.id}`}
            >
              Report comments
            </Link>
          </div>
          <ul className="card-list">
            {list.map((sheet) => {
              const pct = sheet.progress.pupils ? (sheet.progress.completed / sheet.progress.pupils) * 100 : 0;
              return (
                <li key={sheet.id} className="card">
                  <div className="grow">
                    <h3>
                      <Link href={`/staff/marksheets/${sheet.id}`}>{sheet.subject.name}</Link>
                    </h3>
                    <p className="small muted">
                      {sheet.progress.completed} of {plural(sheet.progress.pupils, "pupil")} entered
                      {sheet.updated_at ? ` · last saved ${formatDateTime(sheet.updated_at)}` : ""}
                    </p>
                  </div>
                  <div className="meter" role="img" aria-label={`${Math.round(pct)}% entered`}>
                    <span style={{ width: `${pct}%` }} />
                  </div>
                  <StatusBadge status={sheet.status} />
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}
