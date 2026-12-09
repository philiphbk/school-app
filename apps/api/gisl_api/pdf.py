"""Official report PDFs.

The PDF is drawn from the same frozen snapshot as the HTML report, so the
values always match. It carries the report version and issue date, and
marks any report that isn't the current released version.
"""
from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    Image,
    KeepTogether,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

ASSETS = Path(__file__).resolve().parent / "assets"
BRAND = colors.HexColor("#793d3d")
INK = colors.HexColor("#211b1b")
MUTED = colors.HexColor("#625a58")
LINE = colors.HexColor("#dfd6d2")
SHADE = colors.HexColor("#f6eeeb")

STATUS_MARK = {
    "approved": "APPROVED · NOT YET RELEASED",
    "superseded": "SUPERSEDED BY A CORRECTED REPORT",
    "withdrawn": "WITHDRAWN · NOT ISSUED",
}


@cache
def _fonts() -> None:
    fonts = ASSETS / "fonts"
    pdfmetrics.registerFont(TTFont("Sans", fonts / "DejaVuSans.ttf"))
    pdfmetrics.registerFont(TTFont("Sans-Bold", fonts / "DejaVuSans-Bold.ttf"))
    pdfmetrics.registerFont(TTFont("Serif-Bold", fonts / "DejaVuSerif-Bold.ttf"))
    pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-Bold", italic="Sans", boldItalic="Sans-Bold")


def _styles() -> dict[str, ParagraphStyle]:
    base = ParagraphStyle("base", fontName="Sans", fontSize=8.5, leading=11, textColor=INK)
    return {
        "base": base,
        "school": ParagraphStyle("school", base, fontName="Serif-Bold", fontSize=17, leading=20, textColor=BRAND),
        "tagline": ParagraphStyle("tagline", base, fontName="Sans-Bold", fontSize=7.5, leading=10, textColor=BRAND),
        "contact": ParagraphStyle("contact", base, fontSize=7.5, leading=10, textColor=MUTED),
        "title": ParagraphStyle(
            "title", base, fontName="Sans-Bold", fontSize=10, leading=13, textColor=colors.white, alignment=TA_CENTER
        ),
        "label": ParagraphStyle("label", base, fontSize=7, leading=9, textColor=MUTED),
        "value": ParagraphStyle("value", base, fontName="Sans-Bold", fontSize=9, leading=11),
        "cell": ParagraphStyle("cell", base, fontSize=8, leading=10),
        "cell-bold": ParagraphStyle("cell-bold", base, fontName="Sans-Bold", fontSize=8, leading=10),
        "head": ParagraphStyle("head", base, fontName="Sans-Bold", fontSize=7.5, leading=9, textColor=MUTED),
        "h3": ParagraphStyle("h3", base, fontName="Sans-Bold", fontSize=9, leading=12, textColor=BRAND, spaceAfter=2),
        "small": ParagraphStyle("small", base, fontSize=7, leading=9, textColor=MUTED),
        "motto": ParagraphStyle("motto", base, fontSize=7.5, leading=10, textColor=MUTED, alignment=TA_LEFT),
    }


@dataclass(frozen=True)
class ReportMeta:
    status: str  # approved, published, superseded or withdrawn
    revision: int
    issued_at: datetime | None


def _p(text: Any, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape("" if text is None else str(text)), style)


def _score(line: dict[str, Any], key: str | None) -> str:
    status = line.get("status")
    if status == "absent":
        return "ABS"
    if status == "exempt":
        return "EX"
    if status == "missing":
        return "—"
    if key is None:
        return line.get("total") or "—"
    return (line.get("components") or {}).get(key) or "—"


def _header(report: dict[str, Any], logo: bytes | None, st: dict[str, ParagraphStyle]) -> list:
    term = report["term"]
    return _letterhead(report.get("school") or {}, logo, f"TERMINAL REPORT · {term['name']}, {term['academic_year']}", st)


