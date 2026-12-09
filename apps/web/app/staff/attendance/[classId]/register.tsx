"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { api, ApiError, errorMessage } from "@/lib/api";
import { downloadCsv, formatDate, formatDateTime, plural } from "@/lib/format";
import type { PupilSummary, TermInfo } from "@/lib/types";
import { useMe } from "@/lib/use-me";

type Status = "present" | "late" | "absent" | "excused";
const STATUSES: { value: Status; label: string }[] = [
  { value: "present", label: "Present" },
  { value: "late", label: "Late" },
  { value: "absent", label: "Absent" },
  { value: "excused", label: "Excused" },
];

type RegisterData = {
  term: TermInfo;
  class_group: { id: string; name: string };
  day: string;
  taken: { by: string; at: string } | null;
  can_edit: boolean;
  pupils: (PupilSummary & { mark: Status | null })[];
};

type Summary = {
  term: TermInfo;
  class_group: { id: string; name: string };
  registers: string[];
  pupils: (PupilSummary & {
    days_open: number;
    days_present: number;
    days_absent: number;
    late: number;
    excused: number;
    percent: number | null;
  })[];
};

function localToday(): string {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
}

export function Register({ classId, termId, initialDay }: { classId: string; termId: string | null; initialDay: string | null }) {
  const { has } = useMe();
  const [day, setDay] = useState(initialDay ?? localToday());
  const [data, setData] = useState<RegisterData | null>(null);
  const [marks, setMarks] = useState<Record<string, Status | null>>({});
  const [summary, setSummary] = useState<Summary | null>(null);
  const [message, setMessage] = useState<{ kind: "success" | "error" | "warning"; text: string } | null>(null);
  const [missing, setMissing] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const termQuery = termId ? `?term_id=${termId}` : "";

  const loadSummary = useCallback(async () => {
    setSummary(await api<Summary>(`/attendance/${classId}/summary${termQuery}`));
  }, [classId, termQuery]);

  useEffect(() => {
    setData(null);
    setMissing(new Set());
    api<RegisterData>(`/attendance/${classId}/registers/${day}${termQuery}`)
      .then((r) => {
        setData(r);
        setMarks(Object.fromEntries(r.pupils.map((p) => [p.id, p.mark])));
      })
      .catch((err) => setMessage({ kind: "error", text: errorMessage(err) }));
  }, [classId, day, termQuery]);

  useEffect(() => {
    loadSummary().catch(() => setSummary(null));
  }, [loadSummary]);

  const counts = useMemo(() => {
    const c: Record<Status, number> = { present: 0, late: 0, absent: 0, excused: 0 };
    for (const v of Object.values(marks)) if (v) c[v] += 1;
    return c;
  }, [marks]);
  const unmarked = data ? data.pupils.filter((p) => !marks[p.id]).length : 0;
  const changed = data ? data.pupils.some((p) => marks[p.id] !== p.mark) : false;
  const weekend = [0, 6].includes(new Date(`${day}T12:00:00`).getDay());

  async function save() {
    if (!data) return;
    const empty = data.pupils.filter((p) => !marks[p.id]).map((p) => p.id);
    if (empty.length) {
      setMissing(new Set(empty));
      setMessage({ kind: "error", text: `Mark ${plural(empty.length, "pupil")} before saving.` });
      document.getElementById(`att-${empty[0]}`)?.focus();
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      const result = await api<{ corrected: boolean }>(`/attendance/${classId}/registers/${day}`, {
        method: "PUT",
        body: { term_id: data.term.id, marks: data.pupils.map((p) => ({ pupil_id: p.id, status: marks[p.id] })) },
      });
      const refreshed = await api<RegisterData>(`/attendance/${classId}/registers/${day}${termQuery}`);
      setData(refreshed);
      await loadSummary();
      setMessage({
        kind: "success",
        text: `${result.corrected ? "Register corrected" : "Register saved"} for ${formatDate(day)}: ${counts.present + counts.late} present, ${counts.absent + counts.excused} absent.`,
      });
    } catch (err) {
      setMessage({ kind: "error", text: err instanceof ApiError && err.offline ? "Not saved: no connection. Keep this page open and try again." : errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  async function removeRegister() {
    if (!data || !window.confirm(`Delete the ${data.class_group.name} register for ${formatDate(day)}?`)) return;
    try {
      await api(`/attendance/${classId}/registers/${day}`, { method: "DELETE" });
      setData({ ...data, taken: null, pupils: data.pupils.map((p) => ({ ...p, mark: null })) });
      setMarks({});
      await loadSummary();
      setMessage({ kind: "success", text: "Register deleted." });
    } catch (err) {
      setMessage({ kind: "error", text: errorMessage(err) });
    }
  }

  function exportCsv() {
    if (!summary) return;
    downloadCsv(`${summary.class_group.name} attendance ${summary.term.label}.csv`, [
      ["admission_number", "name", "days_open", "days_present", "late", "days_absent", "excused", "percent_present"],
      ...summary.pupils.map((p) => [p.admission_number, p.name, p.days_open, p.days_present, p.late, p.days_absent, p.excused, p.percent]),
    ]);
  }

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <p className="eyebrow">
            <Link href="/staff/attendance">Attendance</Link>
            {data ? ` · ${data.term.label}` : ""}
          </p>
          <h1>{data ? `${data.class_group.name} register` : "Class register"}</h1>
          {data && (
            <p className="lede">
              {data.taken
                ? `Taken by ${data.taken.by}, ${formatDateTime(data.taken.at)}.`
                : "Not taken yet for this day."}
            </p>
          )}
        </div>
        <div className="field" style={{ minWidth: "12rem" }}>
          <label htmlFor="att-day">Day</label>
          <input
            id="att-day"
            type="date"
            value={day}
            max={localToday()}
            min={data?.term.starts_on ?? undefined}
            onChange={(e) => e.target.value && setDay(e.target.value)}
          />
        </div>
      </div>

      {message && (
        <div className={`notice ${message.kind}`} role={message.kind === "error" ? "alert" : "status"}>
          {message.text}
        </div>
      )}
      {weekend && data?.can_edit && !data.taken && (
        <div className="notice warning" role="status">{formatDate(day)} is a weekend. Only take a register if school was open.</div>
      )}
      {!data && <p role="status">Loading register…</p>}

      {data && (
        <section className="panel stack" aria-labelledby="register-title">
          <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
            <h2 id="register-title">{formatDate(day)}</h2>
            <p className="small muted" role="status" aria-live="polite">
              Present {counts.present} · Late {counts.late} · Absent {counts.absent} · Excused {counts.excused}
              {unmarked ? ` · ${unmarked} not marked` : ""}
            </p>
          </div>
          {data.can_edit && (
            <div className="row">
              <button
                type="button"
                className="secondary"
                onClick={() =>
                  setMarks((prev) => Object.fromEntries(data.pupils.map((p) => [p.id, prev[p.id] ?? "present"])))
                }
              >
                Mark everyone else present
              </button>
            </div>
          )}
          <ul className="register-list">
            {data.pupils.map((p) => (
              <li key={p.id} className={missing.has(p.id) && !marks[p.id] ? "register-row missing" : "register-row"}>
                <div className="grow">
                  <strong>{p.name}</strong>
                  <span className="small muted" style={{ display: "block" }}>{p.admission_number}</span>
                </div>
                <fieldset className="att-options" id={`att-${p.id}`} tabIndex={-1} disabled={!data.can_edit}>
                  <legend className="visually-hidden">Attendance for {p.name}</legend>
                  {STATUSES.map((s) => (
                    <label key={s.value} className={`att-option ${s.value}`}>
                      <input
                        type="radio"
                        name={`att-${p.id}`}
                        value={s.value}
                        checked={marks[p.id] === s.value}
                        onChange={() => setMarks((prev) => ({ ...prev, [p.id]: s.value }))}
                      />
                      <span>{s.label}</span>
                    </label>
                  ))}
                </fieldset>
              </li>
            ))}
          </ul>
          {data.can_edit && (
            <div className="row">
              <button type="button" onClick={save} disabled={busy || (!changed && !!data.taken)}>
                {busy ? "Saving…" : data.taken ? "Save corrections" : "Save register"}
              </button>
              {data.taken && has("admin", "coordinator") && (
                <button type="button" className="link" onClick={removeRegister}>Delete this register</button>
              )}
            </div>
          )}
        </section>
      )}

      {summary && (
        <section className="panel stack" aria-labelledby="summary-title">
          <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
            <h2 id="summary-title">Term so far · {plural(summary.registers.length, "school day")}</h2>
            <button type="button" className="secondary" onClick={exportCsv} disabled={summary.pupils.length === 0}>
              Download CSV
            </button>
          </div>
          {summary.registers.length === 0 ? (
            <p className="muted">No registers taken this term yet.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Pupil</th>
                    <th scope="col" className="num">Present</th>
                    <th scope="col" className="num">Late</th>
                    <th scope="col" className="num">Absent</th>
                    <th scope="col" className="num">Excused</th>
                    <th scope="col" className="num">Attendance</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.pupils.map((p) => (
                    <tr key={p.id}>
                      <th scope="row">{p.name}</th>
                      <td className="num">{p.days_present} of {p.days_open}</td>
                      <td className="num">{p.late}</td>
                      <td className="num">{p.days_absent - p.excused}</td>
                      <td className="num">{p.excused}</td>
                      <td className="num">{p.percent === null ? "—" : `${p.percent}%`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
