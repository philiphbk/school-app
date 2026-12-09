"""Report calculations: one implementation for screen, print and export.

All arithmetic uses Decimal. Values leave this module as strings with a
fixed number of decimal places so every surface shows identical numbers.

Score statuses
  entered  every component has a value (0 is a real score)
  absent   counted as zero when the policy says so, otherwise excluded
  exempt   excluded from totals and averages
  missing  no score saved; blocks submission and approval
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

TEMPLATE_VERSION = "primary-1"
ONE_PLACE = Decimal("0.1")

# Starting values for a new school. They are placeholders until the school's
# academic lead signs off the real rules; the school can publish a new policy
# version from the setup screen.
DEFAULT_POLICY: dict[str, Any] = {
    "components": [
        {"key": "ca", "label": "CA", "max": 40},
        {"key": "exam", "label": "Exam", "max": 60},
    ],
    "bands": [
        {"grade": "A", "min": 70, "remark": "Excellent"},
        {"grade": "B", "min": 60, "remark": "Very good"},
        {"grade": "C", "min": 50, "remark": "Good"},
        {"grade": "D", "min": 45, "remark": "Fair"},
        {"grade": "E", "min": 40, "remark": "Pass"},
        {"grade": "F", "min": 0, "remark": "Fail"},
    ],
    "absent_counts_as_zero": False,
    "pass_mark": 40,
}


@dataclass(frozen=True)
class Policy:
    version: int
    components: list[dict[str, Any]]
    bands: list[dict[str, Any]]
    absent_counts_as_zero: bool
    pass_mark: int

    @property
    def max_total(self) -> Decimal:
        return sum((Decimal(c["max"]) for c in self.components), Decimal(0))

    def grade_for(self, percent: Decimal) -> tuple[str, str]:
        for band in sorted(self.bands, key=lambda b: b["min"], reverse=True):
            if percent >= Decimal(band["min"]):
                return band["grade"], band["remark"]
        lowest = min(self.bands, key=lambda b: b["min"])
        return lowest["grade"], lowest["remark"]

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "components": self.components,
            "bands": self.bands,
            "absent_counts_as_zero": self.absent_counts_as_zero,
            "pass_mark": self.pass_mark,
        }


def validate_policy(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    components = data.get("components") or []
    bands = data.get("bands") or []
    keys = [c.get("key") for c in components]
    if not components:
        errors.append("Add at least one assessment component.")
    if len(set(keys)) != len(keys):
        errors.append("Assessment component keys must be unique.")
    for c in components:
        if not str(c.get("key", "")).isidentifier() or not c.get("label"):
            errors.append("Each component needs a key (letters, digits, _) and a label.")
        if not isinstance(c.get("max"), int) or c["max"] <= 0:
            errors.append(f"Component {c.get('label') or c.get('key')}: maximum must be a whole number above 0.")
    if not bands:
        errors.append("Add at least one grade band.")
    elif not any(b.get("min") == 0 for b in bands):
        errors.append("One grade band must start at 0.")
    mins = [b.get("min") for b in bands]
    if len(set(mins)) != len(mins):
        errors.append("Grade bands must start at different marks.")
    for b in bands:
        if not b.get("grade") or not isinstance(b.get("min"), int) or not 0 <= b["min"] <= 100:
            errors.append("Each grade band needs a grade and a starting percentage from 0 to 100.")
    pass_mark = data.get("pass_mark")
    if not isinstance(pass_mark, int) or not 0 <= pass_mark <= 100:
        errors.append("Pass mark must be a whole number from 0 to 100.")
    return errors


def fmt(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return str(value.quantize(ONE_PLACE, rounding=ROUND_HALF_UP))


# Score validation ----------------------------------------------------------


class ScoreError(ValueError):
    pass


def _named(label: str) -> str:
    """'a CA', 'an exam': acronyms keep their case, words are lowercased."""
    word = label if label.isupper() else label.lower()
    article = "an" if word[:1].lower() in "aeio" else "a"
    return f"{article} {word}"


def parse_component(raw: Any, component: dict[str, Any]) -> Decimal:
    label, maximum = component["label"], component["max"]
    out_of_range = f"Enter {_named(label)} score from 0 to {maximum}."
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        raise ScoreError(f"Enter {_named(label)} score or choose the applicable status.")
    if isinstance(raw, bool):
        raise ScoreError(out_of_range)
    try:
        value = Decimal(str(raw).strip())
    except InvalidOperation:
        raise ScoreError(out_of_range) from None
    if not value.is_finite() or value < 0 or value > maximum:
        raise ScoreError(out_of_range)
    if value != value.quantize(ONE_PLACE):
        raise ScoreError(f"{label} scores can have at most one decimal place.")
    return value


def normalize_score(
    policy: Policy, status: str, components: dict[str, Any] | None
) -> tuple[str, dict[str, str]]:
    """Validate one pupil's entry. Returns (status, components as strings)."""
    if status in ("absent", "exempt"):
        return status, {}
    if status != "entered":
        raise ScoreError("Choose entered, absent or exempt.")
    components = components or {}
    unknown = set(components) - {c["key"] for c in policy.components}
    if unknown:
        raise ScoreError(f"Unknown assessment: {', '.join(sorted(unknown))}.")
    values = {}
    for component in policy.components:
        values[component["key"]] = fmt(parse_component(components.get(component["key"]), component))
    return "entered", values


# Calculation ---------------------------------------------------------------