def _letterhead(school: dict[str, Any], logo: bytes | None, heading: str, st: dict[str, ParagraphStyle]) -> list:
    text = [_p(school.get("name"), st["school"])]
    if school.get("tagline"):
        text.append(_p(school["tagline"].upper(), st["tagline"]))
    contact = " · ".join(v for v in (school.get("address"), school.get("phone"), school.get("email")) if v)
    if contact:
        text.append(_p(contact, st["contact"]))
    if school.get("motto"):
        text.append(_p(f"Motto: {school['motto']}", st["motto"]))
    if logo:
        image = Image(io.BytesIO(logo), width=24 * mm, height=24 * mm)
        head = Table([[image, text]], colWidths=[28 * mm, None])
    else:
        head = Table([[text]], colWidths=[None])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    title = Table(
        [[_p(heading.upper(), st["title"])]],
        colWidths=[None],
    )
    title.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), BRAND), ("TOPPADDING", (0, 0), (-1, -1), 4)]))
    return [head, Spacer(0, 3 * mm), title, Spacer(0, 3 * mm)]


def _meta(report: dict[str, Any], st: dict[str, ParagraphStyle]) -> Table:
    summary = report["summary"]
    items = [
        ("Pupil", report["pupil"]["name"]),
        ("Admission no.", report["pupil"]["admission_number"]),
        ("Class", report["class_group"]["name"]),
        ("Pupils in class", summary.get("cohort_size")),
    ]
    attendance = report.get("attendance")
    if attendance and attendance.get("days_open"):
        items.append(("Attendance", f"{attendance['days_present']} of {attendance['days_open']} days"))
    next_term = (report.get("term") or {}).get("next_term_begins")
    if next_term:
        items.append(("Next term begins", datetime.fromisoformat(next_term).strftime("%-d %B %Y")))
    cells = [[_p(label, st["label"]), _p(value, st["value"])] for label, value in items]
    per_row = 4
    rows = []
    for i in range(0, len(cells), per_row):
        chunk = cells[i : i + per_row]
        chunk += [["", ""]] * (per_row - len(chunk))
        rows.append([c[0] for c in chunk])
        rows.append([c[1] for c in chunk])
    table = Table(rows, colWidths=[None] * per_row)
    table.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                ("LINEBELOW", (0, -1), (-1, -1), 1.2, BRAND),
            ]
        )
    )
    return table


def _subjects(report: dict[str, Any], st: dict[str, ParagraphStyle]) -> Table:
    components = report["policy"]["components"]
    head = (
        [_p("Subject", st["head"])]
        + [_p(f"{c['label']} /{c['max']}", st["head"]) for c in components]
        + [_p(h, st["head"]) for h in ("Total", "Grade", "Position", "Class avg.", "Remark")]
    )
    rows = [head]
    for line in report["subjects"]:
        remark = line.get("remark") or {"exempt": "Exempt", "absent": "Absent"}.get(line.get("status"), "")
        rows.append(
            [_p(line["subject"], st["cell-bold"])]
            + [_p(_score(line, c["key"]), st["cell"]) for c in components]
            + [
                _p(_score(line, None), st["cell-bold"]),
                _p(line.get("grade") or "", st["cell"]),
                _p(line.get("position") or "", st["cell"]),
                _p(line.get("class_average") or "", st["cell"]),
                _p(remark, st["cell"]),
            ]
        )
    widths = [44 * mm] + [15 * mm] * len(components) + [14 * mm, 15 * mm, 19 * mm, 18 * mm, None]
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, 0), 0.8, INK),
                ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, SHADE]),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def _summary(report: dict[str, Any], st: dict[str, ParagraphStyle]) -> Table:
    s = report["summary"]
    items = [
        ("Total", f"{s['total']} / {s['max_total']}" if s.get("total") else "—"),
        ("Average", f"{s['average']}%" if s.get("average") else "—"),
        ("Grade", s.get("grade") or "—"),
        ("Position", f"{s['position']} of {s['cohort_size']}" if s.get("position") else "—"),
        ("Class average", f"{s['class_average']}%" if s.get("class_average") else "—"),
    ]
    table = Table([[_p(k, st["label"]) for k, _ in items], [_p(v, st["value"]) for _, v in items]])
    table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.8, BRAND),
                ("BACKGROUND", (0, 0), (-1, -1), SHADE),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return table


