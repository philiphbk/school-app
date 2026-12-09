"""Daily registers, access, and attendance on approved reports."""
from __future__ import annotations

from datetime import date, timedelta

from gisl_api.routes import attendance as attendance_module
from tests.journey import complete_class


def register(browser, s, day: date, statuses: dict[str, str], status=200):
    marks = [{"pupil_id": s["pupils"][adm], "status": st} for adm, st in statuses.items()]
    response = browser.put(f"/attendance/{s['p4']}/registers/{day.isoformat()}", {"term_id": s["term"], "marks": marks})
    assert response.status_code == status, response.text
    return response.json()


ALL_PRESENT = {"GISL/001": "present", "GISL/002": "present", "GISL/003": "present", "GISL/004": "present"}


def test_class_teacher_takes_register_and_totals(school, monkeypatch):
    monkeypatch.setattr(attendance_module, "school_today", lambda: date(2026, 10, 9))
    teacher, other, head, admin = school["teacher"], school["other_teacher"], school["head"], school["admin"]

    overview = teacher.ok("get", "/attendance")
    assert [c["name"] for c in overview["classes"]] == ["Primary 4A"]
    assert overview["classes"][0]["can_take"] is True
    # Not their class: can't read or take it.
    assert other.ok("get", "/attendance")["classes"] == []
    assert other.get(f"/attendance/{school['p4']}/registers/2026-10-05").status_code == 403
    register(other, school, date(2026, 10, 5), ALL_PRESENT, status=403)
    # Approvers can read but not take.
    assert head.get(f"/attendance/{school['p4']}/registers/2026-10-05").status_code == 200
    register(head, school, date(2026, 10, 5), ALL_PRESENT, status=403)

    # Every pupil must be marked, with a known status, on a past or current day.
    register(teacher, school, date(2026, 10, 5), {"GISL/001": "present"}, status=422)
    register(teacher, school, date(2026, 10, 5), {**ALL_PRESENT, "GISL/004": "asleep"}, status=422)
    register(teacher, school, date(2026, 10, 10), ALL_PRESENT, status=422)  # tomorrow

    register(teacher, school, date(2026, 10, 5), ALL_PRESENT)
    register(teacher, school, date(2026, 10, 6), {**ALL_PRESENT, "GISL/002": "absent", "GISL/003": "late"})
    saved = register(teacher, school, date(2026, 10, 7), {**ALL_PRESENT, "GISL/002": "excused"})
    assert saved["corrected"] is False
    # Taking it again corrects it.
    corrected = register(teacher, school, date(2026, 10, 7), {**ALL_PRESENT, "GISL/002": "absent"})
    assert corrected["corrected"] is True and corrected["counts"]["absent"] == 1

    day = teacher.ok("get", f"/attendance/{school['p4']}/registers/2026-10-06")
    assert day["taken"]["by"] == "Mr Teacher"
    assert {p["admission_number"]: p["mark"] for p in day["pupils"]}["GISL/003"] == "late"

    summary = teacher.ok("get", f"/attendance/{school['p4']}/summary")
    assert summary["registers"] == ["2026-10-05", "2026-10-06", "2026-10-07"]
    by = {p["admission_number"]: p for p in summary["pupils"]}
    assert (by["GISL/002"]["days_present"], by["GISL/002"]["days_absent"], by["GISL/002"]["percent"]) == (1, 2, 33)
    assert (by["GISL/003"]["days_present"], by["GISL/003"]["late"]) == (3, 1)

    # Only admins and coordinators delete a register taken by mistake.
    assert teacher.delete(f"/attendance/{school['p4']}/registers/2026-10-07").status_code == 403
    assert admin.delete(f"/attendance/{school['p4']}/registers/2026-10-07").status_code == 200
    assert len(teacher.ok("get", f"/attendance/{school['p4']}/summary")["registers"]) == 2


def test_term_dates_limit_registers_and_show_on_report(school, monkeypatch):
    monkeypatch.setattr(attendance_module, "school_today", lambda: date(2026, 12, 9))
    admin, teacher, head = school["admin"], school["teacher"], school["head"]
    assert admin.put(
        f"/terms/{school['term']}/dates", {"starts_on": "2026-09-14", "ends_on": "2026-09-01"}
    ).status_code == 422
    dates = admin.ok(
        "put",
        f"/terms/{school['term']}/dates",
        {"starts_on": "2026-09-14", "ends_on": "2026-12-11", "next_term_begins": "2027-01-11"},
    )
    assert dates["next_term_begins"] == "2027-01-11"
    register(teacher, school, date(2026, 9, 11), ALL_PRESENT, status=422)  # before term

    start = date(2026, 9, 14)
    for offset in range(5):
        statuses = dict(ALL_PRESENT)
        if offset < 2:
            statuses["GISL/004"] = "absent"
        register(teacher, school, start + timedelta(days=offset), statuses)

    complete_class(school)
    release = head.ok("post", f"/results/{school['p4']}/approve", {"term_id": school["term"]})
    reports = {r["report"]["pupil"]["admission_number"]: r["report"] for r in head.ok("get", f"/releases/{release['id']}/reports")["reports"]}
    assert reports["GISL/004"]["attendance"]["days_open"] == 5
    assert reports["GISL/004"]["attendance"]["days_present"] == 3
    assert reports["GISL/001"]["attendance"]["days_present"] == 5
    assert reports["GISL/001"]["term"]["next_term_begins"] == "2027-01-11"

    # Frozen: a later register doesn't change the approved report.
    register(teacher, school, date(2026, 9, 21), ALL_PRESENT)
    again = head.ok("get", f"/releases/{release['id']}/reports")["reports"]
    assert {r["report"]["pupil"]["admission_number"]: r["report"]["attendance"]["days_open"] for r in again}["GISL/001"] == 5

    pdf = head.get(f"/releases/{release['id']}/pdf")
    assert pdf.status_code == 200