@dataclass
class SubjectScore:
    status: str  # entered | absent | exempt | missing
    components: dict[str, str]


def subject_total(policy: Policy, score: SubjectScore) -> Decimal | None:
    """Total counted for this subject, or None when it is excluded."""
    if score.status == "entered":
        return sum((Decimal(v) for v in score.components.values()), Decimal(0))
    if score.status == "absent" and policy.absent_counts_as_zero:
        return Decimal(0)
    return None


def percent_of(policy: Policy, total: Decimal) -> Decimal:
    return total * 100 / policy.max_total


def grade_for_total(policy: Policy, total: Decimal) -> tuple[str, str]:
    return policy.grade_for(percent_of(policy, total).quantize(ONE_PLACE, ROUND_HALF_UP))


def competition_ranks(values: dict[Any, Decimal]) -> dict[Any, int]:
    """1, 2, 2, 4 ranking: ties share a position and the next one is skipped."""
    ordered = sorted(values.values(), reverse=True)
    return {key: ordered.index(value) + 1 for key, value in values.items()}


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def class_reports(
    policy: Policy,
    subjects: list[dict[str, Any]],
    pupils: list[dict[str, Any]],
    scores: dict[tuple[Any, Any], SubjectScore],
) -> dict[Any, dict[str, Any]]:
    """Compute the academic part of every pupil's report for one class and term.

    subjects: [{"id", "name"}] in report order.
    pupils:   [{"id", ...}] the class cohort.
    scores:   (pupil_id, subject_id) -> SubjectScore; absent key means missing.
    """
    subject_stats: dict[Any, dict[str, str | None]] = {}
    subject_totals: dict[Any, dict[Any, Decimal]] = {}
    for subject in subjects:
        totals = {}
        for pupil in pupils:
            score = scores.get((pupil["id"], subject["id"]))
            if score is None:
                continue
            total = subject_total(policy, score)
            if total is not None:
                totals[pupil["id"]] = total
        subject_totals[subject["id"]] = totals
        values = list(totals.values())
        subject_stats[subject["id"]] = {
            "class_average": fmt(sum(values, Decimal(0)) / len(values)) if values else None,
            "highest": fmt(max(values)) if values else None,
            "lowest": fmt(min(values)) if values else None,
        }

    averages: dict[Any, Decimal] = {}
    results: dict[Any, dict[str, Any]] = {}
    for pupil in pupils:
        rows = []
        percents = []
        grand_total = Decimal(0)
        for subject in subjects:
            score = scores.get((pupil["id"], subject["id"])) or SubjectScore("missing", {})
            total = subject_total(policy, score)
            row: dict[str, Any] = {
                "subject_id": str(subject["id"]),
                "subject": subject["name"],
                "status": score.status,
                "components": score.components,
                "total": fmt(total),
                "grade": None,
                "remark": None,
                "position": None,
                **subject_stats[subject["id"]],
            }
            if total is not None:
                percent = percent_of(policy, total)
                row["grade"], row["remark"] = grade_for_total(policy, total)
                row["position"] = ordinal(competition_ranks(subject_totals[subject["id"]])[pupil["id"]])
                percents.append(percent)
                grand_total += total
            rows.append(row)
        summary: dict[str, Any] = {
            "subjects_counted": len(percents),
            "total": fmt(grand_total) if percents else None,
            "max_total": fmt(policy.max_total * len(percents)) if percents else None,
            "average": None,
            "grade": None,
            "remark": None,
            "position": None,
            "cohort_size": len(pupils),
        }
        if percents:
            average = (sum(percents, Decimal(0)) / len(percents)).quantize(ONE_PLACE, ROUND_HALF_UP)
            averages[pupil["id"]] = average
            summary["average"] = fmt(average)
            summary["grade"], summary["remark"] = policy.grade_for(average)
        results[pupil["id"]] = {"subjects": rows, "summary": summary}

    ranks = competition_ranks(averages)
    class_average = (
        fmt(sum(averages.values(), Decimal(0)) / len(averages)) if averages else None
    )
    for pupil_id, result in results.items():
        if pupil_id in ranks:
            result["summary"]["position"] = ordinal(ranks[pupil_id])
        result["summary"]["class_average"] = class_average
    return results


def cumulative(
    policy: Policy, current: dict[str, Any], earlier_terms: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Third-term style cumulative view from earlier published reports.

    earlier_terms: [{"term": name, "number": n, "subjects": {subject_id: total-or-None}}]
    The cumulative average per subject is the mean of the term totals that
    exist; a term without a published report for the pupil is left blank.
    """
    if not earlier_terms:
        return None
    terms = sorted(earlier_terms, key=lambda t: t["number"])
    rows = []
    for subject in current["subjects"]:
        sid = subject["subject_id"]
        per_term = [t["subjects"].get(sid) for t in terms] + [subject["total"]]
        present = [Decimal(v) for v in per_term if v is not None]
        rows.append(
            {
                "subject_id": sid,
                "subject": subject["subject"],
                "terms": per_term,
                "average": fmt(sum(present, Decimal(0)) / len(present)) if present else None,
            }
        )
    averages = [Decimal(r["average"]) for r in rows if r["average"] is not None]
    overall = None
    if averages:
        overall_value = sum(averages, Decimal(0)) / len(averages)
        overall = {
            "average": fmt(overall_value),
            "grade": grade_for_total(policy, overall_value)[0],
        }
    return {
        "term_names": [t["term"] for t in terms] + ["This term"],
        "subjects": rows,
        "overall": overall,
    }
