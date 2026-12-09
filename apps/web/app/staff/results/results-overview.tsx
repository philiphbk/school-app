"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { StatusBadge } from "@/components/status-badge";
import { TermPicker } from "@/components/term-picker";
import { api, errorMessage } from "@/lib/api";
import { formatDateTime, plural } from "@/lib/format";
import type { Release, TermInfo } from "@/lib/types";

type ClassRow = {
  class_group: { id: string; name: string };
  pupil_count: number;
  marksheets: { draft: number; submitted: number; returned: number; approved: number };
  subject_count: number;
  stage: "setup" | "entry" | "review" | "approved" | "published";
  next_action: string;
  blocker_count: number;
  pending_release: Release | null;
  published_release: Release | null;
};
type Overview = { term: TermInfo | null; classes: ClassRow[] };

const STAGE_LABEL: Record<ClassRow["stage"], string> = {
  setup: "Not set up",
  entry: "Marks being entered",
  review: "Ready for review",
  approved: "Approved, not released",
  published: "Released",
};

export function ResultsOverview() {
  const [termId, setTermId] = useState<string | null>(null);
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setError(null);
    api<Overview>(`/results${termId ? `?term_id=${termId}` : ""}`)
      .then(setData)
      .catch((err) => setError(errorMessage(err)));
  }, [termId]);

  const counts = { entry: 0, review: 0, approved: 0, published: 0, setup: 0 };
  for (const c of data?.classes ?? []) counts[c.stage] += 1;

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <h1>Results overview</h1>
          {data?.term && (
            <p className="lede">
              {data.term.label} · {counts.published} released · {counts.approved} awaiting release · {counts.review} ready
              for review · {counts.entry} with teachers
            </p>
          )}
        </div>
        <TermPicker value={termId} onChange={setTermId} />
      </div>
      {error && <div className="notice error" role="alert">{error}</div>}
      {!data && !error && <p role="status">Loading results…</p>}
      {data && !data.term && (
        <div className="notice info">
          No term is set up yet. <Link href="/staff/setup">Set up the term</Link>.
        </div>
      )}
      {data?.term && data.classes.length === 0 && (
        <div className="notice info">
          No classes yet. <Link href="/staff/setup">Add classes in setup</Link>.
        </div>
      )}
      {data?.term && data.classes.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Class</th>
                <th scope="col" className="num">Pupils</th>
                <th scope="col">Subjects submitted</th>
                <th scope="col">Stage</th>
                <th scope="col">Next action</th>
              </tr>
            </thead>
            <tbody>
              {data.classes.map((c) => {
                const done = c.marksheets.submitted + c.marksheets.approved;
                return (
                  <tr key={c.class_group.id}>
                    <th scope="row">
                      <Link href={`/staff/results/${c.class_group.id}?term=${data.term!.id}`}>{c.class_group.name}</Link>
                    </th>
                    <td className="num">{c.pupil_count}</td>
                    <td>
                      {done} of {c.subject_count}
                      {c.marksheets.returned > 0 && (
                        <span className="small muted"> · {plural(c.marksheets.returned, "returned", "returned")}</span>
                      )}
                    </td>
                    <td>
                      <StatusBadge
                        status={c.stage === "published" ? "published" : c.stage === "approved" ? "approved" : c.stage}
                        label={STAGE_LABEL[c.stage]}
                      />
                      {c.published_release && c.stage !== "published" && (
                        <span className="small muted" style={{ display: "block" }}>
                          Version {c.published_release.revision} released {formatDateTime(c.published_release.published_at)}
                        </span>
                      )}
                    </td>
                    <td>
                      {c.next_action}
                      {c.blocker_count > 0 && c.stage === "review" && (
                        <span className="small muted"> · {plural(c.blocker_count, "blocker")}</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
