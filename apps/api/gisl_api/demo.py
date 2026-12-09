"""Synthetic demo school for local development and staging.

Every name and mark here is invented. Never run this against a database
that holds real pupil records.
"""
from __future__ import annotations

import random
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import select

from gisl_api.common import current_policy_row
from gisl_api.db import get_db
from gisl_api.models import (
    AcademicYear,
    ClassGroup,
    Enrollment,
    GuardianPupilLink,
    Marksheet,
    Pupil,
    School,
    SchoolMembership,
    Score,
    Subject,
    TeacherAssignment,
    Term,
    User,
)
from gisl_api.school_profile import normalize_logo
from gisl_api.security import hash_password, now

FIRST = ["Ada", "Bola", "Chidi", "David", "Efe", "Funke", "Gbenga", "Halima", "Ifeoma", "Jide", "Kemi", "Lanre",
         "Musa", "Ngozi", "Obi", "Pelumi", "Rukayat", "Seun", "Tobi", "Uche", "Yetunde", "Zainab"]
LAST = ["Okafor", "Adeyemi", "Eze", "Bello", "Ibrahim", "Okonkwo", "Balogun", "Nwosu", "Abubakar", "Ogunleye"]
SUBJECTS = ["English Language", "Mathematics", "Basic Science", "Social Studies", "Verbal Reasoning", "Quantitative Reasoning"]
STAFF = [
    ("admin@demo.gisl.test", "Mrs Demo Administrator", ["admin"]),
    ("head@demo.gisl.test", "Dr Demo Headteacher", ["approver"]),
    ("results@demo.gisl.test", "Mr Demo Coordinator", ["coordinator"]),
    ("teacher4@demo.gisl.test", "Ms Demo Teacher (P4)", ["teacher"]),
    ("teacher5@demo.gisl.test", "Mr Demo Teacher (P5)", ["teacher"]),
    ("bursar@demo.gisl.test", "Mrs Demo Bursar", ["bursar"]),
    ("parent@demo.gisl.test", "Mrs Demo Parent", ["guardian"]),
]


LOGO = Path(__file__).resolve().parent / "assets" / "logo.png"
GISL_DETAILS = {
    "tagline": "Daycare, Playgroup, Nursery & Primary School",
    "address": "3 Oludemi Adeniba Street, Alarere, off Temidire Market, Ibadan",
    "phone": "08033299074, 09151404619",
    "motto": "Train up a child in the way he should go, and when he is old he will not depart from it (Proverbs 22:6)",
}


def seed(password: str) -> None:
    rng = random.Random(2026)
    session_iter = get_db()
    db = next(session_iter)
    try:
        if db.scalar(select(School.id).where(School.slug == "demo")):
            print("The demo school already exists.", file=sys.stderr)
            raise SystemExit(1)
        school = School(name="GISL Demo School", slug="demo", **GISL_DETAILS)
        school.logo_png = normalize_logo(LOGO.read_bytes())
        school.logo_updated_at = now()
        db.add(school)
        db.flush()
        policy = current_policy_row(db, school.id)

        users = {}
        for email, name, roles in STAFF:
            user = db.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(email=email, full_name=name, password_hash=hash_password(password))
                db.add(user)
                db.flush()
            users[email] = user
            for role in roles:
                db.add(SchoolMembership(school_id=school.id, user_id=user.id, role=role))

        year = AcademicYear(school_id=school.id, name="2026/2027", starts_on=date(2026, 9, 7), ends_on=date(2027, 7, 23))
        db.add(year)
        db.add(AcademicYear(school_id=school.id, name="2027/2028", starts_on=date(2027, 9, 6), ends_on=date(2028, 7, 21)))
        db.flush()
        term = Term(school_id=school.id, academic_year_id=year.id, number=1, name="First term", is_current=True)
        db.add(term)
        db.flush()

        subjects = []
        for i, name in enumerate(SUBJECTS, start=1):
            subject = Subject(school_id=school.id, name=name, display_order=i)
            db.add(subject)
            subjects.append(subject)
        classes = []
        for level, name in ((40, "Primary 4A"), (50, "Primary 5A"), (60, "Primary 6A")):
            group = ClassGroup(school_id=school.id, name=name, level_order=level)
            db.add(group)
            classes.append(group)
        db.flush()

        teacher_for = {
            classes[0].id: users["teacher4@demo.gisl.test"],
            classes[1].id: users["teacher5@demo.gisl.test"],
            classes[2].id: users["teacher5@demo.gisl.test"],
        }
        number = 0
        for group in classes:
            db.add(TeacherAssignment(
                school_id=school.id, term_id=term.id, class_group_id=group.id,
                user_id=teacher_for[group.id].id, is_class_teacher=True,
            ))
            pupils = []
            for _ in range(12):
                number += 1
                pupil = Pupil(
                    school_id=school.id,
                    admission_number=f"DEMO/{number:03d}",
                    first_name=rng.choice(FIRST),
                    last_name=rng.choice(LAST),
                )
                db.add(pupil)
                pupils.append(pupil)
            db.flush()
            for pupil in pupils:
                db.add(Enrollment(school_id=school.id, pupil_id=pupil.id, academic_year_id=year.id, class_group_id=group.id))
            if group is classes[0]:
                db.add(GuardianPupilLink(
                    school_id=school.id, user_id=users["parent@demo.gisl.test"].id, pupil_id=pupils[0].id,
                    verified_at=now(), created_by=users["admin@demo.gisl.test"].id,
                ))
            for subject in subjects:
                sheet = Marksheet(
                    school_id=school.id, term_id=term.id, class_group_id=group.id,
                    subject_id=subject.id, policy_version_id=policy.id,
                )
                db.add(sheet)
                db.flush()
                # Primary 4A is complete except one exam mark; other classes are part-entered.
                for i, pupil in enumerate(pupils):
                    if group is not classes[0] and i >= 7:
                        continue
                    if group is classes[0] and subject is subjects[1] and i == 3:
                        continue
                    ca = rng.randint(18, 40)
                    exam = rng.randint(20, 60)
                    db.add(Score(marksheet_id=sheet.id, pupil_id=pupil.id, status="entered",
                                 components={"ca": f"{ca}.0", "exam": f"{exam}.0"}))
        db.flush()
    except BaseException:
        session_iter.throw(*sys.exc_info())
        raise
    next(session_iter, None)
    print("Created GISL Demo School (slug demo) with synthetic data.")
    print("Sign in with any of these and the password you chose:")
    for email, _name, roles in STAFF:
        print(f"  {email:28} {', '.join(roles)}")
