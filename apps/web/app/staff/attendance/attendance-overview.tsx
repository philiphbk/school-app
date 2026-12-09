"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { TermPicker } from "@/components/term-picker";
import { api, errorMessage } from "@/lib/api";
import { formatDate, plural } from "@/lib/format";
import type { TermInfo } from "@/lib/types";

type Overview = {
  term: TermInfo;
  today: string;
  classes: {
    id: string;
    name: string;
    pupil_count: number;
    registers_taken: number;
    last_taken: string | null;
    taken_today: boolean;
    can_take: boolean;
  }[];
};

export function AttendanceOverview() {
  const [termId, setTermId] = useState<string | null>(null);
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!termId) return;
    setData(null);
    api<Overview>(`/attendance?term_id=${termId}`)
      .then(setData)
      .catch((err) => setError(errorMessage(err)));
  }, [termId]);

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <h1>Attendance</h1>
          <p className="lede">Take each class’s register once a day. Totals appear on the term’s report cards.</p>
        </div>
        <TermPicker value={termId} onChange={setTermId} />
      </div>
      {error && <div className="notice error" role="alert">{error}</div>}
      {!data && !error && <p role="status">Loading…</p>}
      {data && data.classes.length === 0 && (
        <p className="notice info">
          You aren’t the class teacher of any class this term. Ask your school administrator to check your assignment.
        </p>
      )}
      {data && data.classes.length > 0 && (
        <ul className="card-list">
          {data.classes.map((c) => (
            <li key={c.id} className="card">
              <div className="grow">
                <Link href={`/staff/attendance/${c.id}?term=${data.term.id}`}>
                  <strong>{c.name}</strong>
                </Link>
                <span className="small muted" style={{ display: "block" }}>
                  {plural(c.pupil_count, "pupil")} · {plural(c.registers_taken, "register")} this term
                  {c.last_taken ? ` · last ${formatDate(c.last_taken)}` : ""}
                </span>
              </div>
              {data.term.is_current &&
                (c.taken_today ? (
                  <span className="badge">Today’s register taken</span>
                ) : c.can_take ? (
                  <Link className="button" href={`/staff/attendance/${c.id}?term=${data.term.id}&day=${data.today}`}>
                    Take today’s register
                  </Link>
                ) : (
                  <span className="small muted">Not taken today</span>
                ))}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
