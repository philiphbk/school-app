"""Official PDFs carry the same values as the frozen snapshot."""
from __future__ import annotations

import base64
import io
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pypdf import PdfReader

from gisl_api import pdf
from tests.journey import accept, complete_class

LOGO = Path(__file__).resolve().parent.parent / "gisl_api" / "assets" / "logo.png"


def text_of(content: bytes) -> list[str]:
    reader = PdfReader(io.BytesIO(content))
    return [" ".join(page.extract_text().split()) for page in reader.pages]


def released(school):
    complete_class(school)
    head = school["head"]
    release = head.ok("post", f"/results/{school['p4']}/approve", {"term_id": school["term"]})
    head.ok("post", f"/releases/{release['id']}/publish", {"expected_reports": release["report_count"]})
    return release


def test_school_details_and_logo(school):
    admin, teacher = school["admin"], school["teacher"]
    details = {
        "name": "GISL Schools",
        "tagline": "Daycare, Playgroup, Nursery & Primary School",
        "address": "3 Oludemi Adeniba Street, Alarere, Ibadan",
        "phone": "0800 000 0000",
        "email": "office@gisl.test",
        "motto": "Train up a child in the way he should go",
    }
    assert teacher.put("/school", details).status_code == 403
    saved = admin.ok("put", "/school", details)
    assert saved["tagline"] == details["tagline"] and saved["has_logo"] is False
    assert admin.put("/school", {**details, "email": "not an email"}).status_code == 422

    assert admin.put("/school/logo", {"data_base64": base64.b64encode(b"not an image").decode()}).status_code == 422
    uploaded = admin.ok("put", "/school/logo", {"data_base64": base64.b64encode(LOGO.read_bytes()).decode()})
    assert uploaded["has_logo"] is True and uploaded["logo_version"]
    logo = teacher.get("/school/logo")
    assert logo.status_code == 200 and logo.headers["content-type"] == "image/png"
    assert admin.ok("get", "/auth/me")["school"]["logo_version"] == uploaded["logo_version"]
    assert admin.delete("/school/logo").status_code == 200
    assert teacher.get("/school/logo").status_code == 404


def test_release_pdf_matches_snapshot(school):
    admin, head, teacher, other = school["admin"], school["head"], school["teacher"], school["other_teacher"]
    admin.ok("put", "/school", {"name": "GISL Schools", "motto": "Light of knowledge", "address": "Ibadan"})
    admin.ok("put", "/school/logo", {"data_base64": base64.b64encode(LOGO.read_bytes()).decode()})
    release = released(school)
    reports = head.ok("get", f"/releases/{release['id']}/reports")["reports"]

    response = head.get(f"/releases/{release['id']}/pdf")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == 'attachment; filename="Primary-4A-First-term-2026-2027-v1.pdf"'
    pages = text_of(response.content)
    assert len(pages) == len(reports) == 4

    for page, entry in zip(pages, reports, strict=True):
        report = entry["report"]
        assert report["school"]["motto"] == "Light of knowledge"  # frozen into the snapshot
        assert report["pupil"]["name"] in page
        assert "Motto: Light of knowledge" in page
        assert "Report version 1 · issued" in page
        for line in report["subjects"]:
            expected = {"absent": "ABS", "exempt": "EX"}.get(line["status"], line["total"])
            assert f"{line['subject']}" in page and expected in page
        if report["summary"]["average"]:
            assert f"{report['summary']['average']}%" in page
        assert "SUPERSEDED" not in page and "NOT YET RELEASED" not in page

    # Teachers only for their own class.
    assert teacher.get(f"/releases/{release['id']}/pdf").status_code == 200
    assert other.get(f"/releases/{release['id']}/pdf").status_code == 403


def test_guardian_pdf_only_for_linked_child_and_released_term(school):
    admin = school["admin"]
    ada = school["pupils"]["GISL/001"]
    bola = school["pupils"]["GISL/002"]
    guardian = accept(admin.ok("post", f"/pupils/{ada}/guardian-invitations", {"email": "m@h.test", "full_name": "M"})["token"])
    term = school["term"]
    assert guardian.get(f"/family/children/{ada}/reports/{term}/pdf").status_code == 404  # not released yet
    released(school)
    response = guardian.get(f"/family/children/{ada}/reports/{term}/pdf")
    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="Okafor-Ada-First-term-2026-2027.pdf"'
    assert "Okafor Ada" in text_of(response.content)[0]
    assert guardian.get(f"/family/children/{bola}/reports/{term}/pdf").status_code == 404


def test_superseded_report_is_stamped(school):
    head, teacher = school["head"], school["teacher"]
    release = released(school)
    report_id = head.ok("get", f"/releases/{release['id']}/reports")["reports"][0]["id"]
    head.ok(
        "post",
        f"/results/{school['p4']}/corrections",
        {"term_id": school["term"], "marksheet_ids": [school["maths"]], "reason": "Wrong exam total"},
    )
    version = teacher.ok("get", f"/marksheets/{school['maths']}")["version"]
    teacher.ok("post", f"/marksheets/{school['maths']}/submit", {"version": version})
    correction = head.ok(
        "post", f"/results/{school['p4']}/approve", {"term_id": school["term"], "correction_reason": "Wrong exam total"}
    )
    assert "NOT YET RELEASED" in text_of(head.get(f"/releases/{correction['id']}/pdf").content)[0]
    head.ok("post", f"/releases/{correction['id']}/publish", {"expected_reports": correction["report_count"]})
    old = text_of(head.get(f"/pupil-reports/{report_id}/pdf").content)[0]
    assert "SUPERSEDED" in old


@pytest.mark.parametrize(
    "name",
    ["Ọlọ́runṣẹ́un Adéṣínà", "Ngozi Ịfeọma Ụzọ", "Ɗanjuma Ɓello Ƙabiru"],
)
def test_nigerian_names_render(name):
    report = {
        "template_version": "primary-1",
        "school": {"name": "GISL Schools", "has_logo": False},
        "term": {"name": "First term", "academic_year": "2026/2027"},
        "class_group": {"name": "Primary 4A"},
        "pupil": {"name": name, "admission_number": "GISL/9"},
        "policy": {"version": 1, "components": [{"key": "ca", "label": "CA", "max": 40}], "bands": [{"grade": "A", "min": 0, "remark": "Ok"}]},
        "subjects": [{"subject": "Yorùbá", "status": "entered", "components": {"ca": "30"}, "total": "75"}],
        "summary": {"cohort_size": 1, "total": "75", "max_total": "100", "average": "75", "grade": "A", "position": "1st", "class_average": "75"},
        "cumulative": None,
        "comments": {"class_teacher": "Ó dára púpọ̀ — ₦ prize winner", "head": None},
    }
    content = pdf.render([(report, pdf.ReportMeta("published", 1, datetime(2026, 12, 9, tzinfo=UTC)))], None, "t")
    page = text_of(content)[0]
    assert name in page
    assert "Yorùbá" in page
    assert "₦" in page


def test_file_names_are_ascii():
    assert pdf.filename("Ọlọ́runṣẹ́un Adé", "First term", "2026/2027") == "Olorunseun-Ade-First-term-2026-2027.pdf"
