"""End-to-end API journeys and access rules on a real PostgreSQL database."""
from __future__ import annotations

import pytest

from gisl_api.cli import create_school
from gisl_api.main import app
from tests.conftest import Browser

PASSWORD = "correct horse battery"


def accept(token: str, password: str = PASSWORD) -> Browser:
    browser = Browser(app)
    browser.ok("post", f"/invitations/{token}/accept", {"password": password})
    return browser


def invite_staff(admin: Browser, email: str, name: str, role: str) -> Browser:
    token = admin.ok("post", "/staff/invitations", {"email": email, "full_name": name, "role": role})["token"]
    return accept(token)


ROSTER = """admission_number,first_name,last_name,other_names,class
GISL/001,Ada,Okafor,,Primary 4A
GISL/002,Bola,Adeyemi,"Grace, Titi",Primary 4A
GISL/003,Chidi,Eze,,Primary 4A
GISL/004,David,Musa,,Primary 4A
GISL/005,Efe,Bello,,Primary 5A
"""


@pytest.fixture
def school(database):
    """GISL with one term, two classes, two subjects, staff and a roster."""
    admin = accept(create_school("GISL Schools", "gisl", "admin@gisl.test", "Mrs Admin"))
    year = admin.ok("post", "/years", {"name": "2026/2027", "starts_on": "2026-09-07", "ends_on": "2027-07-23"})["id"]
    term = admin.ok("post", "/terms", {"academic_year_id": year, "number": 1, "make_current": True})["id"]
    p4 = admin.ok("post", "/classes", {"name": "Primary 4A", "level_order": 40})["id"]
    p5 = admin.ok("post", "/classes", {"name": "Primary 5A", "level_order": 50})["id"]
    maths = admin.ok("post", "/subjects", {"name": "Mathematics", "display_order": 1})["id"]
    english = admin.ok("post", "/subjects", {"name": "English", "display_order": 2})["id"]

    preview = admin.ok("post", "/roster/import/preview", {"academic_year_id": year, "csv": ROSTER})
    assert preview["summary"] == {"total": 5, "valid": 5, "rejected": 0}
    assert preview["rows"][1]["other_names"] == "Grace, Titi"
    admin.ok("post", "/roster/import/apply", {"academic_year_id": year, "csv": ROSTER})

    teacher = invite_staff(admin, "teacher@gisl.test", "Mr Teacher", "teacher")
    other_teacher = invite_staff(admin, "other@gisl.test", "Ms Other", "teacher")
    head = invite_staff(admin, "head@gisl.test", "Dr Head", "approver")
    staff = {s["email"]: s["id"] for s in admin.ok("get", "/setup")["staff"]}
    admin.ok("post", "/assignments", {"term_id": term, "class_group_id": p4, "user_id": staff["teacher@gisl.test"], "is_class_teacher": True})
    admin.ok("post", "/assignments", {"term_id": term, "class_group_id": p5, "user_id": staff["other@gisl.test"]})
    admin.ok("post", "/marksheets", {"term_id": term, "class_group_id": p4, "subject_ids": [maths, english]})
    admin.ok("post", "/marksheets", {"term_id": term, "class_group_id": p5, "subject_ids": [maths]})

    pupils = {p["admission_number"]: p["id"] for p in admin.ok("get", f"/pupils?term_id={term}&class_group_id={p4}")}
    sheets = {
        (s["class_group"]["name"], s["subject"]["name"]): s["id"]
        for s in admin.ok("get", "/marksheets")["marksheets"]
    }
    return {
        "admin": admin,
        "teacher": teacher,
        "other_teacher": other_teacher,
        "head": head,
        "year": year,
        "term": term,
        "p4": p4,
        "p5": p5,
        "pupils": pupils,
        "maths": sheets[("Primary 4A", "Mathematics")],
        "english": sheets[("Primary 4A", "English")],
        "p5_maths": sheets[("Primary 5A", "Mathematics")],
    }


