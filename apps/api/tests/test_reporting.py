"""Golden cases for report calculations (no database needed).

The policy values are the placeholder defaults. When GISL signs off its
rules, replace the expected values here with the school's worked examples.
"""
from decimal import Decimal

import pytest

from gisl_api.reporting import (
    DEFAULT_POLICY,
    Policy,
    ScoreError,
    SubjectScore,
    class_reports,
    competition_ranks,
    cumulative,
    normalize_score,
    ordinal,
    validate_policy,
)

POLICY = Policy(version=1, **DEFAULT_POLICY)
ABSENT_AS_ZERO = Policy(version=2, **{**DEFAULT_POLICY, "absent_counts_as_zero": True})
MATHS = {"id": "maths", "name": "Mathematics"}
ENGLISH = {"id": "english", "name": "English"}


def entered(ca, exam):
    return SubjectScore("entered", {"ca": str(ca), "exam": str(exam)})


# Validation ----------------------------------------------------------------


def test_zero_is_a_valid_score():
    assert normalize_score(POLICY, "entered", {"ca": "0", "exam": 0}) == (
        "entered",
        {"ca": "0.0", "exam": "0.0"},
    )


@pytest.mark.parametrize(
    "components, message",
    [
        ({"ca": "", "exam": "30"}, "Enter a CA score or choose the applicable status."),
        ({"exam": "30"}, "Enter a CA score or choose the applicable status."),
        ({"ca": "41", "exam": "30"}, "Enter a CA score from 0 to 40."),
        ({"ca": "-1", "exam": "30"}, "Enter a CA score from 0 to 40."),
        ({"ca": "20", "exam": "61"}, "Enter an exam score from 0 to 60."),
        ({"ca": "abc", "exam": "30"}, "Enter a CA score from 0 to 40."),
        ({"ca": "NaN", "exam": "30"}, "Enter a CA score from 0 to 40."),
        ({"ca": "10.25", "exam": "30"}, "CA scores can have at most one decimal place."),
        ({"ca": "10", "exam": "30", "bonus": "5"}, "Unknown assessment: bonus."),
    ],
)
def test_invalid_scores_are_rejected_not_adjusted(components, message):
    with pytest.raises(ScoreError, match=message):
        normalize_score(POLICY, "entered", components)


def test_absent_and_exempt_store_no_components():
    assert normalize_score(POLICY, "absent", {"ca": "10"}) == ("absent", {})
    assert normalize_score(POLICY, "exempt", None) == ("exempt", {})


def test_policy_validation():
    assert validate_policy(DEFAULT_POLICY) == []
    broken = {**DEFAULT_POLICY, "bands": [{"grade": "A", "min": 50, "remark": ""}]}
    assert "One grade band must start at 0." in validate_policy(broken)


# Grades, totals and boundaries ---------------------------------------------


@pytest.mark.parametrize(
    "ca, exam, total, grade",
    [
        (40, 60, "100.0", "A"),
        (30, 40, "70.0", "A"),
        (29.9, 40, "69.9", "B"),
        (20, 20, "40.0", "E"),
        (19.9, 20, "39.9", "F"),
        (0, 0, "0.0", "F"),
        (32, 0, "32.0", "F"),  # the old app reported this as 80%
    ],
)
def test_subject_totals_and_grade_boundaries(ca, exam, total, grade):
    result = class_reports(POLICY, [MATHS], [{"id": 1}], {(1, "maths"): entered(ca, exam)})
    row = result[1]["subjects"][0]
    assert (row["total"], row["grade"]) == (total, grade)


def test_missing_absent_exempt_and_zero_are_distinct():
    pupils = [{"id": n} for n in (1, 2, 3, 4)]
    scores = {
        (1, "maths"): entered(0, 0),
        (2, "maths"): SubjectScore("absent", {}),
        (3, "maths"): SubjectScore("exempt", {}),
    }
    rows = {p: class_reports(POLICY, [MATHS], pupils, scores)[p]["subjects"][0] for p in (1, 2, 3, 4)}
    assert (rows[1]["status"], rows[1]["total"], rows[1]["grade"]) == ("entered", "0.0", "F")
    assert (rows[2]["status"], rows[2]["total"]) == ("absent", None)
    assert (rows[3]["status"], rows[3]["total"]) == ("exempt", None)
    assert (rows[4]["status"], rows[4]["total"]) == ("missing", None)
    # Only the real zero is counted in class statistics.
    assert rows[1]["class_average"] == "0.0"


