"""Exact research question logic and date-shifting invariance tests."""

from __future__ import annotations

from pathlib import Path

from core.ingestion import run_pipeline
from core.privacy import PrivacyEngine
from core.research_query import run_research_question, verify_date_shifting_invariance


def test_exact_research_question_edge_cases(tmp_path: Path) -> None:
    """Test every boundary condition explicitly:
    - p1: QUALIFIES (age 18 exact birthday, T2D diagnosed AFTER metformin, HbA1c 5.8% next day)
    - p2: EXCLUDED (age 17 on first metformin date)
    - p3: EXCLUDED (HbA1c 6.5% on SAME calendar day only, even at later timestamp)
    - p4: EXCLUDED (HbA1c == 5.7% exactly, not strictly > 5.7)
    - p5: EXCLUDED (no Type 2 diabetes code 44054006)
    - p6: QUALIFIES (multiple metformin dates; second HbA1c is after EARLIEST start, IFCC mmol/mol unit)
    - p7: QUALIFIES (T2D + age >= 18 + two elevated HbA1c rows counted as 1 DISTINCT patient)
    Expected answer = 3.
    """
    data_dir = tmp_path / "edge_dataset"
    data_dir.mkdir()

    (data_dir / "patients.csv").write_text(
        "Id,BIRTHDATE,DEATHDATE,SSN,FIRST,LAST,ADDRESS\n"
        "p1,2000-05-10,,999-00-0001,A,B,Addr\n"
        "p2,2000-05-11,,999-00-0002,A,B,Addr\n"
        "p3,1980-01-01,,999-00-0003,A,B,Addr\n"
        "p4,1980-01-01,,999-00-0004,A,B,Addr\n"
        "p5,1980-01-01,,999-00-0005,A,B,Addr\n"
        "p6,1970-01-01,,999-00-0006,A,B,Addr\n"
        "p7,1965-06-01,,999-00-0007,A,B,Addr\n",
        encoding="utf-8",
    )

    (data_dir / "conditions.csv").write_text(
        "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION\n"
        "2022-01-01,,p1,e1,44054006,Diabetes\n"  # diagnosed AFTER metformin -> still counts!
        "2010-01-01,,p2,e2,44054006,Diabetes\n"
        "2010-01-01,,p3,e3,44054006,Diabetes\n"
        "2010-01-01,,p4,e4,44054006,Diabetes\n"
        "2010-01-01,,p5,e5,15777000,Prediabetes\n"  # NOT 44054006
        "2010-01-01,,p6,e6,44054006,Diabetes\n"
        "2010-01-01,,p7,e7,44054006,Diabetes\n",
        encoding="utf-8",
    )

    (data_dir / "medications.csv").write_text(
        "START,STOP,PATIENT,PAYER,ENCOUNTER,CODE,DESCRIPTION\n"
        "2018-05-10T01:00:00Z,,p1,pay,e1,860975,24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet\n"
        "2018-05-10T01:00:00Z,,p2,pay,e2,860975,24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet\n"
        "2018-05-10T00:05:00Z,,p3,pay,e3,860975,24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet\n"
        "2018-05-10T08:00:00Z,,p4,pay,e4,860975,24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet\n"
        "2018-05-10T08:00:00Z,,p5,pay,e5,860975,24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet\n"
        "2018-05-01T08:00:00Z,,p6,pay,e6,860975,24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet\n"
        "2019-05-01T08:00:00Z,,p6,pay,e6b,860975,Glucophage 500 mg\n"
        "2018-05-10T08:00:00Z,,p7,pay,e7,860975,24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet\n",
        encoding="utf-8",
    )

    (data_dir / "observations.csv").write_text(
        "DATE,PATIENT,ENCOUNTER,CODE,DESCRIPTION,VALUE,UNITS,TYPE\n"
        "2018-05-11T00:01:00Z,p1,e1b,4548-4,Hemoglobin A1c,5.8,%,numeric\n"
        "2018-06-11T08:00:00Z,p2,e2b,4548-4,Hemoglobin A1c,8.0,%,numeric\n"
        "2018-05-10T23:59:59Z,p3,e3b,4548-4,Hemoglobin A1c,6.5,%,numeric\n"  # same calendar day!
        "2018-05-15T08:00:00Z,p4,e4b,4548-4,Hemoglobin A1c,5.7,%,numeric\n"  # exact boundary!
        "2018-05-15T08:00:00Z,p5,e5b,4548-4,Hemoglobin A1c,7.1,%,numeric\n"
        "2018-05-05T08:00:00Z,p6,e6c,4548-4,Hemoglobin A1c,48,mmol/mol,numeric\n"  # ~6.54% after earliest start!
        "2018-06-01T08:00:00Z,p7,e7b,4548-4,Hemoglobin A1c,6.2,%,numeric\n"
        "2018-09-01T08:00:00Z,p7,e7c,4548-4,Hemoglobin A1c,6.9,%,numeric\n",
        encoding="utf-8",
    )

    db_path = tmp_path / "edge.db"
    reports_dir = tmp_path / "reports"
    privacy = PrivacyEngine(secret="test-secret-key-0123456789abcdef")
    run_pipeline(data_dir, db_path, reports_dir, privacy)

    rq = run_research_question(db_path)
    assert rq["answer_distinct_patients"] == 3
    assert rq["edge_cases"]["excluded_under_18"] == 1
    assert rq["edge_cases"]["excluded_same_day_high_hba1c_only"] == 1
    assert rq["edge_cases"]["patients_with_exact_5_7_after"] == 1

    # Check date-shifting invariance with leap-cycle aligned offsets (exact even on 18th birthday)
    # and arbitrary day shifts (note any leap-day boundary flip if patient is exactly 18 on index date)
    inv = verify_date_shifting_invariance(db_path, max_shift_days=365, trials=5, preserve_leap_cycle=True)
    assert inv["baseline_answer"] == 3
    assert inv["invariant"] is True
    assert inv["interval_ordering_invariant"] is True