def fill(teacher: Browser, sheet_id: str, rows: dict[str, tuple], pupils: dict[str, str]) -> int:
    version = teacher.ok("get", f"/marksheets/{sheet_id}")["version"]
    payload = []
    for admission, value in rows.items():
        if isinstance(value, str):
            payload.append({"pupil_id": pupils[admission], "status": value})
        else:
            payload.append({"pupil_id": pupils[admission], "status": "entered", "components": {"ca": value[0], "exam": value[1]}})
    return teacher.ok("put", f"/marksheets/{sheet_id}/scores", {"version": version, "rows": payload})["version"]


def submit(teacher: Browser, sheet_id: str) -> None:
    version = teacher.ok("get", f"/marksheets/{sheet_id}")["version"]
    teacher.ok("post", f"/marksheets/{sheet_id}/submit", {"version": version})


def complete_class(s):
    fill(s["teacher"], s["maths"], {"GISL/001": (35, 50), "GISL/002": (30, 45), "GISL/003": (0, 0), "GISL/004": "absent"}, s["pupils"])
    fill(s["teacher"], s["english"], {"GISL/001": (30, 40), "GISL/002": (30, 40), "GISL/003": (20, 25), "GISL/004": "exempt"}, s["pupils"])
    submit(s["teacher"], s["maths"])
    submit(s["teacher"], s["english"])


# Sign-in and sessions ------------------------------------------------------


def test_sign_in_sign_out_and_throttle(school):
    browser = Browser(app)
    assert browser.get("/auth/me").status_code == 401
    bad = browser.post("/auth/login", {"email": "teacher@gisl.test", "password": "wrong password"})
    assert bad.status_code == 401
    assert bad.json() == {"message": "Check your email and password and try again."}
    me = browser.ok("post", "/auth/login", {"email": "TEACHER@gisl.test ", "password": PASSWORD})
    assert me["roles"] == ["teacher"]
    browser.ok("post", "/auth/logout")
    assert browser.get("/auth/me").status_code == 401

    for _ in range(5):
        browser.post("/auth/login", {"email": "head@gisl.test", "password": "nope nope nope"})
    assert browser.post("/auth/login", {"email": "head@gisl.test", "password": PASSWORD}).status_code == 429


def test_state_changes_need_the_csrf_token(school):
    teacher = school["teacher"]
    response = teacher.client.put(
        f"/v1/marksheets/{school['maths']}/scores", json={"version": 1, "rows": []}
    )
    assert response.status_code == 403


def test_invitation_is_single_use(school):
    token = school["admin"].ok("post", "/staff/invitations", {"email": "new@gisl.test", "full_name": "New", "role": "teacher"})["token"]
    accept(token)
    assert Browser(app).post(f"/invitations/{token}/accept", {"password": PASSWORD}).status_code == 404


def test_password_change_revokes_other_sessions(school):
    second = Browser(app)
    second.ok("post", "/auth/login", {"email": "teacher@gisl.test", "password": PASSWORD})
    school["teacher"].ok("post", "/auth/password", {"current_password": PASSWORD, "new_password": "a brand new passphrase"})
    assert second.get("/auth/me").status_code == 401
    assert school["teacher"].get("/auth/me").status_code == 200


# Marksheet access and saving -----------------------------------------------


def test_teacher_sees_only_assigned_marksheets(school):
    listed = school["teacher"].ok("get", "/marksheets")["marksheets"]
    assert {m["class_group"]["name"] for m in listed} == {"Primary 4A"}
    assert school["teacher"].get(f"/marksheets/{school['p5_maths']}").status_code == 403
    assert school["teacher"].get("/setup").status_code == 403
    assert school["teacher"].get("/results").status_code == 403


def test_unassigned_teacher_sees_nothing(school):
    newcomer = invite_staff(school["admin"], "new@gisl.test", "New Teacher", "teacher")
    assert newcomer.ok("get", "/marksheets")["marksheets"] == []
    assert newcomer.get(f"/marksheets/{school['maths']}").status_code == 403


def test_invalid_rows_are_reported_and_nothing_is_saved(school):
    teacher, pupils = school["teacher"], school["pupils"]
    sheet = teacher.ok("get", f"/marksheets/{school['maths']}")
    response = teacher.put(
        f"/marksheets/{school['maths']}/scores",
        {
            "version": sheet["version"],
            "rows": [
                {"pupil_id": pupils["GISL/001"], "status": "entered", "components": {"ca": "30", "exam": "50"}},
                {"pupil_id": pupils["GISL/002"], "status": "entered", "components": {"ca": "30", "exam": "61"}},
            ],
        },
    )
    assert response.status_code == 422
    assert response.json()["errors"] == [{"pupil_id": pupils["GISL/002"], "message": "Enter an exam score from 0 to 60."}]
    rows = teacher.ok("get", f"/marksheets/{school['maths']}")["rows"]
    assert all(r["status"] is None for r in rows)


def test_concurrent_edit_is_detected(school):
    teacher, pupils = school["teacher"], school["pupils"]
    version = teacher.ok("get", f"/marksheets/{school['maths']}")["version"]
    row = {"pupil_id": pupils["GISL/001"], "status": "entered", "components": {"ca": 10, "exam": 10}}
    teacher.ok("put", f"/marksheets/{school['maths']}/scores", {"version": version, "rows": [row]})
    stale = teacher.put(f"/marksheets/{school['maths']}/scores", {"version": version, "rows": [row]})
    assert stale.status_code == 409
    assert stale.json()["current_version"] == version + 1


def test_retrying_the_same_save_does_not_duplicate(school):
    teacher, pupils = school["teacher"], school["pupils"]
    version = fill(teacher, school["maths"], {"GISL/001": (10, 20)}, pupils)
    again = teacher.ok("put", f"/marksheets/{school['maths']}/scores", {
        "version": version,
        "rows": [{"pupil_id": pupils["GISL/001"], "status": "entered", "components": {"ca": "10", "exam": "20"}}],
    })
    assert again == {"version": version, "changed": 0, "saved_at": again["saved_at"]}


def test_submit_requires_every_pupil(school):
    teacher = school["teacher"]
    fill(teacher, school["maths"], {"GISL/001": (10, 20)}, school["pupils"])
    version = teacher.ok("get", f"/marksheets/{school['maths']}")["version"]
    response = teacher.post(f"/marksheets/{school['maths']}/submit", {"version": version})
    assert response.status_code == 422
    assert response.json()["message"] == "Enter a score or choose a status for 3 pupils before submitting."


def test_score_import_preview_and_apply(school):
    teacher = school["teacher"]
    csv_text = (
        "Admission Number,CA,Exam,Status\n"
        "GISL/001,35,50,\n"
        "GISL/002,30,70,\n"
        "GISL/003,,,absent\n"
        "GISL/999,10,10,\n"
        "GISL/001,1,1,\n"
        "GISL/004,0,0,\n"
    )
    preview = teacher.ok("post", f"/marksheets/{school['maths']}/import/preview", {"csv": csv_text})
    assert preview["summary"] == {"total": 6, "valid": 3, "rejected": 3}
    errors = {r["line"]: r["error"] for r in preview["rows"] if r["error"]}
    assert errors == {
        3: "Enter an exam score from 0 to 60.",
        5: "No pupil with this admission number is in the class for this term.",
        6: "Duplicate row for this pupil; first used on line 2.",
    }
    version = teacher.ok("get", f"/marksheets/{school['maths']}")["version"]
    applied = teacher.ok("post", f"/marksheets/{school['maths']}/import/apply", {"csv": csv_text, "version": version})
    assert applied["changed"] == 3
    rows = {r["pupil"]["admission_number"]: r for r in teacher.ok("get", f"/marksheets/{school['maths']}")["rows"]}
    assert rows["GISL/004"]["components"] == {"ca": "0.0", "exam": "0.0"}  # an intentional zero
    assert rows["GISL/003"]["status"] == "absent"
    assert rows["GISL/002"]["status"] is None


# Review, approval and release ----------------------------------------------


def test_full_release_journey(school):
    teacher, head, admin, pupils = school["teacher"], school["head"], school["admin"], school["pupils"]
    term, p4 = school["term"], school["p4"]

    # A guardian is linked before release and sees nothing yet.
    token = admin.ok("post", f"/pupils/{pupils['GISL/001']}/guardian-invitations", {"email": "parent@home.test", "full_name": "Mrs Okafor"})["token"]
    parent = accept(token)
    children = parent.ok("get", "/family/children")["children"]
    assert len(children) == 1 and children[0]["latest"] is None
    assert parent.get(f"/family/children/{pupils['GISL/001']}/reports/{term}").status_code == 404

    complete_class(school)
    assert teacher.ok("get", f"/marksheets/{school['maths']}")["can_edit"] is False

    # Drafts and submissions stay invisible to the guardian.
    assert parent.get(f"/family/children/{pupils['GISL/001']}/reports/{term}").status_code == 404

    # Head returns English with a reason; the teacher corrects and resubmits.
    head.ok("post", f"/marksheets/{school['english']}/return", {"reason": "Check Bola's exam mark."})
    review = head.ok("get", f"/results/{p4}/review?term_id={term}")
    assert review["can_approve"] is False
    assert any(b["kind"] == "not_submitted" for b in review["blockers"])
    returned = teacher.ok("get", f"/marksheets/{school['english']}")
    assert (returned["status"], returned["return_reason"], returned["can_edit"]) == ("returned", "Check Bola's exam mark.", True)
    fill(teacher, school["english"], {"GISL/002": (30, 50)}, pupils)
    submit(teacher, school["english"])

    # Comments for the report.
    teacher.ok("put", "/comments", {"term_id": term, "class_group_id": p4, "rows": [{"pupil_id": pupils["GISL/001"], "class_teacher_comment": "A careful worker."}]})
    assert teacher.put("/comments", {"term_id": term, "class_group_id": p4, "rows": [{"pupil_id": pupils["GISL/001"], "head_comment": "x"}]}).status_code == 403
    head.ok("put", "/comments", {"term_id": term, "class_group_id": p4, "rows": [{"pupil_id": pupils["GISL/001"], "head_comment": "Well done."}]})

    # Only an approver can approve; coordinators and teachers can't.
    assert teacher.post(f"/results/{p4}/approve", {"term_id": term}).status_code == 403
    release = head.ok("post", f"/results/{p4}/approve", {"term_id": term})
    assert (release["revision"], release["status"], release["report_count"]) == (1, "approved", 4)

    # Approved but unreleased: still invisible to the guardian.
    assert parent.get(f"/family/children/{pupils['GISL/001']}/reports/{term}").status_code == 404
    overview = head.ok("get", "/results")
    p4_row = next(c for c in overview["classes"] if c["class_group"]["id"] == p4)
    assert p4_row["stage"] == "approved"

    # The release count must match what the approver confirmed.
    assert head.post(f"/releases/{release['id']}/publish", {"expected_reports": 3}).status_code == 409
    published = head.ok("post", f"/releases/{release['id']}/publish", {"expected_reports": 4})
    assert published["pupils_with_guardian"] == 1
    assert len(published["pupils_needing_print"]) == 3

    # The guardian now sees exactly the approved snapshot.
    view = parent.ok("get", f"/family/children/{pupils['GISL/001']}/reports/{term}")
    report = view["report"]
    assert report["pupil"]["name"] == "Okafor Ada"
    maths = report["subjects"][0]
    assert (maths["subject"], maths["total"], maths["grade"], maths["position"]) == ("Mathematics", "85.0", "A", "1st")
    assert report["summary"]["average"] == "77.5"
    assert report["summary"]["position"] == "1st"
    assert report["comments"] == {"class_teacher": "A careful worker.", "head": "Well done."}
    assert view["acknowledged_at"] is None
    ack = parent.ok("post", f"/family/reports/{view['report_id']}/acknowledge")
    assert parent.ok("post", f"/family/reports/{view['report_id']}/acknowledge") == ack

    # Staff preview and the released snapshot agree.
    preview = head.ok("get", f"/reports/preview?term_id={term}&pupil_id={pupils['GISL/001']}")
    assert preview["report"]["subjects"] == report["subjects"]
    assert preview["report"]["summary"] == report["summary"]

    # The guardian can't see other pupils.
    assert parent.get(f"/family/children/{pupils['GISL/002']}/reports/{term}").status_code == 404
    batch = head.ok("get", f"/releases/{release['id']}/reports")["reports"]
    other_report = next(r for r in batch if r["report"]["pupil"]["admission_number"] == "GISL/002")
    assert parent.post(f"/family/reports/{other_report['id']}/acknowledge").status_code == 404
    assert parent.get("/marksheets").status_code == 403
    assert parent.get(f"/releases/{release['id']}/reports").status_code == 403

    # CSV export of the approved class.
    export = head.get(f"/releases/{release['id']}/export.csv")
    assert export.status_code == 200 and "GISL/003" in export.text and "ABS" in export.text

    # Correction: reopen, fix, re-approve with a reason, re-release.
    assert head.post(f"/marksheets/{school['maths']}/return", {"reason": "late"}).status_code == 409
    head.ok("post", f"/results/{p4}/corrections", {"term_id": term, "marksheet_ids": [school["maths"]], "reason": "Ada's CA was mis-keyed."})
    fill(teacher, school["maths"], {"GISL/001": (38, 50)}, pupils)
    submit(teacher, school["maths"])
    assert head.post(f"/results/{p4}/approve", {"term_id": term}).status_code == 422  # reason needed
    second = head.ok("post", f"/results/{p4}/approve", {"term_id": term, "correction_reason": "Ada's CA was mis-keyed."})
    assert second["revision"] == 2 and second["supersedes_id"] == release["id"]

    # Until the correction is released the guardian keeps the original.
    assert parent.ok("get", f"/family/children/{pupils['GISL/001']}/reports/{term}")["report"]["subjects"][0]["total"] == "85.0"
    head.ok("post", f"/releases/{second['id']}/publish", {"expected_reports": 4})
    corrected = parent.ok("get", f"/family/children/{pupils['GISL/001']}/reports/{term}")
    assert corrected["report"]["subjects"][0]["total"] == "88.0"
    assert corrected["release"] == {"revision": 2, "published_at": corrected["release"]["published_at"], "is_correction": True}
    assert corrected["acknowledged_at"] is None

    # Staff keep both revisions.
    history = head.ok("get", f"/pupils/{pupils['GISL/001']}/history")["reports"]
    assert [(h["release"]["revision"], h["release"]["status"]) for h in history] == [(2, "published"), (1, "superseded")]
    assert history[1]["summary"]["average"] == "77.5"

    # Revoking the guardian link removes access immediately.
    link = head.ok("get", f"/pupils/{pupils['GISL/001']}/guardians")["guardians"][0]["link_id"]
    head.ok("post", f"/guardian-links/{link}/revoke")
    assert parent.get(f"/family/children/{pupils['GISL/001']}/reports/{term}").status_code == 401