def _cumulative(report: dict[str, Any], st: dict[str, ParagraphStyle]) -> list:
    cumulative = report.get("cumulative")
    if not cumulative:
        return []
    head = [_p("Subject", st["head"])] + [_p(t, st["head"]) for t in cumulative["term_names"]] + [_p("Average", st["head"])]
    rows = [head]
    for s in cumulative["subjects"]:
        rows.append(
            [_p(s["subject"], st["cell-bold"])]
            + [_p(v if v is not None else "—", st["cell"]) for v in s["terms"]]
            + [_p(s.get("average") or "—", st["cell-bold"])]
        )
    table = Table(rows, repeatRows=1, colWidths=[48 * mm] + [None] * (len(cumulative["term_names"]) + 1))
    table.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 0.8, INK), ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE)]))
    parts = [Spacer(0, 4 * mm), _p("Cumulative results", st["h3"]), table]
    overall = cumulative.get("overall")
    if overall:
        parts.append(_p(f"Cumulative average {overall['average']}, grade {overall['grade']}.", st["base"]))
    return [KeepTogether(parts)]


def _comments(report: dict[str, Any], st: dict[str, ParagraphStyle]) -> Table:
    comments = report.get("comments") or {}
    table = Table(
        [
            [_p("Class teacher’s comment", st["h3"]), _p("Head teacher’s comment", st["h3"])],
            [_p(comments.get("class_teacher") or "—", st["base"]), _p(comments.get("head") or "—", st["base"])],
        ],
        colWidths=[None, None],
    )
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOX", (0, 0), (0, -1), 0.4, LINE),
                ("BOX", (1, 0), (1, -1), 0.4, LINE),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 6),
            ]
        )
    )
    return table


def _footer(report: dict[str, Any], meta: ReportMeta, st: dict[str, ParagraphStyle]) -> list:
    bands = sorted(report["policy"]["bands"], key=lambda b: -b["min"])
    key = " · ".join(f"{b['grade']} {b['min']}+ {b['remark']}" for b in bands)
    issued = f" · issued {meta.issued_at.strftime('%-d %B %Y')}" if meta.issued_at else " · approved, awaiting release"
    version = (
        f"Report version {meta.revision}{issued} · grading policy v{report['policy']['version']}"
        f" · template {report.get('template_version', '')}"
    )
    return [
        Spacer(0, 3 * mm),
        _p(f"Grades: {key}. ABS absent, EX exempt.", st["small"]),
        _p(version, st["small"]),
    ]


def _story(report: dict[str, Any], meta: ReportMeta, logo: bytes | None, st: dict[str, ParagraphStyle]) -> list:
    return [
        *_header(report, logo if (report.get("school") or {}).get("has_logo", True) else None, st),
        _meta(report, st),
        Spacer(0, 4 * mm),
        _subjects(report, st),
        Spacer(0, 4 * mm),
        _summary(report, st),
        *_cumulative(report, st),
        Spacer(0, 5 * mm),
        KeepTogether([_comments(report, st), *_footer(report, meta, st)]),
    ]


class _Doc(BaseDocTemplate):
    """Stamps each page with its report's status when it isn't the issued version."""

    def __init__(self, buffer: io.BytesIO, title: str):
        super().__init__(
            buffer,
            pagesize=A4,
            leftMargin=14 * mm,
            rightMargin=14 * mm,
            topMargin=12 * mm,
            bottomMargin=14 * mm,
            title=title,
            author="GISL Schools",
            creator="GISL Schools results",
        )
        frame = Frame(self.leftMargin, self.bottomMargin, self.width, self.height, id="body")
        self.addPageTemplates([PageTemplate(id="report", frames=[frame], onPageEnd=self._decorate)])
        self.current_mark: str | None = None

    def handle_flowable(self, flowables):  # noqa: D401 - reportlab hook
        flowable = flowables[0]
        if isinstance(flowable, _Mark):
            self.current_mark = flowable.text
        super().handle_flowable(flowables)

    def _decorate(self, canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont("Sans", 7)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(A4[0] - 14 * mm, 8 * mm, f"Page {doc.page}")
        if self.current_mark:
            canvas.setFont("Sans-Bold", 30)
            canvas.setFillColor(colors.Color(0.65, 0.15, 0.15, alpha=0.16))
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, self.current_mark)
        canvas.restoreState()


