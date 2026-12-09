"""Shared journey helpers: a school with a term, roster, staff and marksheets."""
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