def test_withdrawing_an_approved_set_returns_it_to_review(school):
    complete_class(school)
    head, p4, term = school["head"], school["p4"], school["term"]
    release = head.ok("post", f"/results/{p4}/approve", {"term_id": term})
    head.ok("post", f"/releases/{release['id']}/withdraw", {"reason": "Wrong class teacher comment."})
    review = head.ok("get", f"/results/{p4}/review?term_id={term}")
    assert review["can_approve"] is True
    assert {m["status"] for m in review["marksheets"]} == {"submitted"}
    again = head.ok("post", f"/results/{p4}/approve", {"term_id": term})
    assert again["revision"] == 2 and again["supersedes_id"] is None


def test_guardian_with_two_children_and_existing_account(school):
    admin, pupils = school["admin"], school["pupils"]
    first = admin.ok("post", f"/pupils/{pupils['GISL/001']}/guardian-invitations", {"email": "parent@home.test", "full_name": "Mr Okafor"})["token"]
    parent = accept(first)
    second = admin.ok("post", f"/pupils/{pupils['GISL/002']}/guardian-invitations", {"email": "parent@home.test", "full_name": "Mr Okafor"})["token"]
    # An existing account must prove it's theirs.
    assert Browser(app).post(f"/invitations/{second}/accept", {"password": "not my password"}).status_code == 422
    accept(second)
    names = [c["pupil"]["name"] for c in parent.ok("get", "/family/children")["children"]]
    assert names == ["Ada Okafor", "Bola Adeyemi"]