class _Mark(Spacer):
    """Zero-size flowable that sets the status stamp for following pages."""

    def __init__(self, text: str | None):
        super().__init__(0, 0)
        self.text = text


def render(reports: list[tuple[dict[str, Any], ReportMeta]], logo: bytes | None, title: str) -> bytes:
    """One A4 PDF; each pupil's report starts on a new page."""
    _fonts()
    st = _styles()
    buffer = io.BytesIO()
    doc = _Doc(buffer, title)
    story: list = []
    for index, (report, meta) in enumerate(reports):
        if index:
            story.append(PageBreak())
        story.append(_Mark(STATUS_MARK.get(meta.status)))
        story.extend(_story(report, meta, logo, st))
    if not story:
        story.append(_p("No reports.", st["base"]))
    doc.build(story)
    return buffer.getvalue()


def render_receipt(data: dict[str, Any], logo: bytes | None) -> bytes:
    """A one-page A5-width receipt for a payment or a reversal."""
    _fonts()
    st = _styles()
    buffer = io.BytesIO()
    reversal = bool(data.get("reverses"))
    doc = _Doc(buffer, f"Receipt {data['receipt_number']}")
    heading = "REVERSAL OF PAYMENT" if reversal else "OFFICIAL RECEIPT"
    story: list = [_Mark("REVERSED" if data.get("reversed_by") else None)]
    story.extend(_letterhead(data.get("school") or {}, logo, heading, st))
    items = [
        ("Receipt no.", data["receipt_number"]),
        ("Date", data["received_on"]),
        ("Pupil", data["pupil"]["name"]),
        ("Admission no.", data["pupil"].get("admission_number")),
        ("Amount", data["amount"]),
        ("Method", data["method"]),
    ]
    if data.get("reference"):
        items.append(("Reference", data["reference"]))
    if data.get("reverses"):
        items.append(("Reverses receipt", data["reverses"]))
    if data.get("reversed_by"):
        items.append(("Reversed by", data["reversed_by"]))
    rows = [[_p(label, st["label"]), _p(value, st["value"])] for label, value in items]
    table = Table(rows, colWidths=[40 * mm, None])
    table.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
            ]
        )
    )
    story += [table, Spacer(0, 5 * mm)]
    allocations = data.get("allocations") or []
    if allocations:
        story.append(_p("Applied to", st["h3"]))
        lines = [[_p("Invoice", st["head"]), _p("Amount", st["head"])]]
        lines += [[_p(label, st["cell"]), _p(amount, st["cell"])] for label, amount in allocations]
        if data.get("unallocated"):
            lines.append([_p("Held as credit", st["cell"]), _p(data["unallocated"], st["cell"])])
        alloc = Table(lines, colWidths=[None, 40 * mm])
        alloc.setStyle(
            TableStyle(
                [
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.8, BRAND),
                    ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
                ]
            )
        )
        story += [alloc, Spacer(0, 5 * mm)]
    if data.get("note"):
        story.append(_p(f"Note: {data['note']}", st["base"]))
        story.append(Spacer(0, 4 * mm))
    story.append(_p("Thank you. Please keep this receipt for your records.", st["small"]))
    doc.build(story)
    return buffer.getvalue()


def filename(*parts: str) -> str:
    """An ASCII file name such as Okafor-Ada-First-term-2026-2027.pdf."""
    text = "-".join(p for p in parts if p)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")
    return (text or "report")[:120] + ".pdf"


def pdf_response_headers(name: str) -> dict[str, str]:
    return {
        "Content-Disposition": f'attachment; filename="{name}"',
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }
