"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { DeliveryStatus } from "@/components/delivery-status";
import { InviteLink } from "@/components/invite-link";
import { StatusBadge } from "@/components/status-badge";
import { api, ApiError, errorMessage } from "@/lib/api";
import { downloadCsv, formatDateTime, plural, ROLE_LABEL } from "@/lib/format";
import type { Band, Component, Delivery, InvitationResult, Policy, PupilSummary, TermInfo } from "@/lib/types";
import { useMe } from "@/lib/use-me";

type SetupData = {
  years: { id: string; name: string; starts_on: string; ends_on: string; terms: TermInfo[] }[];
  current_term: TermInfo | null;
  classes: { id: string; name: string; level_order: number; is_active: boolean; pupil_count: number }[];
  subjects: { id: string; name: string; display_order: number }[];
  staff: { id: string; full_name: string; email: string; roles: { role: string; membership_id: string }[] }[];
  pending_invitations: {
    id: string;
    email: string;
    full_name: string;
    role: string;
    expires_at: string;
    delivery: Delivery | null;
  }[];
  email_enabled: boolean;
  assignments: {
    id: string;
    class_group_id: string;
    subject_id: string | null;
    user_id: string;
    teacher: string;
    is_class_teacher: boolean;
  }[];
  marksheets: { id: string; class_group_id: string; subject_id: string; status: string }[];
};

type Notice = { kind: "success" | "error"; text: string; section: string };

function formValues(event: React.FormEvent<HTMLFormElement>) {
  event.preventDefault();
  return Object.fromEntries(new FormData(event.currentTarget).entries()) as Record<string, string>;
}

function describeError(err: unknown): string {
  if (err instanceof ApiError && Array.isArray(err.data.errors) && typeof err.data.errors[0] === "string") {
    return `${err.message} ${(err.data.errors as string[]).join(" ")}`;
  }
  return errorMessage(err);
}

