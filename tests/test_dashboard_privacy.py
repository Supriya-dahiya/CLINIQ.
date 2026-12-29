"""Automated privacy & small-cell suppression tests for dashboard, charts, and API parity."""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from api.routes import create_app
from core.config import PROJECT_ROOT, Settings
from core.privacy import (
    suppress_audit_report,
    suppress_count,
    suppress_invariance_result,
    suppress_research_result,
)
from core.research_query import run_research_question
from dashboard.components import (
    chart_acceptance_donut,
    chart_cohort_funnel,
    chart_horizontal_bars,
    chart_table_volumes,
)


def test_suppress_count_boundary() -> None:
    assert suppress_count(0, 10) == "<10"
    assert suppress_count(1, 10) == "<10"
    assert suppress_count(4, 10) == "<10"
    assert suppress_count(7, 10) == "<10"
    assert suppress_count(9, 10) == "<10"
    assert suppress_count(10, 10) == 10
    assert suppress_count(66, 10) == 66
    assert suppress_count(True, 10) is True  # booleans are not aggregate counts


def test_suppress_research_result_does_not_mutate_input() -> None:
    raw = {
        "answer_distinct_patients": 66,
        "funnel": [
            {"stage": "Total", "count": 100},
            {"stage": "Small", "count": 6},
        ],
        "edge_cases": {
            "excluded_under_18": 0,
            "patients_with_same_day_hba1c": 17,
            "excluded_same_day_high_hba1c_only": 4,
            "patients_with_exact_5_7_after": 31,
            "total_qualifying_elevated_hba1c_tests": 658,
        },
        "aggregate_stats": {
            "age_bands_qualifying": {
                "18-29": 7,
                "30-39": 23,
                "40-49": 31,
                "50-59": 5,
                "60+": 0,
            },
            "hba1c_bands_elevated_tests": {
                "5.8-6.4%": 538,
                "6.5-7.4%": 29,
                "7.5-8.4%": 80,
                "8.5%+": 11,
            },
        },
    }
    safe = suppress_research_result(raw, 10)

    # Original input remains untouched
    assert raw["edge_cases"]["excluded_same_day_high_hba1c_only"] == 4
    assert raw["aggregate_stats"]["age_bands_qualifying"]["18-29"] == 7

    # Answer of 66 preserved; every count < 10 replaced with "<10"
    assert safe["answer_distinct_patients"] == 66
    assert safe["funnel"][0]["count"] == 100
    assert safe["funnel"][1]["count"] == "<10"
    assert safe["edge_cases"]["excluded_under_18"] == "<10"
    assert safe["edge_cases"]["excluded_same_day_high_hba1c_only"] == "<10"
    assert safe["edge_cases"]["patients_with_same_day_hba1c"] == 17
    assert safe["aggregate_stats"]["age_bands_qualifying"] == {
        "18-29": "<10",
        "30-39": 23,
        "40-49": 31,
        "50-59": "<10",
        "60+": "<10",
    }
    assert safe["aggregate_stats"]["hba1c_bands_elevated_tests"]["8.5%+"] == 11


def test_suppress_audit_report_masks_rates_and_small_samples() -> None:
    raw_audit = {
        "run_id": "SYNTH1",
        "status": "SUCCESS",
        "summary": {
            "total_records": 100,
            "accepted_records": 97,
            "rejected_records": 3,
            "duplicate_records": 2,
            "missing_field_cells": 5,
            "acceptance_rate_pct": 97.0,
            "rejection_reasons": {"UNKNOWN_PATIENT_REFERENCE": 3},
            "cleaning_rules_applied": {"DATE_NORMALIZED": 50, "UNIT_NORMALIZED": 4},
            "warnings": {"OBSERVATION_AFTER_DEATHDATE": 1},
        },
        "tables": {
            "observations": {
                "table_name": "observations",
                "total_rows": 100,
                "accepted_rows": 97,
                "rejected_rows": 3,
                "duplicate_rows": 2,
                "acceptance_rate_pct": 97.0,
                "missing_values_by_column": {"UNITS": 5},
                "rejection_reasons": {"UNKNOWN_PATIENT_REFERENCE": 3},
                "cleaning_rules_applied": {"DATE_NORMALIZED": 50},
                "warnings": {"OBSERVATION_AFTER_DEATHDATE": 1},
            }
        },
        "sample_rejections": [
            {
                "table": "observations",
                "row_number": 2,
                "patient_token": "UNKNOWN_REF_ABCD1234",
                "reason_code": "UNKNOWN_PATIENT_REFERENCE",
                "reason_detail": "UNKNOWN_PATIENT_REFERENCE",
            }
        ],
    }

    safe = suppress_audit_report(raw_audit, 10)
    assert safe["summary"]["rejected_records"] == "<10"
    assert safe["summary"]["duplicate_records"] == "<10"
    assert safe["summary"]["missing_field_cells"] == "<10"
    assert safe["summary"]["acceptance_rate_pct"] == "Suppressed (<10 cell)"
    assert safe["summary"]["rejection_reasons"]["UNKNOWN_PATIENT_REFERENCE"] == "<10"
    assert safe["summary"]["cleaning_rules_applied"]["UNIT_NORMALIZED"] == "<10"
    assert safe["summary"]["warnings"]["OBSERVATION_AFTER_DEATHDATE"] == "<10"
    assert safe["tables"]["observations"]["acceptance_rate_pct"] == "Suppressed (<10 cell)"
    assert safe["tables"]["observations"]["missing_values_by_column"]["UNITS"] == "<10"
    # Small rejection sample row must be removed to prevent count recovery by enumeration
    assert safe["sample_rejections"] == []


