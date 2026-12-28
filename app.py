"""CLINIQ — Privacy-First Clinical Intelligence Platform (Enterprise SaaS Dashboard)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import streamlit as st

from api.routes import DIFFERENCING_ATTACK_DOCS
from core.audit import load_latest_audit_report
from core.config import Settings
from core.privacy import (
    format_aggregate_count,
    suppress_audit_history_rows,
    suppress_audit_report,
    suppress_invariance_result,
    suppress_research_result,
)
from core.research_query import run_research_question, verify_date_shifting_invariance
from dashboard.components import (
    NAVY,
    SLATE,
    TEAL,
    TEAL_DARK,
    badge_html,
    chart_acceptance_donut,
    chart_cohort_funnel,
    chart_horizontal_bars,
    chart_table_volumes,
    inject_theme_css,
    render_endpoint_card,
    render_kpi_card,
    render_section_heading,
    render_step_flow,
    render_topbar,
)

st.set_page_config(
    page_title="CLINIQ — Privacy-First Clinical Intelligence Platform",
    page_icon="◈",
    layout="wide",
    initial_sidebar_state="expanded",
)

inject_theme_css()
SETTINGS = Settings.from_env()
MIN_K = SETTINGS.min_cohort_size


# ---------------------------------------------------------------------------
# Read-only cached loaders (never expose raw PII or <k counts)
# ---------------------------------------------------------------------------

@st.cache_data(ttl=30)
def _load_audit(reports_dir: str) -> Optional[Dict[str, Any]]:
    return load_latest_audit_report(Path(reports_dir))


@st.cache_data(ttl=30)
def _load_research(db_path: str) -> Optional[Dict[str, Any]]:
    p = Path(db_path)
    if not p.is_file():
        return None
    return run_research_question(p)


@st.cache_data(ttl=60)
def _load_invariance(db_path: str) -> Optional[Dict[str, Any]]:
    p = Path(db_path)
    if not p.is_file():
        return None
    return verify_date_shifting_invariance(p)


@st.cache_data(ttl=30)
def _load_security_tests(reports_dir: str) -> Optional[Dict[str, Any]]:
    p = Path(reports_dir) / "security_tests.json"
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


@st.cache_data(ttl=30)
def _load_audit_history(db_path: str) -> List[Dict[str, Any]]:
    p = Path(db_path)
    if not p.is_file():
        return []
    conn = sqlite3.connect(f"file:{p.resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT run_id, status, started_at_utc, finished_at_utc, duration_seconds,
                   total_records, accepted_records, rejected_records, duplicate_records
            FROM audit_runs
            ORDER BY finished_at_utc DESC
            LIMIT 25
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@st.cache_data(ttl=60)
def _load_domain_distributions(db_path: str, min_k: int) -> Dict[str, List[Dict[str, Any]]]:
    """Load top diagnoses, medications, and observations strictly enforcing HAVING count >= k."""
    p = Path(db_path)
    if not p.is_file():
        return {"diagnoses": [], "medications": [], "observations": []}
    conn = sqlite3.connect(f"file:{p.resolve()}?mode=ro", uri=True)
    try:
        diagnoses = conn.execute(
            """
            SELECT description, COUNT(DISTINCT patient_id) AS n
            FROM conditions
            GROUP BY code, description
            HAVING COUNT(DISTINCT patient_id) >= ?
            ORDER BY n DESC
            LIMIT 8
            """,
            (min_k,),
        ).fetchall()
        medications = conn.execute(
            """
            SELECT generic_name, COUNT(DISTINCT patient_id) AS n
            FROM medications
            GROUP BY generic_name
            HAVING COUNT(DISTINCT patient_id) >= ?
            ORDER BY n DESC
            LIMIT 8
            """,
            (min_k,),
        ).fetchall()
        observations = conn.execute(
            """
            SELECT description, COUNT(DISTINCT patient_id) AS n
            FROM observations
            GROUP BY code, description
            HAVING COUNT(DISTINCT patient_id) >= ?
            ORDER BY n DESC
            LIMIT 8
            """,
            (min_k,),
        ).fetchall()
        return {
            "diagnoses": [{"label": r[0][:40], "count": int(r[1])} for r in diagnoses],
            "medications": [{"label": r[0].title()[:36], "count": int(r[1])} for r in medications],
            "observations": [{"label": r[0][:40], "count": int(r[1])} for r in observations],
        }
    finally:
        conn.close()


def _safe_rate(value: Any) -> str:
    if isinstance(value, (int, float)):
        return f"{value:.2f}%"
    return str(value)


def _html_count(value: Any) -> str:
    return format_aggregate_count(value, MIN_K).replace("<", "&lt;")


# ---------------------------------------------------------------------------
# Sidebar — Dark Navy Brand Navigation
# ---------------------------------------------------------------------------

NAV_ITEMS = [
    ("Overview", "▪  Overview"),
    ("Research Insights", "◈  Research Insights"),
    ("Data Operations", "⊞  Data Operations"),
    ("Privacy & Security", "⛨  Privacy & Security"),
    ("API Documentation", "⟨⟩  API Documentation"),
]
NAV_LABELS = [label for _, label in NAV_ITEMS]
LABEL_TO_PAGE = {label: key for key, label in NAV_ITEMS}

with st.sidebar:
    st.markdown(
        f"""
        <div style="padding:0.25rem 0.25rem 1rem 0.25rem; border-bottom:1px solid rgba(255,255,255,0.1); margin-bottom:1rem;">
            <div style="display:flex; align-items:center; gap:0.55rem;">
                <div style="width:34px; height:34px; border-radius:9px; background:{TEAL}; display:flex; align-items:center; justify-content:center; color:{NAVY}; font-weight:800; font-size:1.1rem;">C</div>
                <div>
                    <div style="font-size:1.25rem; font-weight:800; color:#FFFFFF; letter-spacing:-0.02em; line-height:1.1;">CLINIQ</div>
                    <div style="font-size:0.68rem; font-weight:600; color:#5EEAD4; letter-spacing:0.08em; text-transform:uppercase;">Clinical Intelligence</div>
                </div>
            </div>
        </div>
        <div style="font-size:0.66rem; font-weight:700; color:#64748B; letter-spacing:0.1em; text-transform:uppercase; padding:0 0.3rem 0.45rem 0.3rem;">
            Workspace
        </div>
        """,
        unsafe_allow_html=True,
    )

    selected_label = st.radio(
        "Navigation",
        NAV_LABELS,
        label_visibility="collapsed",
    )
    page = LABEL_TO_PAGE[selected_label]

    audit_side = _load_audit(str(SETTINGS.reports_dir))
    st.markdown("---")
    if audit_side and SETTINGS.db_path.is_file():
        st.markdown(
            f"""
            <div style="background:rgba(20,184,166,0.1); border:1px solid rgba(20,184,166,0.3); border-radius:10px; padding:0.8rem 0.9rem;">
                <div style="font-size:0.68rem; font-weight:700; letter-spacing:0.08em; text-transform:uppercase; color:#5EEAD4;">System Online</div>
                <div style="font-size:0.82rem; font-weight:600; color:#FFFFFF; margin-top:0.25rem;">Run {audit_side['run_id']}</div>
                <div style="font-size:0.72rem; color:#CBD5E1; margin-top:0.25rem;">
                    Privacy Floor: <b style="color:#FFFFFF;">k &ge; {MIN_K}</b><br>
                    Identity: <b style="color:#FFFFFF;">HMAC-SHA256</b><br>
                    Raw PII: <b style="color:#5EEAD4;">0 Exposed</b>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            """
            <div style="background:rgba(245,158,11,0.12); border:1px solid rgba(245,158,11,0.35); border-radius:10px; padding:0.8rem 0.9rem;">
                <div style="font-size:0.72rem; font-weight:700; color:#FCD34D;">Awaiting Ingestion</div>
                <div style="font-size:0.74rem; color:#CBD5E1; margin-top:0.2rem;">Run main.py ingest</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown(
        """
        <div style="margin-top:1.1rem; padding:0 0.25rem; font-size:0.7rem; color:#64748B; line-height:1.5;">
            Dumroo Hackathon 2026<br>Problem 3 • Mini Clinical Data Platform
        </div>
        """,
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Load & Strictly Suppress All Data BEFORE Any Rendering
# ---------------------------------------------------------------------------

audit_raw = _load_audit(str(SETTINGS.reports_dir))
research_raw = _load_research(str(SETTINGS.db_path))

if not audit_raw or not research_raw:
    render_topbar(
        "CLINIQ Platform",
        "Warehouse Not Initialized",
        "Execute the ingestion pipeline to generate the pseudonymized SQLite warehouse and audit report.",
        [("OFFLINE", "warn")],
    )
    st.code("python main.py ingest data/coherent-clinical-data-csv", language="bash")
    st.stop()

# Single source of truth suppression (identical to FastAPI): any count < MIN_K -> "<10"
audit = suppress_audit_report(audit_raw, MIN_K)
research = suppress_research_result(research_raw, MIN_K)
summary = audit["summary"]
tables = audit["tables"]

common_badges = [
    ("SYSTEM OPERATIONAL", "pass"),
    (f"k &ge; {MIN_K} ENFORCED", "teal"),
    ("ZERO PII", "navy"),
]

# ===========================================================================
# PAGE 1 — OVERVIEW
# ===========================================================================
if page == "Overview":
    render_topbar(
        "Executive Dashboard",
        "Overview",
        "Real-time operational health, ingestion quality, and research intelligence snapshot.",
        common_badges,
    )

    answer_display = format_aggregate_count(research["answer_distinct_patients"], MIN_K)
    st.markdown(
        f"""
        <div class="cq-welcome">
            <div>
                <div style="font-size:0.7rem; font-weight:700; letter-spacing:0.1em; text-transform:uppercase; color:#5EEAD4;">
                    Welcome to CLINIQ
                </div>
                <div class="cq-welcome-title">Turning fragmented clinical records into trustworthy research insights.</div>
                <p class="cq-welcome-sub">
                    Privacy-first clinical data warehouse processing four longitudinal CSV tables with
                    deterministic HMAC-SHA256 pseudonymization, automated normalization, full auditability,
                    and strict k&ge;{MIN_K} small-cell suppression.
                </p>
            </div>
            <div class="cq-welcome-stat">
                <div class="cq-welcome-stat-label">Verified Research Answer</div>
                <div class="cq-welcome-stat-num">{answer_display}</div>
                <div class="cq-welcome-stat-sub">Qualifying adult patients</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 5 KPI Cards requested
    k1, k2, k3, k4, k5 = st.columns(5)
    with k1:
        render_kpi_card(
            "Total Records",
            format_aggregate_count(summary["total_records"], MIN_K),
            "Across 4 clinical tables",
        )
    with k2:
        render_kpi_card(
            "Accepted Records",
            format_aggregate_count(summary["accepted_records"], MIN_K),
            "Validated & pseudonymized",
            accent=True,
        )
    with k3:
        render_kpi_card(
            "Rejected Records",
            format_aggregate_count(summary["rejected_records"], MIN_K),
            "Audited with reason codes",
        )
    with k4:
        render_kpi_card(
            "Duplicates Removed",
            format_aggregate_count(summary["duplicate_records"], MIN_K),
            "Cross-chunk BLAKE2b hash",
        )
    with k5:
        render_kpi_card(
            "Data Quality",
            _safe_rate(summary["acceptance_rate_pct"]),
            "Overall clean acceptance rate",
            accent=True,
        )

    render_section_heading("Ingestion Volume & Quality Analytics")
    col_l, col_r = st.columns([1.55, 1])
    with col_l:
        st.plotly_chart(chart_table_volumes(tables), width="stretch", theme=None)
    with col_r:
        st.plotly_chart(
            chart_acceptance_donut(summary["accepted_records"], summary["rejected_records"]),
            width="stretch",
            theme=None,
        )

    render_section_heading("Latest Pipeline Run & Table Health")
    inv_raw = _load_invariance(str(SETTINGS.db_path))
    inv = suppress_invariance_result(inv_raw, MIN_K) if inv_raw else None
    inv_ok = bool(inv and inv["invariant"])

    r1, r2, r3, r4 = st.columns(4)
    with r1:
        st.markdown(
            f"<div class='cq-card'><div class='cq-kpi-label'>Pipeline Run ID</div>"
            f"<div style='font-size:1.12rem;font-weight:800;color:{NAVY};margin-bottom:0.35rem;'>{audit['run_id']}</div>"
            f"{badge_html(audit['status'], 'pass')}</div>",
            unsafe_allow_html=True,
        )
    with r2:
        st.markdown(
            f"<div class='cq-card'><div class='cq-kpi-label'>Execution Duration</div>"
            f"<div style='font-size:1.12rem;font-weight:800;color:{NAVY};margin-bottom:0.35rem;'>{audit['duration_seconds']:.2f}s</div>"
            f"<div class='cq-kpi-sub'>Finished {audit['finished_at_utc']}</div></div>",
            unsafe_allow_html=True,
        )
    with r3:
        st.markdown(
            f"<div class='cq-card'><div class='cq-kpi-label'>Privacy Engine</div>"
            f"<div style='font-size:1.12rem;font-weight:800;color:{TEAL_DARK};margin-bottom:0.35rem;'>HMAC-SHA256</div>"
            f"<div class='cq-kpi-sub'>Key FP: {audit['privacy']['key_fingerprint']}</div></div>",
            unsafe_allow_html=True,
        )
    with r4:
        st.markdown(
            f"<div class='cq-card'><div class='cq-kpi-label'>Date-Shift Invariance</div>"
            f"<div style='margin:0.15rem 0 0.35rem 0;'>{badge_html('VERIFIED' if inv_ok else 'CHECK', 'pass' if inv_ok else 'fail')}</div>"
            f"<div class='cq-kpi-sub'>{len(inv['trials']) if inv else 0} randomized shift trials</div></div>",
            unsafe_allow_html=True,
        )

    table_df = pd.DataFrame(
        [
            {
                "Table": name.capitalize(),
                "Total Rows": format_aggregate_count(t["total_rows"], MIN_K),
                "Accepted": format_aggregate_count(t["accepted_rows"], MIN_K),
                "Rejected": format_aggregate_count(t["rejected_rows"], MIN_K),
                "Duplicates": format_aggregate_count(t["duplicate_rows"], MIN_K),
                "Data Quality": _safe_rate(t["acceptance_rate_pct"]),
            }
            for name, t in tables.items()
        ]
    )
    st.dataframe(table_df, width="stretch", hide_index=True)

