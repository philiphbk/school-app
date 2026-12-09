"use client";

import { useEffect, useState } from "react";

import { api, errorMessage } from "@/lib/api";
import { formatDateTime, plural } from "@/lib/format";
import type { PupilSummary } from "@/lib/types";
import { useMe } from "@/lib/use-me";

type Year = { id: string; name: string; starts_on: string };
type ClassInfo = { id: string; name: string; level_order: number };
type PlanRow = {
  pupil: PupilSummary;
  from_class: ClassInfo;
  action: "promote" | "repeat" | "graduate" | "leave" | "skip" | null;
  to_class: { id: string; name: string } | null;
  overridden: boolean;
  error: string | null;
  note: string | null;
};
type Plan = {
  from_year: { id: string; name: string };
  to_year: { id: string; name: string };
  rows: PlanRow[];
  counts: Record<string, number>;
  errors: number;
  already_executed: boolean;
};
type Run = { id: string; from_year: string; to_year: string; counts: Record<string, number>; executed_by: string; executed_at: string };

const ACTION_LABEL: Record<string, string> = {
  promote: "Promote",
  repeat: "Repeat the class",
  graduate: "Graduate",
  leave: "Leaving the school",
  skip: "Already enrolled",
  unresolved: "No destination",
};

export function Promotion() {
  const { has } = useMe();
  const [years, setYears] = useState<Year[]>([]);
  const [classes, setClasses] = useState<ClassInfo[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [fromYear, setFromYear] = useState("");
  const [toYear, setToYear] = useState("");
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [plan, setPlan] = useState<Plan | null>(null);
  const [notice, setNotice] = useState<{ kind: "success" | "error" | "warning"; text: string } | null>(null);
  const [confirmed, setConfirmed] = useState(false);

  async function loadBasics() {
    const setup = await api<{ years: Year[]; classes: ClassInfo[] }>("/setup");
    const sortedYears = [...setup.years].sort((a, b) => a.starts_on.localeCompare(b.starts_on));
    setYears(sortedYears);
    const sortedClasses = [...setup.classes].sort((a, b) => a.level_order - b.level_order);
    setClasses(sortedClasses);
    setRuns(await api<Run[]>("/promotion/runs"));
    if (sortedYears.length >= 2) {
      setFromYear(sortedYears[sortedYears.length - 2].id);
      setToYear(sortedYears[sortedYears.length - 1].id);
    }
    // Suggest the next class by level order; the last class graduates.
    const suggested: Record<string, string> = {};
    sortedClasses.forEach((c, i) => {
      const next = sortedClasses.slice(i + 1).find((n) => n.level_order > c.level_order);
      suggested[c.id] = next ? next.id : "graduate";
    });
    setMapping(suggested);
  }

  useEffect(() => {
    loadBasics().catch((err) => setNotice({ kind: "error", text: errorMessage(err) }));
  }, []);

  const body = { from_year_id: fromYear, to_year_id: toYear, class_mapping: mapping, overrides };

  async function preview() {
    setNotice(null);
    setConfirmed(false);
    try {
      setPlan(await api<Plan>("/promotion/preview", { body }));
    } catch (err) {
      setNotice({ kind: "error", text: errorMessage(err) });
    }
  }

  async function execute() {
    setNotice(null);
    try {
      const result = await api<{ counts: Record<string, number> }>("/promotion/execute", { body });
      setPlan(null);
      setConfirmed(false);
      await loadBasics();
      setNotice({
        kind: "success",
        text: `Promotion complete: ${Object.entries(result.counts).map(([k, v]) => `${v} ${ACTION_LABEL[k]?.toLowerCase() ?? k}`).join(", ")}.`,
      });
    } catch (err) {
      setNotice({ kind: "error", text: errorMessage(err) });
    }
  }

  const destinationOptions = (
    <>
      {classes.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
      <option value="graduate">Graduate</option>
      <option value="leave">Leaving the school</option>
    </>
  );

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <h1>Promotion</h1>
          <p className="lede">
            Move pupils into next year’s classes. Last year’s classes and released reports don’t change. A promotion runs
            once per year.
          </p>
        </div>
      </div>
      {notice && <div className={`notice ${notice.kind}`} role={notice.kind === "error" ? "alert" : "status"}>{notice.text}</div>}

      {years.length < 2 ? (
        <div className="notice info">Add next year’s academic year in setup before promoting.</div>
      ) : (
        <section className="panel stack" aria-labelledby="plan-title">
          <h2 id="plan-title">Plan</h2>
          <div className="inline-fields">
            <div className="field">
              <label htmlFor="from-year">From</label>
              <select id="from-year" value={fromYear} onChange={(e) => { setFromYear(e.target.value); setPlan(null); }}>
                {years.map((y) => <option key={y.id} value={y.id}>{y.name}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="to-year">To</label>
              <select id="to-year" value={toYear} onChange={(e) => { setToYear(e.target.value); setPlan(null); }}>
                {years.map((y) => <option key={y.id} value={y.id}>{y.name}</option>)}
              </select>
            </div>
          </div>
          <fieldset>
            <legend>Where each class goes</legend>
            <div className="inline-fields">
              {classes.map((c) => (
                <div className="field" key={c.id}>
                  <label htmlFor={`map-${c.id}`}>{c.name}</label>
                  <select
                    id={`map-${c.id}`}
                    value={mapping[c.id] ?? ""}
                    onChange={(e) => { setMapping({ ...mapping, [c.id]: e.target.value }); setPlan(null); }}
                  >
                    {destinationOptions}
                  </select>
                </div>
              ))}
            </div>
          </fieldset>
          <div className="row">
            <button type="button" onClick={preview} disabled={!fromYear || !toYear || fromYear === toYear}>
              Preview promotion
            </button>
          </div>
        </section>
      )}

      {plan && (
        <section className="stack" aria-labelledby="preview-title">
          <h2 id="preview-title">
            Preview: {plan.from_year.name} → {plan.to_year.name}
          </h2>
          <p role="status">
            {Object.entries(plan.counts).map(([k, v]) => `${v} ${ACTION_LABEL[k]?.toLowerCase() ?? k}`).join(" · ")}
            {plan.errors ? ` · ${plural(plan.errors, "pupil")} without a destination` : ""}
          </p>
          {plan.already_executed && (
            <div className="notice warning">Promotion from {plan.from_year.name} has already run.</div>
          )}
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Pupil</th>
                  <th scope="col">Now</th>
                  <th scope="col">Next year</th>
                  <th scope="col">Exception</th>
                </tr>
              </thead>
              <tbody>
                {plan.rows.map((r) => (
                  <tr key={r.pupil.id} className={r.error ? "row-error" : r.overridden ? "row-changed" : undefined}>
                    <th scope="row">{r.pupil.name} <span className="muted small">{r.pupil.admission_number}</span></th>
                    <td>{r.from_class.name}</td>
                    <td>
                      {r.error ? <span className="cell-error">{r.error}</span> : r.to_class ? `${ACTION_LABEL[r.action ?? ""]}: ${r.to_class.name}` : ACTION_LABEL[r.action ?? ""]}
                      {r.note && <span className="small muted" style={{ display: "block" }}>{r.note}</span>}
                    </td>
                    <td>
                      <label className="visually-hidden" htmlFor={`ov-${r.pupil.id}`}>Exception for {r.pupil.name}</label>
                      <select
                        id={`ov-${r.pupil.id}`}
                        value={overrides[r.pupil.id] ?? ""}
                        disabled={r.action === "skip"}
                        onChange={(e) => {
                          const next = { ...overrides };
                          if (e.target.value) next[r.pupil.id] = e.target.value;
                          else delete next[r.pupil.id];
                          setOverrides(next);
                        }}
                      >
                        <option value="">Follow the class</option>
                        <option value="repeat">Repeat {r.from_class.name}</option>
                        {destinationOptions}
                      </select>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="row">
            <button type="button" className="secondary" onClick={preview}>Update preview</button>
          </div>
          {has("admin") && !plan.already_executed && (
            <div className="panel stack">
              <label className="check">
                <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
                I’ve reviewed this plan. Enrol {plural(plan.rows.filter((r) => r.action === "promote" || r.action === "repeat").length, "pupil")}{" "}
                in {plan.to_year.name}. This can run only once.
              </label>
              <div className="row">
                <button type="button" onClick={execute} disabled={!confirmed || plan.errors > 0}>
                  Run promotion
                </button>
              </div>
              {plan.errors > 0 && <p className="muted small">Choose a destination for every pupil first.</p>}
            </div>
          )}
          {!has("admin") && <p className="muted small">Only an administrator can run the promotion.</p>}
        </section>
      )}

      {runs.length > 0 && (
        <section className="stack" aria-labelledby="runs-title">
          <h2 id="runs-title">Completed promotions</h2>
          <ul className="card-list">
            {runs.map((r) => (
              <li key={r.id} className="card">
                <div className="grow">
                  <strong>{r.from_year} → {r.to_year}</strong>
                  <span className="small muted" style={{ display: "block" }}>
                    {r.executed_by} · {formatDateTime(r.executed_at)} ·{" "}
                    {Object.entries(r.counts).map(([k, v]) => `${v} ${ACTION_LABEL[k]?.toLowerCase() ?? k}`).join(", ")}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