def test_charts_never_leak_suppressed_values() -> None:
    fig_bars = chart_horizontal_bars(
        ["18-29", "30-39", "40-49", "50-59", "60+"],
        ["<10", 23, 31, "<10", "<10"],
        "Qualifying Patients by Age Band",
    )
    bar_data = json.loads(fig_bars.to_json())
    trace = fig_bars.data[0]
    assert list(trace.x) == [0, 23, 31, 0, 0]
    assert list(trace.text) == ["<10 (suppressed)", "23", "31", "<10 (suppressed)", "<10 (suppressed)"]
    assert "7" not in json.dumps(list(trace.x))
    assert "5" not in json.dumps(list(trace.x))
    assert "<10 (suppressed)" in bar_data["data"][0]["text"]

    fig_donut = chart_acceptance_donut(97, "<10")
    assert len(fig_donut.data) == 0
    assert "suppressed" in fig_donut.layout.annotations[0].text.lower()

    fig_vol = chart_table_volumes(
        {"patients": {"accepted_rows": 3539, "rejected_rows": "<10"}}
    )
    assert list(fig_vol.data[1].y) == [0]
    assert list(fig_vol.data[1].text) == ["<10 (suppressed)"]

    fig_funnel = chart_cohort_funnel(
        [{"stage": "All", "count": 50}, {"stage": "Small", "count": "<10"}]
    )
    assert list(fig_funnel.data[0].x) == [50, 0]
    assert list(fig_funnel.data[0].text) == ["50", "<10 (suppressed)"]


def test_suppress_invariance_result() -> None:
    raw = {
        "baseline_answer": 6,
        "invariant": True,
        "trials": [{"trial": 1, "shifted_answer": 6, "matches_baseline": True}],
    }
    safe = suppress_invariance_result(raw, 10)
    assert safe["baseline_answer"] == "<10"
    assert safe["trials"][0]["shifted_answer"] == "<10"


def test_api_and_dashboard_suppression_parity_on_real_warehouse() -> None:
    """Verify real-dataset parity: answer stays 66, all counts < 10 suppressed on API and UI."""
    db_path = PROJECT_ROOT / "cliniq.db"
    audit_path = PROJECT_ROOT / "reports" / "audit_report.json"
    if not db_path.is_file() or not audit_path.is_file():
        return

    # 1. Verify underlying calculation is untouched (answer = 66)
    raw_rq = run_research_question(db_path)
    assert raw_rq["answer_distinct_patients"] == 66

    # 2. Verify FastAPI applies identical suppression (incl. 0 -> "<10", 4 -> "<10", 7 -> "<10", 5 -> "<10")
    cfg = Settings.from_env()
    client = TestClient(create_app(cfg))
    api_rq = client.get("/api/v1/research-question").json()
    assert api_rq["answer_distinct_patients"] == 66
    assert api_rq["aggregate_stats"]["age_bands_qualifying"] == {
        "18-29": "<10",
        "30-39": 23,
        "40-49": 31,
        "50-59": "<10",
        "60+": "<10",
    }
    assert api_rq["edge_cases"]["excluded_under_18"] == "<10"
    assert api_rq["edge_cases"]["excluded_same_day_high_hba1c_only"] == "<10"

    # 3. Verify all 5 Streamlit pages render cleanly with consistent suppression
    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=30)
    at.run()
    assert not at.exception
    overview_df = at.dataframe[0].value
    assert "<10" in overview_df["Rejected"].tolist()
    assert "<10" in overview_df["Duplicates"].tolist()
    assert "66" in "\n".join(m.value for m in at.markdown)

    # Sidebar radio options include minimalist icons; match by substring
    radio = at.sidebar.radio[0]
    def _go(page_name: str) -> None:
        match = next(opt for opt in radio.options if page_name in opt)
        radio.set_value(match).run()
        assert not at.exception, f"Page {page_name} raised exception: {at.exception}"

    # Page 2: Research Insights
    _go("Research Insights")
    ri_md = "\n".join(m.value for m in at.markdown)
    assert ">66<" in ri_md
    assert "&lt;10" in ri_md
    assert "Same-Day Only Excluded" in ri_md
    # Ensure raw suppressed counts (0, 4, 5, 7) never appear inside KPI values, callouts, or edge-case bullets
    assert "Same-Day Only Excluded</div>" in ri_md
    assert '<div class="cq-kpi-value cq-kpi-value-teal">&lt;10</div>' in ri_md
    assert "boundary rule: <b>&lt;10</b>" in ri_md
    assert "Excluded for age &lt; 18 at first metformin: <b>&lt;10</b>" in ri_md
    assert "Excluded for same-day elevated HbA1c only: <b>&lt;10</b>" in ri_md

    # Page 3: Data Operations
    _go("Data Operations")
    op_hist_df = at.dataframe[1].value
    assert "rejected_records" in op_hist_df.columns
    raw_audit = json.loads(audit_path.read_text(encoding="utf-8"))
    safe_audit = suppress_audit_report(raw_audit, 10)
    assert safe_audit["tables"]["patients"]["rejected_rows"] == "<10"
    assert safe_audit["tables"]["conditions"]["rejected_rows"] == "<10"
    assert safe_audit["tables"]["patients"]["acceptance_rate_pct"] == "Suppressed (<10 cell)"

    # Page 4: Privacy & Security
    _go("Privacy & Security")
    ps_md = "\n".join(m.value for m in at.markdown)
    assert "HMAC-SHA256" in ps_md
    assert "k = 10" in ps_md

    # Page 5: API Documentation
    _go("API Documentation")
    api_md = "\n".join(m.value for m in at.markdown)
    assert "/api/v1/research-question" in api_md
    assert "/api/v1/query" in api_md