# Isolation between schools -------------------------------------------------


def test_another_school_cannot_reach_these_records(school):
    other_admin = accept(create_school("Other School", "other", "admin@other.test", "Other Admin"))
    assert other_admin.get(f"/marksheets/{school['maths']}").status_code == 404
    assert other_admin.get(f"/pupils/{school['pupils']['GISL/001']}/history").status_code == 404
    assert other_admin.get(f"/pupils?term_id={school['term']}&class_group_id={school['p4']}").status_code == 404
    assert other_admin.ok("get", "/marksheets") == {"term": None, "marksheets": []}
    assert other_admin.ok("get", "/setup")["classes"] == []


# Policy versions -----------------------------------------------------------


def test_policy_versions_and_adoption(school):
    admin, head = school["admin"], school["head"]
    policy = admin.ok("get", "/policy")
    assert policy["version"] == 1
    new = {**policy, "components": [{"key": "ca", "label": "CA", "max": 30}, {"key": "exam", "label": "Exam", "max": 70}]}
    for key in ("id", "version", "created_at"):
        new.pop(key)
    assert school["teacher"].post("/policy", new).status_code == 403
    published = head.ok("post", "/policy", new)
    assert published["version"] == 2
    bad = head.post("/policy", {**new, "bands": [{"grade": "A", "min": 50, "remark": "x"}]})
    assert bad.status_code == 422 and "One grade band must start at 0." in bad.json()["errors"]

    fill(school["teacher"], school["maths"], {"GISL/001": (35, 50)}, school["pupils"])
    blocked = admin.post(f"/marksheets/{school['maths']}/adopt-policy")
    assert blocked.status_code == 422  # CA 35 is above the new maximum of 30
    assert admin.ok("post", f"/marksheets/{school['english']}/adopt-policy")["status"] == "updated"


# Promotion -----------------------------------------------------------------


def test_promotion_preview_execute_once_and_history_stays(school):
    admin, head, pupils = school["admin"], school["head"], school["pupils"]
    complete_class(school)
    release = head.ok("post", f"/results/{school['p4']}/approve", {"term_id": school["term"]})
    head.ok("post", f"/releases/{release['id']}/publish", {"expected_reports": 4})

    next_year = admin.ok("post", "/years", {"name": "2027/2028", "starts_on": "2027-09-06", "ends_on": "2028-07-21"})["id"]
    body = {
        "from_year_id": school["year"],
        "to_year_id": next_year,
        "class_mapping": {school["p4"]: school["p5"]},
        "overrides": {pupils["GISL/004"]: "repeat"},
    }
    preview = admin.ok("post", "/promotion/preview", body)
    assert preview["errors"] == 1  # Primary 5A has no destination yet
    body["class_mapping"][school["p5"]] = "graduate"
    preview = admin.ok("post", "/promotion/preview", body)
    assert preview["counts"] == {"promote": 3, "repeat": 1, "graduate": 1}
    assert head.post("/promotion/execute", body).status_code == 403
    admin.ok("post", "/promotion/execute", body)
    assert admin.post("/promotion/execute", body).status_code == 409

    history = head.ok("get", f"/pupils/{pupils['GISL/001']}/history")
    assert [e["class_group"] for e in history["enrollments"]] == ["Primary 5A", "Primary 4A"]
    # The released report keeps its original class and cohort.
    report = history["reports"][0]
    assert report["class_group"]["name"] == "Primary 4A" and report["summary"]["cohort_size"] == 4