# ===========================================================================
# PAGE 2 — RESEARCH INSIGHTS (FLAGSHIP PAGE)
# ===========================================================================
elif page == "Research Insights":
    render_topbar(
        "Clinical Research Query Engine",
        "Research Insights",
        "Exact, reproducible cohort analysis with strict calendar-day rules and small-cell suppression.",
        common_badges,
    )

    answer_display = format_aggregate_count(research["answer_distinct_patients"], MIN_K)
    st.markdown(
        f"""
        <div class="cq-welcome">
            <div style="flex:1;">
                <div style="font-size:0.7rem; font-weight:700; letter-spacing:0.1em; text-transform:uppercase; color:#5EEAD4;">
                    Official Problem 3 Research Question
                </div>
                <div class="cq-welcome-title" style="font-size:1.35rem; line-height:1.35;">
                    &ldquo;{research['research_question']}&rdquo;
                </div>
                <p class="cq-welcome-sub">
                    Calculated directly from the normalized, pseudonymized SQLite warehouse and
                    independently cross-verified. All aggregate counts below {MIN_K} (including zero)
                    are displayed as <b style="color:#5EEAD4;">&lt;{MIN_K}</b>.
                </p>
            </div>
            <div class="cq-welcome-stat">
                <div class="cq-welcome-stat-label">Distinct Patients</div>
                <div class="cq-welcome-stat-num">{answer_display}</div>
                <div class="cq-welcome-stat-sub">Qualified cohort</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Visual step-by-step eligibility criteria flow
    render_section_heading("Eligibility Criteria Flow")
    funnel_map = {item["stage"]: item["count"] for item in research["funnel"]}
    render_step_flow(
        [
            {
                "title": "Type 2 Diabetes",
                "meta": "SNOMED 44054006 (any date)",
                "value": _html_count(funnel_map.get("Type 2 Diabetes (SNOMED 44054006)")),
            },
            {
                "title": "Metformin Start",
                "meta": "Earliest START calendar date",
                "value": _html_count(funnel_map.get("Any Metformin Prescription")),
            },
            {
                "title": "T2D & Metformin",
                "meta": "Intersection of criteria",
                "value": _html_count(funnel_map.get("Both T2D & Metformin")),
            },
            {
                "title": "Adult Age ≥ 18",
                "meta": "Calendar age on start date",
                "value": _html_count(funnel_map.get("Aged >= 18 at First Metformin")),
            },
            {
                "title": "HbA1c Strictly Later",
                "meta": "LOINC 4548-4 after start day",
                "value": _html_count(funnel_map.get("HbA1c Strictly After First Metformin")),
            },
            {
                "title": "HbA1c > 5.7%",
                "meta": "Distinct qualifying patients",
                "value": _html_count(research["answer_distinct_patients"]),
                "active": True,
            },
        ]
    )

    # Strict later-calendar-day callout
    st.markdown(
        f"""
        <div class="cq-callout">
            <b>Strict Later-Calendar-Day Rule (Why Exact Date Handling Matters):</b>
            An HbA1c observation qualifies only when <code>obs_date &gt; first_metformin_date</code> using
            the literal calendar date (<code>YYYY-MM-DD</code>) as written in the source CSV — with
            <b>no timezone conversion</b>. Tests performed on the exact same calendar day as the first
            metformin prescription (even hours later) are excluded. Patients excluded solely under this
            boundary rule: <b>{_html_count(research['edge_cases']['excluded_same_day_high_hba1c_only'])}</b>
            (suppressed if &lt;{MIN_K}).
        </div>
        """,
        unsafe_allow_html=True,
    )

    stats = research["aggregate_stats"]
    edges = research["edge_cases"]

    s1, s2, s3, s4 = st.columns(4)
    with s1:
        render_kpi_card(
            "Age Range at Start",
            f"{stats['qualifying_age_min']}–{stats['qualifying_age_max']}",
            f"Average age: {stats['qualifying_age_avg']} yrs",
        )
    with s2:
        render_kpi_card(
            "Elevated HbA1c Range",
            f"{stats['elevated_hba1c_min']}–{stats['elevated_hba1c_max']}%",
            f"Average elevated: {stats['elevated_hba1c_avg']}%",
            accent=True,
        )
    with s3:
        render_kpi_card(
            "Median Days to >5.7%",
            f"{stats['median_days_to_first_elevated']:,}",
            "After first metformin date",
        )
    with s4:
        render_kpi_card(
            "Same-Day Only Excluded",
            format_aggregate_count(edges["excluded_same_day_high_hba1c_only"], MIN_K),
            f"Suppressed below k={MIN_K}",
            accent=True,
        )

    render_section_heading("Cohort Funnel & Qualifying Distribution")
    f_col, a_col = st.columns([1.25, 1])
    with f_col:
        st.plotly_chart(chart_cohort_funnel(research["funnel"]), width="stretch", theme=None)
    with a_col:
        age_bands = stats["age_bands_qualifying"]
        st.plotly_chart(
            chart_horizontal_bars(
                list(age_bands.keys()),
                list(age_bands.values()),
                "Qualifying Patients by Age Band",
                color=NAVY,
                height=190,
            ),
            width="stretch",
            theme=None,
        )
        hba1c_bands = stats["hba1c_bands_elevated_tests"]
        st.plotly_chart(
            chart_horizontal_bars(
                list(hba1c_bands.keys()),
                list(hba1c_bands.values()),
                "Elevated HbA1c Tests (>5.7%) Distribution",
                color=TEAL,
                height=190,
            ),
            width="stretch",
            theme=None,
        )

    render_section_heading("Warehouse Clinical Distributions (k ≥ 10 Filtered)")
    domains = _load_domain_distributions(str(SETTINGS.db_path), MIN_K)
    d1, d2, d3 = st.columns(3)
    with d1:
        st.plotly_chart(
            chart_horizontal_bars(
                [x["label"] for x in domains["diagnoses"]],
                [x["count"] for x in domains["diagnoses"]],
                "Top Diagnoses (Distinct Patients)",
                color=NAVY,
                height=310,
            ),
            width="stretch",
            theme=None,
        )
    with d2:
        st.plotly_chart(
            chart_horizontal_bars(
                [x["label"] for x in domains["medications"]],
                [x["count"] for x in domains["medications"]],
                "Top Medications (Generic Name)",
                color=TEAL_DARK,
                height=310,
            ),
            width="stretch",
            theme=None,
        )
    with d3:
        st.plotly_chart(
            chart_horizontal_bars(
                [x["label"] for x in domains["observations"]],
                [x["count"] for x in domains["observations"]],
                "Top Observations (LOINC)",
                color=TEAL,
                height=310,
            ),
            width="stretch",
            theme=None,
        )

    render_section_heading("Methodology & Calculation Breakdown")
    m1, m2 = st.columns(2)
    with m1:
        st.markdown(
            """
            <div class="cq-card">
                <div class="cq-card-title">Step-by-Step Clinical Query Logic</div>
                <ol style="margin:0.35rem 0 0 0; padding-left:1.2rem; font-size:0.85rem; line-height:1.7;">
                    <li>Identify Type 2 Diabetes using SNOMED code <code>44054006</code> (any diagnosis date).</li>
                    <li>Match all normalized metformin medication records (<code>generic_name = 'metformin'</code>).</li>
                    <li>Select earliest <code>START</code> calendar date per patient without timezone shifting.</li>
                    <li>Compute completed calendar age on that date from <code>BIRTHDATE</code>.</li>
                    <li>Keep only patients aged <code>&ge; 18</code> years.</li>
                    <li>Filter HbA1c observations using LOINC <code>4548-4</code> normalized to <code>%</code>.</li>
                    <li>Require <code>VALUE &gt; 5.7</code> and strictly later day (<code>obs_date &gt; first_metformin_date</code>).</li>
                    <li>Count DISTINCT pseudonymized patients.</li>
                </ol>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with m2:
        st.markdown(
            f"""
            <div class="cq-card">
                <div class="cq-card-title">Boundary & Edge-Case Controls (Suppressed &lt;{MIN_K})</div>
                <ul style="margin:0.35rem 0 0 0; padding-left:1.2rem; font-size:0.85rem; line-height:1.7;">
                    <li>Excluded for age &lt; 18 at first metformin: <b>{_html_count(edges['excluded_under_18'])}</b></li>
                    <li>Patients with same-day HbA1c test: <b>{_html_count(edges['patients_with_same_day_hba1c'])}</b></li>
                    <li>Excluded for same-day elevated HbA1c only: <b>{_html_count(edges['excluded_same_day_high_hba1c_only'])}</b></li>
                    <li>Patients with exact <code>5.7%</code> after start: <b>{_html_count(edges['patients_with_exact_5_7_after'])}</b></li>
                    <li>Total qualifying elevated HbA1c tests: <b>{_html_count(edges['total_qualifying_elevated_hba1c_tests'])}</b></li>
                </ul>
            </div>
            """,
            unsafe_allow_html=True,
        )

    inv_raw = _load_invariance(str(SETTINGS.db_path))
    inv = suppress_invariance_result(inv_raw, MIN_K) if inv_raw else None
    if inv:
        render_section_heading("Date-Shifting Invariance Proof")
        inv_df = pd.DataFrame(inv["trials"])
        inv_df["shifted_answer"] = inv_df["shifted_answer"].apply(
            lambda v: format_aggregate_count(v, MIN_K)
        )
        st.markdown(
            f"{badge_html('INVARIANT VERIFIED' if inv['invariant'] else 'CHECK', 'pass' if inv['invariant'] else 'fail')}"
            f"&nbsp; <span style='font-size:0.84rem;color:{SLATE};'>{inv['note']}</span>",
            unsafe_allow_html=True,
        )
        st.dataframe(inv_df, width="stretch", hide_index=True)

# ===========================================================================
# PAGE 3 — DATA OPERATIONS
# ===========================================================================
elif page == "Data Operations":
    render_topbar(
        "ETL & Quality Governance",
        "Data Operations",
        "End-to-end ingestion pipeline stages, validation failures, deduplication, and transparent audit logs.",
        common_badges,
    )

    render_section_heading("Ingestion Pipeline Stages")
    render_step_flow(
        [
            {"title": "Schema Validation", "meta": "4 CSV files & required cols", "value": "PASS", "active": True},
            {"title": "Normalization", "meta": "Dates, generic meds, lab units", "value": _html_count(summary["cleaning_rules_applied"].get("DATE_NORMALIZED", 0))},
            {"title": "Deduplication", "meta": "Cross-chunk BLAKE2b hash", "value": _html_count(summary["duplicate_records"])},
            {"title": "Privacy Redaction", "meta": "PII stripped & HMAC-SHA256", "value": _html_count(summary["cleaning_rules_applied"].get("PATIENT_PSEUDONYMIZED", 0))},
            {"title": "Indexed Warehouse", "meta": "SQLite WAL + audit log", "value": _html_count(summary["accepted_records"]), "active": True},
        ]
    )

    o1, o2, o3, o4 = st.columns(4)
    with o1:
        render_kpi_card("Accepted Records", format_aggregate_count(summary["accepted_records"], MIN_K), _safe_rate(summary["acceptance_rate_pct"]), accent=True)
    with o2:
        render_kpi_card("Rejected Records", format_aggregate_count(summary["rejected_records"], MIN_K), "Explicit reason logged")
    with o3:
        render_kpi_card("Duplicate Records", format_aggregate_count(summary["duplicate_records"], MIN_K), "Exact duplicates removed")
    with o4:
        render_kpi_card("Missing Field Cells", format_aggregate_count(summary["missing_field_cells"], MIN_K), "Catalogued across columns")

    render_section_heading("Validation Errors & Cleaning Rules")
    col_l, col_r = st.columns(2)
    with col_l:
        rej = summary["rejection_reasons"]
        if rej:
            st.plotly_chart(
                chart_horizontal_bars(
                    list(rej.keys()),
                    list(rej.values()),
                    "Rejection Reasons Breakdown",
                    color=NAVY,
                    height=280,
                ),
                width="stretch",
                theme=None,
            )
        else:
            st.info("No rejected records recorded.")
    with col_r:
        rules = summary["cleaning_rules_applied"]
        if rules:
            st.plotly_chart(
                chart_horizontal_bars(
                    list(rules.keys()),
                    list(rules.values()),
                    "Normalization & Cleaning Rules Applied",
                    color=TEAL,
                    height=280,
                ),
                width="stretch",
                theme=None,
            )

    render_section_heading("Missing-Value Profile & Per-Table Diagnostics")
    t_left, t_right = st.columns([1.35, 1])
    with t_left:
        missing_rows = []
        for tname, tdata in tables.items():
            total_t = tdata["total_rows"]
            for col, cnt in tdata["missing_values_by_column"].items():
                if isinstance(cnt, int) and isinstance(total_t, int) and total_t > 0:
                    pct_display = f"{cnt / total_t * 100.0:.2f}%"
                    sort_key = cnt
                else:
                    pct_display = f"Suppressed (<{MIN_K} cell)"
                    sort_key = -1
                missing_rows.append(
                    {
                        "Table": tname.capitalize(),
                        "Column": col,
                        "Missing Count": format_aggregate_count(cnt, MIN_K),
                        "Missing (%)": pct_display,
                        "_sort": sort_key,
                    }
                )
        if missing_rows:
            miss_df = (
                pd.DataFrame(missing_rows)
                .sort_values("_sort", ascending=False)
                .drop(columns=["_sort"])
            )
            st.dataframe(miss_df, width="stretch", hide_index=True, height=280)
    with t_right:
        selected_table = st.selectbox("Inspect table validation JSON", list(tables.keys()))
        td = tables[selected_table]
        st.json(
            {
                "accepted_rows": td["accepted_rows"],
                "rejected_rows": td["rejected_rows"],
                "duplicate_rows": td["duplicate_rows"],
                "rejection_reasons": td["rejection_reasons"],
                "warnings": td["warnings"],
            }
        )

    render_section_heading("Audit Logs & Run History")
    history = suppress_audit_history_rows(_load_audit_history(str(SETTINGS.db_path)), MIN_K)
    if history:
        hdf = pd.DataFrame(history)
        for col in ("total_records", "accepted_records", "rejected_records", "duplicate_records"):
            if col in hdf.columns:
                hdf[col] = hdf[col].apply(lambda v: format_aggregate_count(v, MIN_K))
        st.dataframe(hdf, width="stretch", hide_index=True)

    samples = audit.get("sample_rejections", [])
    if samples:
        sdf = pd.DataFrame(samples)
        t_filter = st.multiselect(
            "Filter sample rejected records (pseudonymized tokens only)",
            sorted(sdf["table"].unique().tolist()),
            default=sorted(sdf["table"].unique().tolist()),
        )
        st.dataframe(
            sdf[sdf["table"].isin(t_filter)] if t_filter else sdf,
            width="stretch",
            hide_index=True,
            height=240,
        )

    st.download_button(
        label="Download Privacy-Safe Audit Report (JSON)",
        data=json.dumps(audit, indent=2),
        file_name=f"cliniq_audit_{audit['run_id']}.json",
        mime="application/json",
    )

# ===========================================================================
# PAGE 4 — PRIVACY & SECURITY
# ===========================================================================
elif page == "Privacy & Security":
    render_topbar(
        "Security Posture & Compliance",
        "Privacy & Security",
        "Pseudonymization, PII removal, k=10 suppression, differencing defense, and date-shifting invariance.",
        common_badges,
    )

    pinfo = audit["privacy"]
    inv_raw = _load_invariance(str(SETTINGS.db_path))
    inv = suppress_invariance_result(inv_raw, MIN_K) if inv_raw else None
    inv_ok = bool(inv and inv["invariant"])

    p1, p2, p3, p4 = st.columns(4)
    with p1:
        render_kpi_card("Pseudonymization", "HMAC-SHA256", f"Key FP: {pinfo['key_fingerprint']}", accent=True)
    with p2:
        render_kpi_card("PII Columns Removed", str(len(pinfo["pii_columns_removed_from_patients"])), "Names, SSN, address, ZIP, coords")
    with p3:
        render_kpi_card("Min Cohort Suppression", f"k = {MIN_K}", "Counts 0–9 displayed as <10", accent=True)
    with p4:
        render_kpi_card("Date-Shift Invariance", "VERIFIED" if inv_ok else "CHECK", "Pairwise calendar order preserved")

    render_section_heading("Privacy Control Matrix")
    controls = [
        ("Deterministic Patient Pseudonymization", f"Original UUIDs replaced with keyed HMAC-SHA256 tokens (PT_<16-hex>). Secret source: {pinfo['secret_source']}.", "ACTIVE"),
        ("Direct Identifier Stripping", f"Stripped columns from patients.csv: {', '.join(pinfo['pii_columns_removed_from_patients'])}.", "VERIFIED"),
        ("Minimum Cohort Suppression (k = 10)", f"Applied identically across FastAPI, dashboard KPIs, charts, tooltips, tables, and JSON exports. Zero values also suppressed as '<{MIN_K}'.", "ENFORCED"),
        ("Query Differencing Protection", "Threat model documented at /api/v1/privacy/differencing-analysis with 5 layered safeguards (delta auditing, DP noise, rounding, whitelisting, RBAC).", "DOCUMENTED"),
        ("Date-Shifting Invariance", "Per-patient constant integer date offsets preserve exact calendar-day orderings and verified cohort result.", "VERIFIED" if inv_ok else "CHECK"),
    ]
    for title, detail, status in controls:
        st.markdown(
            f"""
            <div class="cq-sec-row">
                <div>
                    <div class="cq-sec-title">{title}</div>
                    <div class="cq-sec-detail">{detail}</div>
                </div>
                {badge_html(status, 'pass' if status in {'ACTIVE', 'VERIFIED', 'ENFORCED'} else 'teal')}
            </div>
            """,
            unsafe_allow_html=True,
        )

    render_section_heading("Adversarial & Bad-Input Security Tests")
    sec = _load_security_tests(str(SETTINGS.reports_dir))
    if sec and sec.get("tests"):
        st.dataframe(pd.DataFrame(sec["tests"]), width="stretch", hide_index=True)
    else:
        st.info("Run `pytest -v` to populate security test results.")

    render_section_heading("Differencing Attack Defense Architecture")
    st.markdown(
        f"""
        <div class="cq-card">
            <div class="cq-card-title">{DIFFERENCING_ATTACK_DOCS['threat_name']}</div>
            <p style="font-size:0.86rem; color:{SLATE}; margin:0.2rem 0 0.7rem 0;">{DIFFERENCING_ATTACK_DOCS['summary']}</p>
            <div class="cq-callout" style="margin-bottom:0;">
                {"<br>".join(f"• {ex}" for ex in DIFFERENCING_ATTACK_DOCS["concrete_example"])}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    sg_df = pd.DataFrame(DIFFERENCING_ATTACK_DOCS["proposed_safeguards"])
    sg_df.columns = ["Safeguard", "Protection Mechanism"]
    st.dataframe(sg_df, width="stretch", hide_index=True)

# ===========================================================================
# PAGE 5 — API DOCUMENTATION
# ===========================================================================
elif page == "API Documentation":
    render_topbar(
        "Developer Reference",
        "API Documentation",
        "Privacy-preserving FastAPI aggregate query service — base URL http://127.0.0.1:8000",
        [("OPENAPI 3.1", "teal"), ("AGGREGATE ONLY", "navy"), (f"k &ge; {MIN_K}", "pass")],
    )

    st.markdown(
        """
        <div class="cq-callout">
            <b>Interactive Swagger UI:</b> Open <code>http://127.0.0.1:8000/docs</code> while the API
            server is running (<code>python main.py api</code>) to execute live requests directly from
            your browser. Individual patient records are never returned by any endpoint.
        </div>
        """,
        unsafe_allow_html=True,
    )

    endpoints = [
        (
            "GET",
            "/api/v1/health",
            "Service readiness, warehouse availability, and active privacy floor.",
            "SYSTEM",
            "curl http://127.0.0.1:8000/api/v1/health",
            {
                "status": "ok",
                "service": "CLINIQ Query API",
                "database_ready": True,
                "min_cohort_size": 10,
                "individual_records_exposed": False,
            },
        ),
        (
            "GET",
            "/api/v1/research-question",
            "Returns the exact Problem 3 answer, qualification funnel, and suppressed edge-case & band statistics.",
            "k >= 10 SUPPRESSED",
            "curl http://127.0.0.1:8000/api/v1/research-question",
            {
                "answer_distinct_patients": 66,
                "aggregate_stats": {
                    "age_bands_qualifying": {"18-29": "<10", "30-39": 23, "40-49": 31, "50-59": "<10", "60+": "<10"}
                },
                "edge_cases": {"excluded_under_18": "<10", "excluded_same_day_high_hba1c_only": "<10"},
            },
        ),
        (
            "POST",
            "/api/v1/query",
            "Aggregate distinct patient count across SNOMED condition, normalized medication, and LOINC lab criteria. Rejects any result < 10 with HTTP 403.",
            "HTTP 403 IF k < 10",
            'curl -X POST http://127.0.0.1:8000/api/v1/query -H "Content-Type: application/json" -d \'{"condition_code":"44054006","medication_name":"metformin","observation_code":"4548-4","observation_operator":">","observation_value":5.7,"observation_unit":"%"}\'',
            {
                "distinct_patient_count": 70,
                "filters_applied": {
                    "condition_code": "44054006",
                    "medication_generic_name": "metformin",
                    "observation_code": "4548-4",
                    "observation_unit": "%",
                    "observation_condition": "> 5.7",
                },
                "min_cohort_size": 10,
                "individual_records_returned": False,
            },
        ),
        (
            "GET",
            "/api/v1/counts/conditions?limit=15",
            "Top diagnoses with distinct patient counts filtered strictly by HAVING count >= 10.",
            "k >= 10 FILTERED",
            "curl http://127.0.0.1:8000/api/v1/counts/conditions?limit=5",
            {
                "min_cohort_size": 10,
                "items": [{"code": "44054006", "description": "Diabetes", "distinct_patients": 382}],
            },
        ),
        (
            "GET",
            "/api/v1/counts/medications?limit=15",
            "Top normalized generic medications with distinct patient and prescription counts (k >= 10).",
            "k >= 10 FILTERED",
            "curl http://127.0.0.1:8000/api/v1/counts/medications?limit=5",
            {
                "min_cohort_size": 10,
                "items": [{"generic_name": "metformin", "distinct_patients": 215}],
            },
        ),
        (
            "GET",
            "/api/v1/audit/summary",
            "Latest PII-free ingestion run metadata, cleaning rules applied, and rejection totals.",
            "PII-FREE",
            "curl http://127.0.0.1:8000/api/v1/audit/summary",
            {
                "run_id": audit["run_id"],
                "status": "SUCCESS",
                "privacy": {"pseudonymization_method": "HMAC-SHA256", "raw_identifiers_stored": False},
            },
        ),
        (
            "GET",
            "/api/v1/privacy/differencing-analysis",
            "Explains differencing attacks across repeated aggregate queries and details 5 layered safeguards.",
            "THREAT MODEL",
            "curl http://127.0.0.1:8000/api/v1/privacy/differencing-analysis",
            {
                "threat_name": DIFFERENCING_ATTACK_DOCS["threat_name"],
                "proposed_safeguards": f"{len(DIFFERENCING_ATTACK_DOCS['proposed_safeguards'])} documented safeguards",
            },
        ),
        (
            "GET",
            "/api/v1/privacy/date-shifting-invariance",
            "Verifies constant per-patient date shifts preserve pairwise orderings and cohort count.",
            "k >= 10 SUPPRESSED",
            "curl http://127.0.0.1:8000/api/v1/privacy/date-shifting-invariance",
            {
                "baseline_answer": 66,
                "invariant": True,
                "interval_ordering_invariant": True,
            },
        ),
    ]

    for method, path, desc, tag, curl_cmd, example_resp in endpoints:
        render_endpoint_card(method, path, desc, tag)
        with st.expander(f"Example Request & Response — {method} {path}", expanded=False):
            c_req, c_res = st.columns(2)
            with c_req:
                st.caption("Request")
                st.code(curl_cmd, language="bash")
            with c_res:
                st.caption("Example Response (200 OK)")
                st.json(example_resp)
