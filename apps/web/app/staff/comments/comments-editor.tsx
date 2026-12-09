"use client";

import { useEffect, useState } from "react";

import { api, errorMessage } from "@/lib/api";
import { formatTime } from "@/lib/format";
import type { PupilSummary } from "@/lib/types";

type Row = { pupil: PupilSummary; class_teacher_comment: string | null; head_comment: string | null };
type Data = { can_edit_class_teacher: boolean; can_edit_head: boolean; rows: Row[] };

export function CommentsEditor({ termId, classId }: { termId: string; classId: string }) {
  const [data, setData] = useState<Data | null>(null);
  const [values, setValues] = useState<Record<string, { t: string; h: string }>>({});
  const [status, setStatus] = useState<{ kind: "saved" | "error" | "saving" | "unsaved"; text: string } | null>(null);

  useEffect(() => {
    api<Data>(`/comments?term_id=${termId}&class_group_id=${classId}`)
      .then((d) => {
        setData(d);
        setValues(
          Object.fromEntries(d.rows.map((r) => [r.pupil.id, { t: r.class_teacher_comment ?? "", h: r.head_comment ?? "" }])),
        );
      })
      .catch((err) => setStatus({ kind: "error", text: errorMessage(err) }));
  }, [termId, classId]);

  async function save() {
    if (!data) return;
    setStatus({ kind: "saving", text: "Saving…" });
    try {
      await api("/comments", {
        method: "PUT",
        body: {
          term_id: termId,
          class_group_id: classId,
          rows: data.rows.map((r) => ({
            pupil_id: r.pupil.id,
            ...(data.can_edit_class_teacher ? { class_teacher_comment: values[r.pupil.id]?.t ?? "" } : {}),
            ...(data.can_edit_head ? { head_comment: values[r.pupil.id]?.h ?? "" } : {}),
          })),
        },
      });
      setStatus({ kind: "saved", text: `Comments saved at ${formatTime(new Date())}.` });
    } catch (err) {
      setStatus({ kind: "error", text: errorMessage(err) });
    }
  }

  if (!data) {
    return status?.kind === "error" ? <div className="notice error" role="alert">{status.text}</div> : <p role="status">Loading comments…</p>;
  }

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <h1>Report comments</h1>
          <p className="lede">Comments appear on each pupil’s report when it’s approved. Up to 600 characters.</p>
        </div>
      </div>
      <div className="sheet-bar">
        <div className="row">
          <p className={`save-state ${status?.kind ?? ""}`} role="status" aria-live="polite">{status?.text ?? ""}</p>
          <button type="button" onClick={save} disabled={status?.kind === "saving"}>Save comments</button>
        </div>
      </div>
      <ul className="card-list">
        {data.rows.map((r) => (
          <li key={r.pupil.id} className="panel panel-tight stack">
            <h2 style={{ fontSize: "1rem" }}>
              {r.pupil.name} <span className="muted small">{r.pupil.admission_number}</span>
            </h2>
            <div className="grid-2">
              <div className="field">
                <label htmlFor={`t-${r.pupil.id}`}>Class teacher’s comment</label>
                <textarea
                  id={`t-${r.pupil.id}`}
                  maxLength={600}
                  readOnly={!data.can_edit_class_teacher}
                  value={values[r.pupil.id]?.t ?? ""}
                  onChange={(e) => {
                    setValues((v) => ({ ...v, [r.pupil.id]: { ...v[r.pupil.id], t: e.target.value } }));
                    setStatus({ kind: "unsaved", text: "Unsaved changes." });
                  }}
                />
              </div>
              <div className="field">
                <label htmlFor={`h-${r.pupil.id}`}>Head teacher’s comment</label>
                <textarea
                  id={`h-${r.pupil.id}`}
                  maxLength={600}
                  readOnly={!data.can_edit_head}
                  value={values[r.pupil.id]?.h ?? ""}
                  onChange={(e) => {
                    setValues((v) => ({ ...v, [r.pupil.id]: { ...v[r.pupil.id], h: e.target.value } }));
                    setStatus({ kind: "unsaved", text: "Unsaved changes." });
                  }}
                />
              </div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