export function Setup() {
  const { has } = useMe();
  const [data, setData] = useState<SetupData | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [invite, setInvite] = useState<InvitationResult | null>(null);

  const load = useCallback(async () => setData(await api<SetupData>("/setup")), []);
  useEffect(() => {
    load().catch((err) => setNotice({ kind: "error", text: errorMessage(err), section: "top" }));
  }, [load]);

  async function run(section: string, action: () => Promise<string>, form?: HTMLFormElement) {
    setNotice(null);
    try {
      const text = await action();
      form?.reset();
      await load();
      setNotice({ kind: "success", text, section });
    } catch (err) {
      setNotice({ kind: "error", text: describeError(err), section });
    }
  }

  const sectionNotice = (section: string) =>
    notice?.section === section ? (
      <div className={`notice ${notice.kind}`} role={notice.kind === "error" ? "alert" : "status"}>{notice.text}</div>
    ) : null;

  if (!data) {
    return notice ? <div className="notice error" role="alert">{notice.text}</div> : <p role="status">Loading setup…</p>;
  }

  const term = data.current_term;
  const teachers = data.staff.filter((s) => s.roles.some((r) => r.role === "teacher"));
  const className = (id: string) => data.classes.find((c) => c.id === id)?.name ?? "";
  const subjectName = (id: string | null) => (id ? data.subjects.find((s) => s.id === id)?.name ?? "" : "All subjects");

  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <h1>Setup</h1>
          <p className="lede">
            {term ? `Current term: ${term.label}` : "Start by adding the academic year and making a term current."}
          </p>
        </div>
      </div>
      {sectionNotice("top")}
      <nav aria-label="Setup sections" className="row small">
        {["School", "Term", "Classes", "Subjects", "Roster", "Staff", "Assignments", "Marksheets", "Grading", "Email"].map((s) => (
          <a key={s} href={`#${s.toLowerCase()}`}>{s}</a>
        ))}
      </nav>

      {/* School ----------------------------------------------------------- */}
      <section id="school" className="panel stack" aria-labelledby="school-title">
        <h2 id="school-title">School details</h2>
        <SchoolDetails canEdit={has("admin")} />
      </section>

      {/* Term ------------------------------------------------------------- */}
      <section id="term" className="panel stack" aria-labelledby="term-title">
        <h2 id="term-title">Academic years and terms</h2>
        {sectionNotice("term")}
        {data.years.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th scope="col">Year</th><th scope="col">Terms</th></tr>
              </thead>
              <tbody>
                {data.years.map((y) => (
                  <tr key={y.id}>
                    <th scope="row">{y.name}</th>
                    <td>
                      <div className="row">
                        {y.terms.map((t) =>
                          t.is_current ? (
                            <StatusBadge key={t.id} status="published" label={`${t.name} (current)`} />
                          ) : (
                            <button
                              key={t.id}
                              type="button"
                              className="secondary"
                              onClick={() =>
                                run("term", async () => {
                                  await api(`/terms/${t.id}/make-current`, { method: "POST" });
                                  return `${t.label} is now the current term.`;
                                })
                              }
                            >
                              Make {t.name.toLowerCase()} current
                            </button>
                          ),
                        )}
                        {y.terms.length === 0 && <span className="muted">No terms yet</span>}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <form
          className="inline-fields"
          onSubmit={(e) => {
            const v = formValues(e);
            const form = e.currentTarget;
            run("term", async () => {
              await api("/years", { body: v });
              return `Added ${v.name}.`;
            }, form);
          }}
        >
          <div className="field">
            <label htmlFor="year-name">New academic year</label>
            <input id="year-name" name="name" placeholder="2026/2027" required maxLength={40} />
          </div>
          <div className="field">
            <label htmlFor="year-start">Starts</label>
            <input id="year-start" name="starts_on" type="date" required />
          </div>
          <div className="field">
            <label htmlFor="year-end">Ends</label>
            <input id="year-end" name="ends_on" type="date" required />
          </div>
          <button type="submit" className="secondary">Add year</button>
        </form>
        {data.years.length > 0 && (
          <form
            className="inline-fields"
            onSubmit={(e) => {
              const v = formValues(e);
              const form = e.currentTarget;
              run("term", async () => {
                await api("/terms", {
                  body: { academic_year_id: v.year, number: Number(v.number), make_current: v.make_current === "on" },
                });
                return "Term added.";
              }, form);
            }}
          >
            <div className="field">
              <label htmlFor="term-year">Year</label>
              <select id="term-year" name="year">
                {data.years.map((y) => <option key={y.id} value={y.id}>{y.name}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="term-number">Term</label>
              <select id="term-number" name="number">
                <option value="1">First term</option>
                <option value="2">Second term</option>
                <option value="3">Third term</option>
              </select>
            </div>
            <label className="check"><input type="checkbox" name="make_current" defaultChecked /> Make current</label>
            <button type="submit" className="secondary">Add term</button>
          </form>
        )}
        {term && (
          <form
            key={term.id}
            className="stack"
            onSubmit={(e) => {
              const v = formValues(e);
              run("term", async () => {
                await api(`/terms/${term.id}/dates`, {
                  method: "PUT",
                  body: {
                    starts_on: v.starts_on || null,
                    ends_on: v.ends_on || null,
                    next_term_begins: v.next_term_begins || null,
                  },
                });
                return `Saved dates for ${term.label}.`;
              });
            }}
          >
            <h3>Dates for {term.label}</h3>
            <p className="small muted">
              Registers can only be taken between the start and end dates. “Next term begins” is printed on report cards.
            </p>
            <div className="inline-fields">
              <div className="field">
                <label htmlFor="term-starts">Starts</label>
                <input id="term-starts" name="starts_on" type="date" defaultValue={term.starts_on ?? ""} />
              </div>
              <div className="field">
                <label htmlFor="term-ends">Ends</label>
                <input id="term-ends" name="ends_on" type="date" defaultValue={term.ends_on ?? ""} />
              </div>
              <div className="field">
                <label htmlFor="term-next">Next term begins</label>
                <input id="term-next" name="next_term_begins" type="date" defaultValue={term.next_term_begins ?? ""} />
              </div>
              <button type="submit" className="secondary">Save dates</button>
            </div>
          </form>
        )}
      </section>

      {/* Classes ------------------------------------------------------------ */}
      <section id="classes" className="panel stack" aria-labelledby="classes-title">
        <h2 id="classes-title">Classes</h2>
        {sectionNotice("classes")}
        {data.classes.length > 0 && (
          <ul className="card-list">
            {data.classes.map((c) => (
              <ClassPupils key={c.id} cls={c} termId={term?.id ?? null} />
            ))}
          </ul>
        )}
        <form
          className="inline-fields"
          onSubmit={(e) => {
            const v = formValues(e);
            const form = e.currentTarget;
            run("classes", async () => {
              await api("/classes", { body: { name: v.name, level_order: Number(v.level_order) } });
              return `Added ${v.name}.`;
            }, form);
          }}
        >
          <div className="field">
            <label htmlFor="class-name">Class name</label>
            <input id="class-name" name="name" placeholder="Primary 4A" required maxLength={80} />
          </div>
          <div className="field">
            <label htmlFor="class-order">Order</label>
            <span className="hint">Lower numbers come first; used for promotion.</span>
            <input id="class-order" name="level_order" type="number" min={0} max={100} defaultValue={10} required />
          </div>
          <button type="submit" className="secondary">Add class</button>
        </form>
      </section>

      {/* Subjects ----------------------------------------------------------- */}
      <section id="subjects" className="panel stack" aria-labelledby="subjects-title">
        <h2 id="subjects-title">Subjects</h2>
        {sectionNotice("subjects")}
        {data.subjects.length > 0 && <p>{data.subjects.map((s) => s.name).join(" · ")}</p>}
        <form
          className="inline-fields"
          onSubmit={(e) => {
            const v = formValues(e);
            const form = e.currentTarget;
            run("subjects", async () => {
              await api("/subjects", { body: { name: v.name, display_order: Number(v.display_order) } });
              return `Added ${v.name}.`;
            }, form);
          }}
        >
          <div className="field">
            <label htmlFor="subject-name">Subject</label>
            <input id="subject-name" name="name" placeholder="Mathematics" required maxLength={100} />
          </div>
          <div className="field">
            <label htmlFor="subject-order">Report order</label>
            <input id="subject-order" name="display_order" type="number" min={0} max={1000} defaultValue={data.subjects.length + 1} />
          </div>
          <button type="submit" className="secondary">Add subject</button>
        </form>
      </section>

      {/* Roster ------------------------------------------------------------- */}
      <section id="roster" className="panel stack" aria-labelledby="roster-title">
        <h2 id="roster-title">Import pupils</h2>
        {sectionNotice("roster")}
        {data.years.length === 0 ? (
          <p className="muted">Add an academic year first.</p>
        ) : (
          <RosterImport
            years={data.years}
            defaultYear={term?.academic_year_id ?? data.years[data.years.length - 1].id}
            onDone={async (text) => {
              await load();
              setNotice({ kind: "success", text, section: "roster" });
            }}
          />
        )}
      </section>

      {/* Staff -------------------------------------------------------------- */}
      <section id="staff" className="panel stack" aria-labelledby="staff-title">
        <h2 id="staff-title">Staff</h2>
        {sectionNotice("staff")}
        {!data.email_enabled && (
          <p className="small muted">
            Email isn’t set up for this school, so invitations aren’t emailed. Copy each link and send it yourself.
          </p>
        )}
        {invite && <InviteLink result={invite} />}
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th scope="col">Name</th><th scope="col">Email</th><th scope="col">Roles</th></tr>
            </thead>
            <tbody>
              {data.staff.map((s) => (
                <tr key={s.id}>
                  <th scope="row">{s.full_name}</th>
                  <td>{s.email}</td>
                  <td>
                    <div className="row">
                      {s.roles.map((r) => (
                        <span key={r.membership_id} className="badge">
                          {ROLE_LABEL[r.role]}
                          {has("admin") && (
                            <button
                              type="button"
                              className="link"
                              style={{ minHeight: 0, padding: "0 4px" }}
                              aria-label={`Remove ${ROLE_LABEL[r.role]} role from ${s.full_name}`}
                              onClick={() => {
                                if (!window.confirm(`Remove the ${ROLE_LABEL[r.role]} role from ${s.full_name}?`)) return;
                                run("staff", async () => {
                                  await api(`/memberships/${r.membership_id}/revoke`, { method: "POST" });
                                  return `Removed ${ROLE_LABEL[r.role]} role from ${s.full_name}.`;
                                });
                              }}
                            >
                              ×
                            </button>
                          )}
                        </span>
                      ))}
                    </div>
                  </td>
                </tr>
              ))}
              {data.pending_invitations.map((i) => (
                <tr key={i.id}>
                  <th scope="row">{i.full_name} <span className="small muted">(invited)</span></th>
                  <td>
                    {i.email}
                    <br />
                    <DeliveryStatus delivery={i.delivery} />
                  </td>
                  <td>
                    {ROLE_LABEL[i.role]}{" "}
                    <button
                      type="button"
                      className="link"
                      onClick={() =>
                        run("staff", async () => {
                          const result = await api<InvitationResult>(`/invitations/${i.id}/resend`, { method: "POST" });
                          setInvite(result);
                          return `Made a new link for ${i.full_name}. The earlier link no longer works.`;
                        })
                      }
                    >
                      Send new link
                    </button>
                    <button
                      type="button"
                      className="link"
                      onClick={() =>
                        run("staff", async () => {
                          await api(`/invitations/${i.id}/revoke`, { method: "POST" });
                          return `Cancelled the invitation for ${i.full_name}.`;
                        })
                      }
                    >
                      Cancel invitation
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <form
          className="inline-fields"
          onSubmit={(e) => {
            const v = formValues(e);
            const form = e.currentTarget;
            run("staff", async () => {
              const result = await api<InvitationResult>("/staff/invitations", { body: v });
              setInvite(result);
              return result.emailed ? `Invitation emailed to ${v.full_name}.` : `Invitation created for ${v.full_name}.`;
            }, form);
          }}
        >
          <div className="field">
            <label htmlFor="staff-name">Name</label>
            <input id="staff-name" name="full_name" required maxLength={200} />
          </div>
          <div className="field">
            <label htmlFor="staff-email">Email</label>
            <input id="staff-email" name="email" type="email" required maxLength={320} />
          </div>
          <div className="field">
            <label htmlFor="staff-role">Role</label>
            <select id="staff-role" name="role" defaultValue="teacher">
              <option value="teacher">Teacher</option>
              <option value="approver">Approver (headteacher)</option>
              <option value="coordinator">Results coordinator</option>
              <option value="bursar">Bursar (fees)</option>
              {has("admin") && <option value="admin">Administrator</option>}
            </select>
          </div>
          <button type="submit" className="secondary">Invite</button>
        </form>
      </section>

      {/* Assignments -------------------------------------------------------- */}
      <section id="assignments" className="panel stack" aria-labelledby="assign-title">
        <h2 id="assign-title">Teacher assignments{term ? ` · ${term.label}` : ""}</h2>
        {sectionNotice("assignments")}
        {!term ? (
          <p className="muted">Make a term current first.</p>
        ) : (
          <>
            {data.assignments.length > 0 && (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Class</th><th scope="col">Teacher</th><th scope="col">Subject</th>
                      <th scope="col">Class teacher</th><th scope="col"><span className="visually-hidden">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...data.assignments]
                      .sort((a, b) => className(a.class_group_id).localeCompare(className(b.class_group_id)))
                      .map((a) => (
                        <tr key={a.id}>
                          <th scope="row">{className(a.class_group_id)}</th>
                          <td>{a.teacher}</td>
                          <td>{subjectName(a.subject_id)}</td>
                          <td>{a.is_class_teacher ? "Yes" : ""}</td>
                          <td className="num">
                            <button
                              type="button"
                              className="link"
                              onClick={() =>
                                run("assignments", async () => {
                                  await api(`/assignments/${a.id}`, { method: "DELETE" });
                                  return `Removed ${a.teacher} from ${className(a.class_group_id)}.`;
                                })
                              }
                            >
                              Remove
                            </button>
                          </td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
            )}
            {teachers.length === 0 ? (
              <p className="muted">Invite teachers first. They appear here once they accept.</p>
            ) : (
              <form
                className="inline-fields"
                onSubmit={(e) => {
                  const v = formValues(e);
                  const form = e.currentTarget;
                  run("assignments", async () => {
                    await api("/assignments", {
                      body: {
                        term_id: term.id,
                        class_group_id: v.class_group_id,
                        user_id: v.user_id,
                        subject_id: v.subject_id || null,
                        is_class_teacher: v.is_class_teacher === "on",
                      },
                    });
                    return "Assignment added.";
                  }, form);
                }}
              >
                <div className="field">
                  <label htmlFor="as-class">Class</label>
                  <select id="as-class" name="class_group_id" required>
                    {data.classes.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="as-teacher">Teacher</label>
                  <select id="as-teacher" name="user_id" required>
                    {teachers.map((t) => <option key={t.id} value={t.id}>{t.full_name}</option>)}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="as-subject">Subject</label>
                  <select id="as-subject" name="subject_id">
                    <option value="">All subjects</option>
                    {data.subjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                  </select>
                </div>
                <label className="check"><input type="checkbox" name="is_class_teacher" /> Class teacher</label>
                <button type="submit" className="secondary">Assign</button>
              </form>
            )}
          </>
        )}
      </section>

      {/* Marksheets --------------------------------------------------------- */}
      <section id="marksheets" className="panel stack" aria-labelledby="ms-title">
        <h2 id="ms-title">Subjects per class{term ? ` · ${term.label}` : ""}</h2>
        {sectionNotice("marksheets")}
        {!term ? (
          <p className="muted">Make a term current first.</p>
        ) : data.subjects.length === 0 || data.classes.length === 0 ? (
          <p className="muted">Add classes and subjects first.</p>
        ) : (
          <>
            <p className="muted small">Each ticked subject gets a marksheet for the class. Existing marksheets aren’t changed.</p>
            {data.classes.map((c) => {
              const existing = new Set(data.marksheets.filter((m) => m.class_group_id === c.id).map((m) => m.subject_id));
              return (
                <form
                  key={c.id}
                  onSubmit={(e) => {
                    e.preventDefault();
                    const ids = new FormData(e.currentTarget).getAll("subject_ids").map(String);
                    run("marksheets", async () => {
                      const result = await api<{ created: number }>("/marksheets", {
                        body: { term_id: term.id, class_group_id: c.id, subject_ids: ids },
                      });
                      return `${c.name}: added ${plural(result.created, "marksheet")}.`;
                    });
                  }}
                >
                  <fieldset>
                    <legend>{c.name}</legend>
                    <div className="row">
                      {data.subjects.map((s) => (
                        <label className="check" key={s.id} style={{ marginRight: 12 }}>
                          <input
                            type="checkbox"
                            name="subject_ids"
                            value={s.id}
                            defaultChecked={existing.has(s.id)}
                            disabled={existing.has(s.id)}
                          />
                          {s.name}
                        </label>
                      ))}
                      <button type="submit" className="secondary">Add subjects</button>
                    </div>
                  </fieldset>
                </form>
              );
            })}
          </>
        )}
      </section>

      {/* Grading ------------------------------------------------------------ */}
      <section id="grading" className="panel stack" aria-labelledby="grading-title">
        <h2 id="grading-title">Grading policy</h2>
        {sectionNotice("grading")}
        <PolicyEditor
          canPublish={has("admin", "approver")}
          onPublished={(version) => setNotice({ kind: "success", text: `Published grading policy version ${version}. New marksheets use it. Existing marksheets keep their version until moved to it from the class review page.`, section: "grading" })}
          onError={(text) => setNotice({ kind: "error", text, section: "grading" })}
        />
      </section>

      {/* Email -------------------------------------------------------------- */}
      <section id="email" className="panel stack" aria-labelledby="email-title">
        <h2 id="email-title">Email delivery</h2>
        <EmailLog />
      </section>
    </div>
  );
}

function ClassPupils({
  cls,
  termId,
}: {
  cls: SetupData["classes"][number];
  termId: string | null;
}) {
  const [pupils, setPupils] = useState<PupilSummary[] | null>(null);
  const [open, setOpen] = useState(false);
  return (
    <li className="card" style={{ display: "block" }}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <strong>{cls.name}</strong>
        <span className="muted small">{plural(cls.pupil_count, "pupil")} this year</span>
        {termId && cls.pupil_count > 0 && (
          <button
            type="button"
            className="link"
            aria-expanded={open}
            onClick={async () => {
              if (!open && !pupils) setPupils(await api<PupilSummary[]>(`/pupils?term_id=${termId}&class_group_id=${cls.id}`));
              setOpen(!open);
            }}
          >
            {open ? "Hide pupils" : "Show pupils"}
          </button>
        )}
      </div>
      {open && pupils && (
        <ul className="small" style={{ columns: "16rem", marginTop: 8 }}>
          {pupils.map((p) => (
            <li key={p.id}>
              <Link href={`/staff/pupils/${p.id}`}>{p.name}</Link> <span className="muted">{p.admission_number}</span>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

type RosterRow = {
  line: number;
  admission_number: string;
  first_name: string;
  last_name: string;
  class: string;
  action: string | null;
  error: string | null;
};

function RosterImport({
  years,
  defaultYear,
  onDone,
}: {
  years: SetupData["years"];
  defaultYear: string;
  onDone: (text: string) => Promise<void>;
}) {
  const [yearId, setYearId] = useState(defaultYear);
  const [preview, setPreview] = useState<{ csv: string; fileName: string; rows: RosterRow[]; summary: { valid: number; rejected: number } } | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function choose(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setError(null);
    try {
      const csv = await file.text();
      const result = await api<{ rows: RosterRow[]; summary: { valid: number; rejected: number } }>(
        "/roster/import/preview",
        { body: { academic_year_id: yearId, csv, file_name: file.name } },
      );
      setPreview({ ...result, csv, fileName: file.name });
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  async function apply() {
    if (!preview) return;
    try {
      const result = await api<{ summary: { valid: number; rejected: number } }>("/roster/import/apply", {
        body: { academic_year_id: yearId, csv: preview.csv, file_name: preview.fileName },
      });
      setPreview(null);
      await onDone(`Imported ${plural(result.summary.valid, "pupil")}${result.summary.rejected ? `; ${result.summary.rejected} rejected` : ""}.`);
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  return (
    <div className="stack">
      <p className="muted small">
        CSV columns: admission_number, first_name, last_name, other_names (optional), class. Class names must match the
        classes above. Existing pupils are matched by admission number, so re-importing a corrected file doesn’t duplicate
        anyone.
      </p>
      <div className="inline-fields">
        <div className="field">
          <label htmlFor="roster-year">Enrol for</label>
          <select id="roster-year" value={yearId} onChange={(e) => setYearId(e.target.value)}>
            {years.map((y) => <option key={y.id} value={y.id}>{y.name}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="roster-file">CSV file</label>
          <input id="roster-file" type="file" accept=".csv,text/csv" onChange={choose} />
        </div>
        <button
          type="button"
          className="secondary"
          onClick={() => downloadCsv("roster-template.csv", [["admission_number", "first_name", "last_name", "other_names", "class"]])}
        >
          Download template
        </button>
      </div>
      {error && <div className="notice error" role="alert">{error}</div>}
      {preview && (
        <div className="stack">
          <p role="status">
            {preview.fileName}: {plural(preview.summary.valid, "row")} ready, {plural(preview.summary.rejected, "row")} rejected.
            Nothing is saved until you apply.
          </p>
          <div className="table-wrap" style={{ maxHeight: "50vh", overflow: "auto" }}>
            <table>
              <thead>
                <tr><th scope="col" className="num">Line</th><th scope="col">Pupil</th><th scope="col">Class</th><th scope="col">Result</th></tr>
              </thead>
              <tbody>
                {preview.rows.map((r) => (
                  <tr key={r.line} className={r.error ? "row-error" : undefined}>
                    <td className="num">{r.line}</td>
                    <td>{r.last_name} {r.first_name} <span className="muted small">{r.admission_number}</span></td>
                    <td>{r.class}</td>
                    <td>{r.error ? <span className="cell-error">{r.error}</span> : r.action}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="row">
            {preview.summary.rejected > 0 && (
              <button
                type="button"
                className="secondary"
                onClick={() =>
                  downloadCsv("roster-rejected.csv", [
                    ["line", "admission_number", "first_name", "last_name", "class", "reason"],
                    ...preview.rows.filter((r) => r.error).map((r) => [r.line, r.admission_number, r.first_name, r.last_name, r.class, r.error]),
                  ])
                }
              >
                Download rejected rows
              </button>
            )}
            <button type="button" className="secondary" onClick={() => setPreview(null)}>Cancel</button>
            <button type="button" onClick={apply} disabled={preview.summary.valid === 0}>
              Apply {plural(preview.summary.valid, "valid row")}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function PolicyEditor({
  canPublish,
  onPublished,
  onError,
}: {
  canPublish: boolean;
  onPublished: (version: number) => void;
  onError: (text: string) => void;
}) {
  const [policy, setPolicy] = useState<Policy | null>(null);
  const [components, setComponents] = useState<Component[]>([]);
  const [bands, setBands] = useState<Band[]>([]);
  const [absentZero, setAbsentZero] = useState(false);
  const [passMark, setPassMark] = useState(40);

  const reset = useCallback((p: Policy) => {
    setPolicy(p);
    setComponents(p.components.map((c) => ({ ...c })));
    setBands(p.bands.map((b) => ({ ...b })));
    setAbsentZero(p.absent_counts_as_zero);
    setPassMark(p.pass_mark);
  }, []);

  useEffect(() => {
    api<Policy>("/policy").then(reset).catch((err) => onError(errorMessage(err)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reset]);

  if (!policy) return <p role="status">Loading policy…</p>;
  const total = components.reduce((s, c) => s + (Number(c.max) || 0), 0);

  async function publish() {
    try {
      const result = await api<Policy>("/policy", {
        body: { components, bands, absent_counts_as_zero: absentZero, pass_mark: passMark },
      });
      reset(result);
      onPublished(result.version);
    } catch (err) {
      onError(describeError(err));
    }
  }

  return (
    <div className="stack">
      <p className="muted small">
        Version {policy.version}. These defaults are placeholders until the school’s academic lead signs off the rules.
        Publishing creates a new version; approved reports keep the version they were approved with.
      </p>
      <fieldset>
        <legend>Assessments (total {total})</legend>
        {components.map((c, i) => (
          <div className="inline-fields" key={i} style={{ marginBottom: 8 }}>
            <div className="field">
              <label htmlFor={`c-label-${i}`}>Label</label>
              <input id={`c-label-${i}`} value={c.label} disabled={!canPublish}
                onChange={(e) => setComponents(components.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)))} />
            </div>
            <div className="field">
              <label htmlFor={`c-key-${i}`}>CSV column</label>
              <input id={`c-key-${i}`} value={c.key} disabled={!canPublish}
                onChange={(e) => setComponents(components.map((x, j) => (j === i ? { ...x, key: e.target.value.trim() } : x)))} />
            </div>
            <div className="field">
              <label htmlFor={`c-max-${i}`}>Maximum</label>
              <input id={`c-max-${i}`} type="number" min={1} value={c.max} disabled={!canPublish}
                onChange={(e) => setComponents(components.map((x, j) => (j === i ? { ...x, max: Number(e.target.value) } : x)))} />
            </div>
            {canPublish && components.length > 1 && (
              <button type="button" className="link" onClick={() => setComponents(components.filter((_, j) => j !== i))}>
                Remove
              </button>
            )}
          </div>
        ))}
        {canPublish && (
          <button type="button" className="secondary" onClick={() => setComponents([...components, { key: `test${components.length + 1}`, label: "Test", max: 10 }])}>
            Add assessment
          </button>
        )}
      </fieldset>
      <fieldset>
        <legend>Grade bands (percentage)</legend>
        {bands.map((b, i) => (
          <div className="inline-fields" key={i} style={{ marginBottom: 8 }}>
            <div className="field">
              <label htmlFor={`b-grade-${i}`}>Grade</label>
              <input id={`b-grade-${i}`} value={b.grade} disabled={!canPublish}
                onChange={(e) => setBands(bands.map((x, j) => (j === i ? { ...x, grade: e.target.value } : x)))} />
            </div>
            <div className="field">
              <label htmlFor={`b-min-${i}`}>From</label>
              <input id={`b-min-${i}`} type="number" min={0} max={100} value={b.min} disabled={!canPublish}
                onChange={(e) => setBands(bands.map((x, j) => (j === i ? { ...x, min: Number(e.target.value) } : x)))} />
            </div>
            <div className="field">
              <label htmlFor={`b-remark-${i}`}>Remark</label>
              <input id={`b-remark-${i}`} value={b.remark} disabled={!canPublish}
                onChange={(e) => setBands(bands.map((x, j) => (j === i ? { ...x, remark: e.target.value } : x)))} />
            </div>
            {canPublish && bands.length > 1 && (
              <button type="button" className="link" onClick={() => setBands(bands.filter((_, j) => j !== i))}>Remove</button>
            )}
          </div>
        ))}
        {canPublish && (
          <button type="button" className="secondary" onClick={() => setBands([...bands, { grade: "", min: 0, remark: "" }])}>
            Add band
          </button>
        )}
      </fieldset>
      <label className="check">
        <input type="checkbox" checked={absentZero} disabled={!canPublish} onChange={(e) => setAbsentZero(e.target.checked)} />
        Count an absent pupil’s subject as zero (otherwise it’s left out of the average)
      </label>
      <div className="field" style={{ maxWidth: "12rem" }}>
        <label htmlFor="pass-mark">Pass mark (%)</label>
        <input id="pass-mark" type="number" min={0} max={100} value={passMark} disabled={!canPublish}
          onChange={(e) => setPassMark(Number(e.target.value))} />
      </div>
      {canPublish ? (
        <div className="row">
          <button type="button" className="secondary" onClick={() => reset(policy)}>Discard changes</button>
          <button type="button" onClick={publish}>Publish as version {policy.version + 1}</button>
        </div>
      ) : (
        <p className="muted small">Only an administrator or approver can change the grading policy.</p>
      )}
    </div>
  );
}


type OutboxData = {
  enabled: boolean;
  backend: string;
  counts: Partial<Record<Delivery["status"], number>>;
  messages: ({ id: string; kind: string; to: string; subject: string; created_at: string; can_retry: boolean } & Delivery)[];
};

const EMAIL_KIND: Record<string, string> = {
  invitation: "Invitation",
  password_reset: "Password reset",
  report_released: "Report released",
  payment_receipt: "Payment receipt",
  fee_invoice: "Fee invoice",
};

function EmailLog() {
  const [data, setData] = useState<OutboxData | null>(null);
  const [message, setMessage] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [filter, setFilter] = useState("");

  const load = useCallback(async () => {
    setData(await api<OutboxData>(`/outbox${filter ? `?status=${filter}` : ""}`));
  }, [filter]);
  useEffect(() => {
    load().catch((err) => setMessage({ kind: "error", text: errorMessage(err) }));
  }, [load]);

  if (!data) return message ? <div className="notice error" role="alert">{message.text}</div> : <p role="status">Loading…</p>;
  if (!data.enabled) {
    return (
      <p className="muted">
        Email is off. Invitations show a link to copy, and guardians aren’t emailed when reports are released. Your
        technical contact can turn email on with the GISL_MAIL_* settings described in the hosting notes.
      </p>
    );
  }
  return (
    <div className="stack">
      {message && <div className={`notice ${message.kind}`} role={message.kind === "error" ? "alert" : "status"}>{message.text}</div>}
      <p className="small muted">
        Sent {data.counts.sent ?? 0} · waiting {data.counts.pending ?? 0} · failed {data.counts.failed ?? 0}. Emails
        are retried for about six hours before they’re marked failed.
      </p>
      <div className="field" style={{ maxWidth: "16rem" }}>
        <label htmlFor="email-filter">Show</label>
        <select id="email-filter" value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="">Latest 100</option>
          <option value="failed">Failed</option>
          <option value="pending">Waiting to send</option>
          <option value="sent">Sent</option>
        </select>
      </div>
      {data.messages.length === 0 ? (
        <p className="muted">No emails to show.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">To</th>
                <th scope="col">Email</th>
                <th scope="col">Queued</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {data.messages.map((m) => (
                <tr key={m.id}>
                  <th scope="row">{m.to}</th>
                  <td>{EMAIL_KIND[m.kind] ?? m.kind}</td>
                  <td>{formatDateTime(m.created_at)}</td>
                  <td>
                    <DeliveryStatus delivery={m} />
                    {m.status === "failed" && m.last_error && <div className="small muted">{m.last_error}</div>}
                    {m.can_retry && (
                      <button
                        type="button"
                        className="link"
                        onClick={async () => {
                          try {
                            await api(`/outbox/${m.id}/retry`, { method: "POST" });
                            setMessage({ kind: "success", text: `Trying the email to ${m.to} again.` });
                            await load();
                          } catch (err) {
                            setMessage({ kind: "error", text: errorMessage(err) });
                          }
                        }}
                      >
                        Try again
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}


type SchoolProfile = {
  name: string;
  tagline: string | null;
  address: string | null;
  phone: string | null;
  email: string | null;
  motto: string | null;
  has_logo: boolean;
  logo_version: string | null;
};

function readAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
    reader.onerror = () => reject(new Error("That file couldn't be read. Choose it again."));
    reader.readAsDataURL(file);
  });
}

function SchoolDetails({ canEdit }: { canEdit: boolean }) {
  const [school, setSchool] = useState<SchoolProfile | null>(null);
  const [message, setMessage] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<SchoolProfile>("/school")
      .then(setSchool)
      .catch((err) => setMessage({ kind: "error", text: errorMessage(err) }));
  }, []);

  async function save(event: React.FormEvent<HTMLFormElement>) {
    const values = formValues(event);
    setBusy(true);
    setMessage(null);
    try {
      setSchool(await api<SchoolProfile>("/school", { method: "PUT", body: values }));
      setMessage({ kind: "success", text: "Saved. Reports approved from now on show these details." });
    } catch (err) {
      setMessage({ kind: "error", text: describeError(err) });
    } finally {
      setBusy(false);
    }
  }

  async function uploadLogo(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    setMessage(null);
    try {
      const data_base64 = await readAsBase64(file);
      setSchool(await api<SchoolProfile>("/school/logo", { method: "PUT", body: { data_base64 } }));
      setMessage({ kind: "success", text: "Logo updated." });
    } catch (err) {
      setMessage({ kind: "error", text: describeError(err) });
    } finally {
      setBusy(false);
    }
  }

  if (!school) return message ? <div className="notice error" role="alert">{message.text}</div> : <p role="status">Loading…</p>;
  const field = (name: keyof SchoolProfile, label: string, hint?: string, max = 300) => (
    <div className="field">
      <label htmlFor={`school-${name}`}>
        {label}
        {hint && <span className="hint"> {hint}</span>}
      </label>
      <input
        id={`school-${name}`}
        name={name}
        defaultValue={(school[name] as string | null) ?? ""}
        maxLength={max}
        required={name === "name"}
        disabled={!canEdit}
      />
    </div>
  );
  return (
    <div className="stack">
      <p className="small muted">These appear at the top of every report card and in emails to families.</p>
      {message && <div className={`notice ${message.kind}`} role={message.kind === "error" ? "alert" : "status"}>{message.text}</div>}
      <div className="row" style={{ alignItems: "center" }}>
        {school.has_logo ? (
          <img src={`/api/v1/school/logo?v=${school.logo_version}`} alt={`${school.name} logo`} width={96} height={96} className="report-logo" />
        ) : (
          <span className="muted small">No logo yet.</span>
        )}
        {canEdit && (
          <div className="field">
            <label htmlFor="school-logo">
              {school.has_logo ? "Replace logo" : "Add logo"} <span className="hint">PNG or JPEG, under 2 MB</span>
            </label>
            <input
              id="school-logo"
              type="file"
              accept="image/png,image/jpeg"
              disabled={busy}
              onChange={(e) => uploadLogo(e.currentTarget.files?.[0])}
            />
          </div>
        )}
        {canEdit && school.has_logo && (
          <button
            type="button"
            className="link"
            disabled={busy}
            onClick={async () => {
              if (!window.confirm("Remove the school logo from reports?")) return;
              try {
                setSchool(await api<SchoolProfile>("/school/logo", { method: "DELETE" }));
                setMessage({ kind: "success", text: "Logo removed." });
              } catch (err) {
                setMessage({ kind: "error", text: errorMessage(err) });
              }
            }}
          >
            Remove logo
          </button>
        )}
      </div>
      <form className="stack" onSubmit={save}>
        {field("name", "School name", undefined, 200)}
        {field("tagline", "Description", "for example “Daycare, Playgroup, Nursery & Primary School”", 200)}
        {field("address", "Address")}
        {field("phone", "Phone numbers", undefined, 100)}
        {field("email", "Contact email", undefined, 320)}
        {field("motto", "Motto")}
        {canEdit ? (
          <button type="submit" className="secondary" disabled={busy}>Save school details</button>
        ) : (
          <p className="small muted">Only an administrator can change these.</p>
        )}
      </form>
    </div>
  );
}