def test_absent_counts_as_zero_when_policy_says_so():
    result = class_reports(
        ABSENT_AS_ZERO, [MATHS], [{"id": 1}], {(1, "maths"): SubjectScore("absent", {})}
    )
    assert result[1]["subjects"][0]["total"] == "0.0"
    assert result[1]["summary"]["average"] == "0.0"


def test_exempt_subject_is_left_out_of_the_average():
    scores = {(1, "maths"): entered(30, 50), (1, "english"): SubjectScore("exempt", {})}
    summary = class_reports(POLICY, [MATHS, ENGLISH], [{"id": 1}], scores)[1]["summary"]
    assert summary["subjects_counted"] == 1
    assert summary["total"] == "80.0"
    assert summary["max_total"] == "100.0"
    assert summary["average"] == "80.0"


def test_average_rounds_half_up():
    scores = {(1, "maths"): entered(30, 40.5), (1, "english"): entered(30, 40)}
    assert class_reports(POLICY, [MATHS, ENGLISH], [{"id": 1}], scores)[1]["summary"]["average"] == "70.3"
    scores = {(1, "maths"): entered(30, 40.1), (1, "english"): entered(30, 40)}
    # 70.05 rounds to 70.1, not 70.0.
    assert class_reports(POLICY, [MATHS, ENGLISH], [{"id": 1}], scores)[1]["summary"]["average"] == "70.1"


# Positions -----------------------------------------------------------------


def test_tied_averages_share_a_position_and_skip_the_next():
    pupils = [{"id": n} for n in (1, 2, 3, 4)]
    scores = {
        (1, "maths"): entered(40, 50),
        (2, "maths"): entered(30, 50),
        (3, "maths"): entered(30, 50),
        (4, "maths"): entered(20, 40),
    }
    result = class_reports(POLICY, [MATHS], pupils, scores)
    assert [result[n]["summary"]["position"] for n in (1, 2, 3, 4)] == ["1st", "2nd", "2nd", "4th"]
    assert result[1]["summary"]["cohort_size"] == 4
    assert result[1]["subjects"][0]["highest"] == "90.0"
    assert result[1]["subjects"][0]["lowest"] == "60.0"
    assert result[1]["subjects"][0]["class_average"] == "77.5"


def test_pupil_with_nothing_counted_has_no_position():
    pupils = [{"id": 1}, {"id": 2}]
    scores = {(1, "maths"): entered(30, 30), (2, "maths"): SubjectScore("exempt", {})}
    result = class_reports(POLICY, [MATHS], pupils, scores)
    assert result[2]["summary"]["position"] is None
    assert result[1]["summary"]["position"] == "1st"


def test_ordinals():
    assert [ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 101, 111)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "101st", "111th",
    ]
    assert competition_ranks({"a": Decimal(5), "b": Decimal(5), "c": Decimal(1)}) == {"a": 1, "b": 1, "c": 3}


# Cumulative (third term) ---------------------------------------------------


def test_third_term_cumulative_uses_earlier_published_totals():
    current = class_reports(POLICY, [MATHS, ENGLISH], [{"id": 1}], {
        (1, "maths"): entered(30, 50),
        (1, "english"): entered(20, 30),
    })[1]
    earlier = [
        {"term": "Second term", "number": 2, "subjects": {"maths": "70.0", "english": None}},
        {"term": "First term", "number": 1, "subjects": {"maths": "60.0", "english": "40.0"}},
    ]
    result = cumulative(POLICY, current, earlier)
    assert result["term_names"] == ["First term", "Second term", "This term"]
    maths, english = result["subjects"]
    assert maths["terms"] == ["60.0", "70.0", "80.0"] and maths["average"] == "70.0"
    # A term without a published total is left out, not counted as zero.
    assert english["terms"] == ["40.0", None, "50.0"] and english["average"] == "45.0"
    assert result["overall"] == {"average": "57.5", "grade": "C"}


def test_no_cumulative_without_earlier_terms():
    current = class_reports(POLICY, [MATHS], [{"id": 1}], {(1, "maths"): entered(30, 50)})[1]
    assert cumulative(POLICY, current, []) is None
