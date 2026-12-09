"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { StatusBadge } from "@/components/status-badge";
import { api, ApiError, errorMessage } from "@/lib/api";
import { clearDraft, readDraft, writeDraft } from "@/lib/draft-store";
import { downloadCsv, formatDateTime, formatTime, plural } from "@/lib/format";
import { componentError, type Entry, entryError, liveTotal, sameEntry } from "@/lib/scores";
import type { MarksheetDetail, PupilSummary } from "@/lib/types";

type SaveState =
  | { kind: "idle" }
  | { kind: "unsaved" }
  | { kind: "saving" }
  | { kind: "saved"; at: string }
  | { kind: "error"; message: string }
  | { kind: "offline"; retryAt: number | null };

// Waits before retrying a save that failed for lack of a connection.
const RETRY_DELAYS_MS = [5_000, 15_000, 30_000, 60_000];

type ImportRow = {
  line: number;
  admission_number: string;
  name: string | null;
  status: string | null;
  components: Record<string, string>;
  error: string | null;
};
type ImportPreview = { rows: ImportRow[]; summary: { total: number; valid: number; rejected: number } };

function toEntry(row: MarksheetDetail["rows"][number]): Entry {
  return { status: row.status ?? "", components: { ...row.components } };
}

export function MarksheetEditor({ id, userId }: { id: string; userId: string }) {
  const [sheet, setSheet] = useState<MarksheetDetail | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [baseline, setBaseline] = useState<Record<string, Entry>>({});
  const [entries, setEntries] = useState<Record<string, Entry>>({});
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const [changedByOthers, setChangedByOthers] = useState<Set<string>>(new Set());
  const [conflict, setConflict] = useState(false);
  const [save, setSave] = useState<SaveState>({ kind: "idle" });
  const [banner, setBanner] = useState<{ kind: "success" | "error" | "warning"; text: string } | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [preview, setPreview] = useState<(ImportPreview & { csv: string; fileName: string }) | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const tableRef = useRef<HTMLTableElement>(null);
  const [online, setOnline] = useState(true);
  // True once any saved draft has been put back; until then nothing is written.
  const [restoredDraft, setRestoredDraft] = useState(false);
  const [restored, setRestored] = useState<{ count: number; at: string; stale: boolean } | null>(null);
  const retryAttempt = useRef(0);
  const retryTimer = useRef<number | null>(null);
  const saveRef = useRef<() => Promise<number | null>>(async () => null);

  const load = useCallback(async () => {
    const data = await api<MarksheetDetail>(`/marksheets/${id}`);
    setSheet(data);
    const fresh = Object.fromEntries(data.rows.map((r) => [r.pupil.id, toEntry(r)]));
    setBaseline(fresh);
    return { data, fresh };
  }, [id]);

  useEffect(() => {
    load()
      .then(({ fresh, data }) => {
        const draft = readDraft(userId, id);
        setRestoredDraft(true);
        if (!draft) {
          setEntries(fresh);
          return;
        }
        if (!data.can_edit) {
          clearDraft(userId, id);
          setEntries(fresh);
          setBanner({
            kind: "warning",
            text: "Unsaved changes from this device were set aside because the marksheet can no longer be edited here.",
          });
          return;
        }
        // Put back edits the server never received.
        const merged = { ...fresh };
        const differing = new Set<string>();
        let count = 0;
        for (const [pid, entry] of Object.entries(draft.rows)) {
          if (!fresh[pid]) continue; // pupil no longer on this marksheet
          if (sameEntry(entry, fresh[pid])) continue; // already saved
          merged[pid] = entry;
          count += 1;
          if (draft.version !== data.version) differing.add(pid);
        }
        setEntries(merged);
        if (count) {
          setSave({ kind: "unsaved" });
          setRestored({ count, at: draft.updatedAt, stale: draft.version !== data.version });
          setChangedByOthers(differing);
        } else {
          clearDraft(userId, id);
        }
      })
      .catch((err) => setLoadError(errorMessage(err)));
  }, [load, userId, id]);

  useEffect(() => {
    setOnline(navigator.onLine);
    const up = () => {
      setOnline(true);
      // Try at once when the connection comes back.
      if (retryTimer.current) window.clearTimeout(retryTimer.current);
      retryTimer.current = null;
      retryAttempt.current = 0;
      void saveRef.current();
    };
    const down = () => setOnline(false);
    window.addEventListener("online", up);
    window.addEventListener("offline", down);
    return () => {
      window.removeEventListener("online", up);
      window.removeEventListener("offline", down);
      if (retryTimer.current) window.clearTimeout(retryTimer.current);
    };
  }, []);

  const dirtyIds = useMemo(
    () => Object.keys(entries).filter((pid) => baseline[pid] && !sameEntry(entries[pid], baseline[pid])),
    [entries, baseline],
  );
  const dirty = dirtyIds.length > 0;

  // Keep unsaved edits on this device until the server confirms them.
  useEffect(() => {
    if (!sheet || !sheet.can_edit || !restoredDraft) return;
    const handle = window.setTimeout(() => {
      writeDraft(userId, id, sheet.version, Object.fromEntries(dirtyIds.map((pid) => [pid, entries[pid]])));
    }, 250);
    return () => window.clearTimeout(handle);
  }, [dirtyIds, entries, sheet, userId, id, restoredDraft]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  if (loadError) {
    return (
      <div className="stack">
        <h1>Marksheet</h1>
        <div className="notice error" role="alert">
          {loadError} <button className="link" onClick={() => window.location.reload()}>Try again</button>
        </div>
      </div>
    );
  }
  if (!sheet) return <p role="status">Loading marksheet…</p>;

  const policy = sheet.policy;
  const editable = sheet.can_edit;
  const pupils = sheet.rows.map((r) => r.pupil);
  const completed = pupils.filter((p) => (entries[p.id]?.status ?? "") !== "").length;

  function update(pupilId: string, change: (entry: Entry) => Entry) {
    setEntries((prev) => ({ ...prev, [pupilId]: change(prev[pupilId] ?? { status: "", components: {} }) }));
    setServerErrors((prev) => {
      if (!prev[pupilId]) return prev;
      const next = { ...prev };
      delete next[pupilId];
      return next;
    });
    setSave({ kind: "unsaved" });
  }

  function setComponent(pupilId: string, key: string, value: string) {
    update(pupilId, (entry) => {
      const components = { ...entry.components, [key]: value };
      const anyValue = Object.values(components).some((v) => v.trim() !== "");
      const status = entry.status === "absent" || entry.status === "exempt" ? entry.status : anyValue ? "entered" : "";
      return { status, components };
    });
  }

  function setStatus(pupilId: string, status: Entry["status"]) {
    update(pupilId, (entry) => ({ status, components: status === "entered" ? entry.components : {} }));
  }

  function errorFor(pupilId: string): string | null {
    if (serverErrors[pupilId]) return serverErrors[pupilId];
    const entry = entries[pupilId];
    if (!entry || !touched[pupilId]) return null;
    return entryError(policy, entry);
  }

  function focusFirstInvalid(ids: string[]) {
    const first = ids[0];
    if (!first) return;
    const input = tableRef.current?.querySelector<HTMLElement>(`[data-pupil="${first}"]`);
    input?.focus();
  }

  async function saveDraft(): Promise<number | null> {
    if (!sheet) return null;
    const invalid = dirtyIds.filter((pid) => entryError(policy, entries[pid]));
    if (invalid.length) {
      setTouched((prev) => ({ ...prev, ...Object.fromEntries(invalid.map((pid) => [pid, true])) }));
      setSave({ kind: "error", message: `Correct ${plural(invalid.length, "row")} before saving.` });
      focusFirstInvalid(invalid);
      return null;
    }
    if (!dirty) return sheet.version;
    if (retryTimer.current) window.clearTimeout(retryTimer.current);
    retryTimer.current = null;
    setSave({ kind: "saving" });
    try {
      const result = await api<{ version: number; changed: number; saved_at: string }>(`/marksheets/${id}/scores`, {
        method: "PUT",
        body: {
          version: sheet.version,
          rows: dirtyIds.map((pid) => ({
            pupil_id: pid,
            status: entries[pid].status || null,
            components: entries[pid].status === "entered" ? entries[pid].components : {},
          })),
        },
      });
      setBaseline((prev) => ({ ...prev, ...Object.fromEntries(dirtyIds.map((pid) => [pid, entries[pid]])) }));
      setSheet({ ...sheet, version: result.version, updated_at: result.saved_at });
      setSave({ kind: "saved", at: result.saved_at });
      setChangedByOthers(new Set());
      setConflict(false);
      setRestored(null);
      retryAttempt.current = 0;
      clearDraft(userId, id);
      return result.version;
    } catch (err) {
      if (err instanceof ApiError && err.offline) {
        // Keep everything on screen and on this device; retry by itself.
        const delay = RETRY_DELAYS_MS[Math.min(retryAttempt.current, RETRY_DELAYS_MS.length - 1)];
        retryAttempt.current += 1;
        const retryAt = Date.now() + delay;
        retryTimer.current = window.setTimeout(() => void saveRef.current(), delay);
        setSave({ kind: "offline", retryAt });
        return null;
      }
      if (err instanceof ApiError && err.status === 409 && "current_version" in err.data) {
        // An earlier save may have reached the server even though its reply
        // was lost. If the server already holds exactly these marks, it's saved.
        const latest = await api<MarksheetDetail>(`/marksheets/${id}`).catch(() => null);
        if (latest) {
          const fresh = Object.fromEntries(latest.rows.map((r) => [r.pupil.id, toEntry(r)]));
          if (dirtyIds.every((pid) => fresh[pid] && sameEntry(fresh[pid], entries[pid]))) {
            setSheet(latest);
            setBaseline(fresh);
            setSave({ kind: "saved", at: latest.updated_at ?? new Date().toISOString() });
            setRestored(null);
            clearDraft(userId, id);
            return latest.version;
          }
        }
        setConflict(true);
        setSave({ kind: "error", message: "Not saved: someone else changed this marksheet." });
      } else if (err instanceof ApiError && err.status === 422 && Array.isArray(err.data.errors)) {
        const map: Record<string, string> = {};
        for (const e of err.data.errors as { pupil_id: string; message: string }[]) map[e.pupil_id] = e.message;
        setServerErrors(map);
        setSave({ kind: "error", message: err.message });
        focusFirstInvalid(Object.keys(map));
      } else {
        setSave({ kind: "error", message: errorMessage(err) });
      }
      return null;
    }
  }

  saveRef.current = saveDraft;

  async function reviewLatest() {
    const { data, fresh } = await load();
    const changed = new Set(
      Object.keys(fresh).filter((pid) => baseline[pid] && !sameEntry(fresh[pid], baseline[pid])),
    );
    setEntries((prev) => {
      const next: Record<string, Entry> = {};
      for (const pid of Object.keys(fresh)) {
        const mine = prev[pid];
        const wasDirty = mine && baseline[pid] && !sameEntry(mine, baseline[pid]);
        next[pid] = wasDirty ? mine : fresh[pid];
      }
      return next;
    });
    setChangedByOthers(changed);
    setConflict(false);
    setSave({ kind: "unsaved" });
    setBanner({
      kind: "warning",
      text: changed.size
        ? `${plural(changed.size, "row")} changed since you opened the marksheet (highlighted). Your edits are kept. Review them, then save.`
        : "Loaded the latest saved version. Your edits are kept. Save when ready.",
    });
    if (!data.can_edit) setBanner({ kind: "warning", text: "This marksheet was submitted elsewhere and can no longer be edited." });
  }

  async function submit() {
    setBanner(null);
    setSubmitting(true);
    try {
      const version = await saveDraft();
      if (version === null) return;
      await api(`/marksheets/${id}/submit`, { body: { version } });
      // The submitted notice at the top of the page confirms the time.
      await load();
      setSave({ kind: "idle" });
    } catch (err) {
      if (err instanceof ApiError && Array.isArray(err.data.missing)) {
        const missing = err.data.missing as PupilSummary[];
        setTouched((prev) => ({ ...prev, ...Object.fromEntries(missing.map((p) => [p.id, true])) }));
        setServerErrors(Object.fromEntries(missing.map((p) => [p.id, "Enter a score or choose the applicable status."])));
        focusFirstInvalid(missing.map((p) => p.id));
      }
      setBanner({ kind: "error", text: errorMessage(err) });
    } finally {
      setSubmitting(false);
    }
  }

  function moveFocus(event: React.KeyboardEvent<HTMLInputElement>) {
    const target = event.currentTarget;
    const row = Number(target.dataset.row);
    const col = target.dataset.col;
    let next = row;
    if (event.key === "ArrowDown" || event.key === "Enter") next = row + 1;
    else if (event.key === "ArrowUp") next = row - 1;
    else return;
    event.preventDefault();
    tableRef.current?.querySelector<HTMLInputElement>(`input[data-row="${next}"][data-col="${col}"]`)?.focus();
  }

  async function chooseFile(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setBanner(null);
    try {
      const csv = await file.text();
      const result = await api<ImportPreview>(`/marksheets/${id}/import/preview`, { body: { csv, file_name: file.name } });
      setPreview({ ...result, csv, fileName: file.name });
      dialogRef.current?.showModal();
    } catch (err) {
      setBanner({ kind: "error", text: errorMessage(err) });
    }
  }

  async function applyImport() {
    if (!preview || !sheet) return;
    try {
      const result = await api<ImportPreview & { changed: number }>(`/marksheets/${id}/import/apply`, {
        body: { csv: preview.csv, file_name: preview.fileName, version: sheet.version },
      });
      dialogRef.current?.close();
      const { fresh } = await load();
      setEntries(fresh);
      setSave({ kind: "saved", at: new Date().toISOString() });
      setBanner({
        kind: result.summary.rejected ? "warning" : "success",
        text: `Imported ${plural(result.summary.valid, "row")}${result.summary.rejected ? `; ${plural(result.summary.rejected, "row")} rejected — download them, correct and import again` : ""}.`,
      });
    } catch (err) {
      dialogRef.current?.close();
      if (err instanceof ApiError && err.status === 409) setConflict(true);
      setBanner({ kind: "error", text: errorMessage(err) });
    }
  }

  function downloadRejected() {
    if (!preview) return;
    downloadCsv(
      `${sheet!.class_group.name}-${sheet!.subject.name}-rejected.csv`,
      [
        ["line", "admission_number", ...policy.components.map((c) => c.key), "status", "reason"],
        ...preview.rows
          .filter((r) => r.error)
          .map((r) => [r.line, r.admission_number, ...policy.components.map((c) => r.components[c.key] ?? ""), r.status ?? "", r.error]),
      ],
    );
  }

  function downloadTemplate() {
    downloadCsv(`${sheet!.class_group.name}-${sheet!.subject.name}.csv`, [
      ["admission_number", "name", ...policy.components.map((c) => c.key), "status"],
      ...pupils.map((p) => {
        const entry = entries[p.id];
        return [
          p.admission_number,
          p.name,
          ...policy.components.map((c) => (entry?.status === "entered" ? entry.components[c.key] ?? "" : "")),
          entry?.status === "absent" || entry?.status === "exempt" ? entry.status : "",
        ];
      }),
    ]);
  }

  const saveText =
    save.kind === "saving"
      ? "Saving…"
      : save.kind === "saved"
        ? `Draft saved at ${formatTime(save.at)}.`
        : save.kind === "unsaved"
          ? dirty ? `${plural(dirtyIds.length, "unsaved change")}.` : "All changes saved."
          : save.kind === "error"
            ? save.message
            : save.kind === "offline"
              ? `Not saved yet: no connection. ${plural(dirtyIds.length, "change")} kept on this device${save.retryAt ? `, trying again at ${formatTime(new Date(save.retryAt))}` : ""}.`
            : sheet.updated_at
              ? `Last saved ${formatDateTime(sheet.updated_at)}${sheet.updated_by ? ` by ${sheet.updated_by}` : ""}.`
              : "Not saved yet.";

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <p className="eyebrow">
            <Link href="/staff/marksheets">My marksheets</Link> · {sheet.term.label}
          </p>
          <h1>
            {sheet.class_group.name} · {sheet.subject.name}
          </h1>
          <p className="lede">
            {completed} of {plural(pupils.length, "pupil")} entered · maximum {policy.components.map((c) => `${c.label} ${c.max}`).join(", ")}
          </p>
        </div>
        <StatusBadge status={sheet.status} />
      </div>

      {sheet.status === "returned" && sheet.return_reason && (
        <div className="notice warning" role="status">
          <strong>Changes requested</strong>
          {sheet.return_reason}
        </div>
      )}
      {sheet.status === "submitted" && (
        <div className="notice info" role="status">
          Submitted to the headteacher for review{sheet.submitted_at ? ` on ${formatDateTime(sheet.submitted_at)}` : ""}. It
          opens for editing again only if it’s returned.
        </div>
      )}
      {sheet.status === "approved" && (
        <div className="notice success" role="status">Approved. These marks are part of the approved reports.</div>
      )}
      {!editable && (sheet.status === "draft" || sheet.status === "returned") && (
        <div className="notice info">You can view this marksheet but not edit it.</div>
      )}
      {banner && (
        <div className={`notice ${banner.kind}`} role={banner.kind === "error" ? "alert" : "status"}>
          {banner.text}
        </div>
      )}
      {editable && !online && (
        <div className="notice warning" role="status">
          <strong>You’re offline.</strong>
          Keep entering marks. They’re kept on this device and saved as soon as the connection returns. Keep this
          page open, and don’t sign out until they’re saved.
        </div>
      )}
      {restored && (
        <div className="notice warning" role="status">
          <strong>
            Restored {plural(restored.count, "unsaved change")} from this device, made {formatDateTime(restored.at)}.
          </strong>
          {restored.stale
            ? "The marksheet has also been saved elsewhere since then. Rows that differ from the saved version are highlighted: check them, then save."
            : "Save to keep them."}
        </div>
      )}
      {conflict && (
        <div className="notice error" role="alert">
          <strong>This marksheet changed since you opened it.</strong>
          Review the latest saved values before applying your edits. Your entries stay on screen.
          <div className="row" style={{ marginTop: 8 }}>
            <button type="button" className="secondary" onClick={reviewLatest}>Load latest saved values</button>
          </div>
        </div>
      )}

      {editable && (
        <div className="sheet-bar no-print">
          <div className="row">
            <p className={`save-state ${save.kind === "idle" ? "" : save.kind}`} role="status" aria-live="polite">
              {saveText}
            </p>
            <div className="row">
              <label className="button secondary" htmlFor="import-file" style={{ fontWeight: 600 }}>
                Import CSV
              </label>
              <input id="import-file" type="file" accept=".csv,text/csv" className="visually-hidden" onChange={chooseFile} />
              <button type="button" className="secondary" onClick={downloadTemplate}>Download CSV</button>
              {(save.kind === "error" || save.kind === "offline") && !conflict && (
                <button type="button" className="secondary" onClick={() => saveDraft()}>
                  {save.kind === "offline" ? "Try now" : "Try again"}
                </button>
              )}
              <button type="button" className="secondary" onClick={() => saveDraft()} disabled={!dirty || save.kind === "saving"}>
                Save draft
              </button>
              <button type="button" onClick={submit} disabled={submitting || save.kind === "saving"}>
                {submitting ? "Submitting…" : "Submit for review"}
              </button>
            </div>
          </div>
        </div>
      )}

      <div className="table-wrap cards">
        <table className="sheet-table" ref={tableRef}>
          <caption className="visually-hidden">
            {sheet.subject.name} marks for {sheet.class_group.name}. Use the arrow keys or Enter to move between pupils.
          </caption>
          <thead>
            <tr>
              <th scope="col" className="sticky-col">Pupil</th>
              <th scope="col">Result</th>
              {policy.components.map((c) => (
                <th scope="col" className="num" key={c.key}>{c.label} (/{c.max})</th>
              ))}
              <th scope="col" className="num">Total</th>
              <th scope="col">Grade</th>
            </tr>
          </thead>
          <tbody>
            {pupils.map((pupil, index) => {
              const entry = entries[pupil.id] ?? { status: "", components: {} };
              const error = errorFor(pupil.id);
              const live = liveTotal(policy, entry);
              const rowClass = error ? "row-error" : changedByOthers.has(pupil.id) ? "row-changed" : undefined;
              const errorId = `err-${pupil.id}`;
              return (
                <tr key={pupil.id} className={rowClass}>
                  <th scope="row" className="sticky-col pupil-name">
                    {pupil.name}
                    <small>{pupil.admission_number}{changedByOthers.has(pupil.id) ? " · changed by someone else" : ""}</small>
                    {error && <span id={errorId} className="cell-error" role="alert">{error}</span>}
                  </th>
                  <td data-label="Result">
                    {editable ? (
                      <select
                        aria-label={`Result for ${pupil.name}`}
                        value={entry.status}
                        onChange={(e) => setStatus(pupil.id, e.target.value as Entry["status"])}
                        data-pupil={entry.status === "" || entry.status !== "entered" ? pupil.id : undefined}
                        aria-invalid={error && entry.status === "" ? true : undefined}
                        aria-describedby={error ? errorId : undefined}
                      >
                        <option value="">Not entered</option>
                        <option value="entered">Marks</option>
                        <option value="absent">Absent</option>
                        <option value="exempt">Exempt</option>
                      </select>
                    ) : (
                      { "": "Not entered", entered: "Marks", absent: "Absent", exempt: "Exempt" }[entry.status]
                    )}
                  </td>
                  {policy.components.map((c, ci) => {
                    const value = entry.components[c.key] ?? "";
                    const fieldError = touched[pupil.id] && entry.status === "entered" ? componentError(c, value) : null;
                    return (
                      <td className="num" data-label={`${c.label} (/${c.max})`} key={c.key}>
                        {editable ? (
                          <input
                            inputMode="decimal"
                            autoComplete="off"
                            aria-label={`${c.label} for ${pupil.name}, out of ${c.max}`}
                            value={value}
                            disabled={entry.status === "absent" || entry.status === "exempt"}
                            onChange={(e) => setComponent(pupil.id, c.key, e.target.value)}
                            onBlur={() => entry.status === "entered" && setTouched((p) => ({ ...p, [pupil.id]: true }))}
                            onKeyDown={moveFocus}
                            data-row={index}
                            data-col={ci}
                            data-pupil={entry.status === "entered" && ci === 0 ? pupil.id : undefined}
                            aria-invalid={fieldError || (serverErrors[pupil.id] && entry.status === "entered") ? true : undefined}
                            aria-describedby={error ? errorId : undefined}
                          />
                        ) : (
                          value || "—"
                        )}
                      </td>
                    );
                  })}
                  <td className="num strong" data-label="Total">
                    {live?.total ?? (entry.status === "absent" ? "ABS" : entry.status === "exempt" ? "EX" : "—")}
                  </td>
                  <td data-label="Grade">{live?.grade ?? ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {pupils.length === 0 && (
        <div className="notice info">No pupils are enrolled in this class for the term. Ask the results coordinator.</div>
      )}

      <dialog ref={dialogRef} className="wide" aria-labelledby="import-title">
        {preview && (
          <div className="stack">
            <h2 id="import-title">Review import: {preview.fileName}</h2>
            <p>
              {plural(preview.summary.valid, "row")} ready · {plural(preview.summary.rejected, "row")} rejected. Nothing is
              saved until you apply. Rejected rows are left unchanged.
            </p>
            <div className="table-wrap" style={{ maxHeight: "50vh", overflow: "auto" }}>
              <table>
                <thead>
                  <tr>
                    <th scope="col" className="num">Line</th>
                    <th scope="col">Pupil</th>
                    {policy.components.map((c) => (
                      <th scope="col" className="num" key={c.key}>{c.label}</th>
                    ))}
                    <th scope="col">Result</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.rows.map((r) => (
                    <tr key={r.line} className={r.error ? "row-error" : undefined}>
                      <td className="num">{r.line}</td>
                      <td>
                        {r.name ?? r.admission_number}
                        {r.name && <small className="muted"> {r.admission_number}</small>}
                      </td>
                      {policy.components.map((c) => (
                        <td className="num" key={c.key}>{r.components[c.key] ?? ""}</td>
                      ))}
                      <td>{r.error ? <span className="cell-error">{r.error}</span> : r.status === "entered" ? "Ready" : r.status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {dirty && (
              <div className="notice warning">Save or discard your unsaved changes before applying an import.</div>
            )}
            <div className="row row-end">
              {preview.summary.rejected > 0 && (
                <button type="button" className="secondary" onClick={downloadRejected}>Download rejected rows</button>
              )}
              <button type="button" className="secondary" onClick={() => dialogRef.current?.close()}>Cancel</button>
              <button type="button" onClick={applyImport} disabled={dirty || preview.summary.valid === 0}>
                Apply {plural(preview.summary.valid, "valid row")}
              </button>
            </div>
          </div>
        )}
      </dialog>
    </div>
  );
}
