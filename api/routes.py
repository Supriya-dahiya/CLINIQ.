"""FastAPI aggregate-only clinical query API enforcing k>=10 small-cell suppression.

Security guarantees:
- NEVER returns individual patient rows, patient IDs, names, or raw identifiers.
- Rejects ANY aggregate query whose distinct patient count is strictly below ``min_cohort_size`` (10).
- Returns human-readable validation messages without disclosing suppressed counts.
- Documents differencing attacks and concrete proposed safeguards.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from core.audit import load_latest_audit_report
from core.config import Settings
from core.normalization import normalize_generic_medication_name
from core.privacy import suppress_invariance_result, suppress_research_result
from core.research_query import run_research_question, verify_date_shifting_invariance

DIFFERENCING_ATTACK_DOCS: Dict[str, Any] = {
    "threat_name": "Differencing (Reconstruction) Attack via Repeated Aggregate Queries",
    "summary": (
        "Even when an API suppresses small counts (< 10) and never returns individual records, "
        "an adversary can issue two slightly different large-cohort queries whose set difference "
        "isolates a single individual."
    ),
    "concrete_example": [
        "Query A: count(patients with Diabetes AND age >= 18) -> returns 382 (allowed, >= 10).",
        "Query B: count(patients with Diabetes AND age >= 18 AND NOT (zip_prefix = '017' AND gender = 'F')) -> returns 381 (allowed, >= 10).",
        "Attacker computes A - B = 1, successfully inferring that exactly 1 female adult in that area has diabetes — bypassing the < 10 floor!",
    ],
    "proposed_safeguards": [
        {
            "safeguard": "Query Delta & Overlap Auditing",
            "description": "Log normalized query predicates per user session and block query pairs whose symmetric difference is smaller than k (10).",
        },
        {
            "safeguard": "Differential Privacy (DP) Noise",
            "description": "Add calibrated Laplace or Gaussian noise to returned counts and track a per-user privacy budget (epsilon accountant).",
        },
        {
            "safeguard": "Controlled Rounding / Bucketing",
            "description": "Round counts to the nearest multiple of 5 (or 10) so exact single-person subtractions become noisy and unreliable.",
        },
        {
            "safeguard": "Attribute Restriction & Predicate Whitelisting",
            "description": "Restrict filters to broad clinical codes and age bands rather than high-cardinality combinations (exact birth dates, exact timestamps).",
        },
        {
            "safeguard": "Rate Limiting & RBAC",
            "description": "Enforce authenticated researcher roles, strict rate limits, and automated anomaly alerts for repetitive near-duplicate queries.",
        },
    ],
}


class AggregateQueryRequest(BaseModel):
    """Structured aggregate-count query across diagnosis, medication, and lab criteria."""

    condition_code: Optional[str] = Field(
        default=None,
        description="SNOMED condition code (e.g., '44054006' for Type 2 Diabetes).",
        examples=["44054006"],
    )
    medication_name: Optional[str] = Field(
        default=None,
        description="Medication generic name or description substring (normalized automatically, e.g., 'metformin').",
        examples=["metformin"],
    )
    observation_code: Optional[str] = Field(
        default=None,
        description="LOINC observation code (e.g., '4548-4' for HbA1c).",
        examples=["4548-4"],
    )
    observation_operator: Optional[Literal[">", ">=", "<", "<=", "="]] = Field(
        default=">",
        description="Comparison operator for numeric observation value.",
    )
    observation_value: Optional[float] = Field(
        default=None,
        description="Numeric threshold for the selected observation code (e.g., 5.7).",
        examples=[5.7],
    )
    observation_unit: Optional[str] = Field(
        default=None,
        description="Normalized laboratory unit (e.g., '%').",
        examples=["%"],
    )
    min_age_years: Optional[int] = Field(
        default=None,
        ge=0,
        le=130,
        description="Optional minimum current-cohort age at earliest medication date (if medication given) or latest observation.",
    )


def _enforce_min_cohort(count: int, min_cohort: int, context: str = "query") -> None:
    """Reject counts below the privacy floor without disclosing the exact suppressed value."""
    if count < min_cohort:
        raise HTTPException(
            status_code=403,
            detail={
                "error": "SMALL_CELL_SUPPRESSION",
                "message": (
                    f"Result suppressed to protect patient privacy: this {context} returned "
                    f"fewer than {min_cohort} distinct patients. Broaden your criteria and try again."
                ),
                "min_cohort_size": min_cohort,
            },
        )


def _get_ro_connection(db_path: Path) -> sqlite3.Connection:
    if not db_path.is_file():
        raise HTTPException(
            status_code=503,
            detail={
                "error": "WAREHOUSE_NOT_READY",
                "message": "Clinical warehouse database has not been generated yet. Run the ingestion pipeline first.",
            },
        )
    return sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    """Create and configure the CLINIQ FastAPI application."""
    cfg = settings or Settings.from_env()

    app = FastAPI(
        title="CLINIQ — Privacy-First Clinical Query API",
        description=(
            "Aggregate-only clinical research API. Individual patient records are never returned, "
            f"and any query matching fewer than {cfg.min_cohort_size} distinct patients is rejected."
        ),
        version="1.0.0",
    )

    @app.get("/api/v1/health", tags=["System"])
    def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "service": "CLINIQ Query API",
            "database_ready": cfg.db_path.is_file(),
            "min_cohort_size": cfg.min_cohort_size,
            "individual_records_exposed": False,
        }

    @app.get("/api/v1/research-question", tags=["Research"])
    def research_question() -> Dict[str, Any]:
        if not cfg.db_path.is_file():
            raise HTTPException(
                status_code=503,
                detail={
                    "error": "WAREHOUSE_NOT_READY",
                    "message": "Run `python main.py ingest <dataset_folder>` to populate the warehouse first.",
                },
            )
        result = run_research_question(cfg.db_path)
        _enforce_min_cohort(
            result["answer_distinct_patients"],
            cfg.min_cohort_size,
            context="research question",
        )
        # Apply shared small-cell suppression across ALL aggregate counts (< min_cohort_size -> "<10")
        result = suppress_research_result(result, cfg.min_cohort_size)
        result["privacy_note"] = (
            f"Aggregate counts strictly enforce minimum cohort threshold (k >= {cfg.min_cohort_size}). "
            f"Any count below {cfg.min_cohort_size} is displayed as '<{cfg.min_cohort_size}'. "
            "No individual patient records or identifiers are exposed."
        )
        return result

    @app.post("/api/v1/query", tags=["Aggregate Queries"])
    def aggregate_query(req: AggregateQueryRequest) -> Dict[str, Any]:
        if not req.condition_code and not req.medication_name and not req.observation_code:
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "MISSING_CRITERIA",
                    "message": (
                        "Provide at least one filter criterion: condition_code, medication_name, "
                        "or observation_code."
                    ),
                },
            )
        if req.observation_value is not None and not req.observation_code:
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "MISSING_OBSERVATION_CODE",
                    "message": "observation_code is required when specifying observation_value.",
                },
            )
        if req.observation_unit is not None and not req.observation_code:
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "MISSING_OBSERVATION_CODE",
                    "message": "observation_code is required when specifying observation_unit.",
                },
            )

        op_map = {">": ">", ">=": ">=", "<": "<", "<=": "<=", "=": "="}
        sql_op = op_map.get(req.observation_operator or ">", ">")

        ctes: List[str] = []
        joins: List[str] = []
        params: List[Any] = []
        applied_filters: Dict[str, Any] = {}

        if req.condition_code:
            code = req.condition_code.strip()
            applied_filters["condition_code"] = code
            ctes.append(
                "cond_pts AS (SELECT DISTINCT patient_id FROM conditions WHERE code = ?)"
            )
            params.append(code)
            joins.append("INNER JOIN cond_pts ON cond_pts.patient_id = p.patient_id")

        if req.medication_name:
            norm_med = normalize_generic_medication_name(req.medication_name)
            if not norm_med:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "error": "INVALID_MEDICATION_NAME",
                        "message": "medication_name cannot be blank.",
                    },
                )
            applied_filters["medication_generic_name"] = norm_med
            ctes.append(
                """
                med_pts AS (
                    SELECT patient_id, MIN(start_date) AS first_med_date
                    FROM medications
                    WHERE generic_name = ?
                    GROUP BY patient_id
                )
                """
            )
            params.append(norm_med)
            joins.append("INNER JOIN med_pts ON med_pts.patient_id = p.patient_id")

        if req.observation_code:
            obs_code = req.observation_code.strip()
            obs_where = ["code = ?"]
            params.append(obs_code)
            applied_filters["observation_code"] = obs_code

            if req.observation_unit:
                obs_where.append("unit_normalized = ?")
                params.append(req.observation_unit.strip())
                applied_filters["observation_unit"] = req.observation_unit.strip()

            if req.observation_value is not None:
                obs_where.append(f"value_numeric IS NOT NULL AND value_numeric {sql_op} ?")
                params.append(float(req.observation_value))
                applied_filters["observation_condition"] = f"{sql_op} {req.observation_value}"

            ctes.append(
                f"obs_pts AS (SELECT DISTINCT patient_id FROM observations WHERE {' AND '.join(obs_where)})"
            )
            joins.append("INNER JOIN obs_pts ON obs_pts.patient_id = p.patient_id")

        where_outer = ""
        if req.min_age_years is not None:
            applied_filters["min_age_years"] = req.min_age_years
            if req.medication_name:
                # Calendar age on earliest matching medication date
                where_outer = (
                    "WHERE (CAST(strftime('%Y', med_pts.first_med_date) AS INTEGER) "
                    "- CAST(strftime('%Y', p.birth_date) AS INTEGER) "
                    "- (strftime('%m-%d', med_pts.first_med_date) < strftime('%m-%d', p.birth_date))) >= ?"
                )
                params.append(req.min_age_years)
            else:
                # Reference age relative to 2021-07-24 (max dataset observation) if no med anchor
                where_outer = (
                    "WHERE (CAST(strftime('%Y', COALESCE(p.death_date, date('now'))) AS INTEGER) "
                    "- CAST(strftime('%Y', p.birth_date) AS INTEGER) "
                    "- (strftime('%m-%d', COALESCE(p.death_date, date('now'))) < strftime('%m-%d', p.birth_date))) >= ?"
                )
                params.append(req.min_age_years)

        sql = (
            f"WITH {', '.join(ctes)} "
            f"SELECT COUNT(DISTINCT p.patient_id) FROM patients p "
            f"{' '.join(joins)} {where_outer}"
        )

        conn = _get_ro_connection(cfg.db_path)
        try:
            distinct_count = int(conn.execute(sql, params).fetchone()[0])
        finally:
            conn.close()

        _enforce_min_cohort(distinct_count, cfg.min_cohort_size, context="aggregate query")

        return {
            "distinct_patient_count": distinct_count,
            "filters_applied": applied_filters,
            "min_cohort_size": cfg.min_cohort_size,
            "individual_records_returned": False,
        }

    @app.get("/api/v1/counts/conditions", tags=["Aggregate Queries"])
    def top_conditions(limit: int = Query(default=15, ge=1, le=50)) -> Dict[str, Any]:
        conn = _get_ro_connection(cfg.db_path)
        try:
            rows = conn.execute(
                """
                SELECT code, description, COUNT(DISTINCT patient_id) AS patient_count
                FROM conditions
                GROUP BY code, description
                HAVING COUNT(DISTINCT patient_id) >= ?
                ORDER BY patient_count DESC
                LIMIT ?
                """,
                (cfg.min_cohort_size, limit),
            ).fetchall()
        finally:
            conn.close()
        return {
            "min_cohort_size": cfg.min_cohort_size,
            "items": [
                {"code": r[0], "description": r[1], "distinct_patients": int(r[2])}
                for r in rows
            ],
        }

    @app.get("/api/v1/counts/medications", tags=["Aggregate Queries"])
    def top_medications(limit: int = Query(default=15, ge=1, le=50)) -> Dict[str, Any]:
        conn = _get_ro_connection(cfg.db_path)
        try:
            rows = conn.execute(
                """
                SELECT generic_name, COUNT(DISTINCT patient_id) AS patient_count, COUNT(*) AS record_count
                FROM medications
                GROUP BY generic_name
                HAVING COUNT(DISTINCT patient_id) >= ?
                ORDER BY patient_count DESC
                LIMIT ?
                """,
                (cfg.min_cohort_size, limit),
            ).fetchall()
        finally:
            conn.close()
        return {
            "min_cohort_size": cfg.min_cohort_size,
            "items": [
                {
                    "generic_name": r[0],
                    "distinct_patients": int(r[1]),
                    "prescription_records": int(r[2]),
                }
                for r in rows
            ],
        }

    @app.get("/api/v1/audit/summary", tags=["Audit"])
    def audit_summary() -> Dict[str, Any]:
        report = load_latest_audit_report(cfg.reports_dir)
        if not report:
            raise HTTPException(
                status_code=404,
                detail={
                    "error": "AUDIT_NOT_FOUND",
                    "message": "No audit report found. Run the ingestion pipeline first.",
                },
            )
        return {
            "run_id": report["run_id"],
            "status": report["status"],
            "finished_at_utc": report["finished_at_utc"],
            "duration_seconds": report["duration_seconds"],
            "privacy": report["privacy"],
            "summary": report["summary"],
        }

    @app.get("/api/v1/privacy/differencing-analysis", tags=["Privacy & Security"])
    def differencing_analysis() -> Dict[str, Any]:
        return DIFFERENCING_ATTACK_DOCS

    @app.get("/api/v1/privacy/date-shifting-invariance", tags=["Privacy & Security"])
    def date_shifting_invariance() -> Dict[str, Any]:
        if not cfg.db_path.is_file():
            raise HTTPException(
                status_code=503,
                detail={
                    "error": "WAREHOUSE_NOT_READY",
                    "message": "Run the ingestion pipeline first.",
                },
            )
        result = verify_date_shifting_invariance(cfg.db_path)
        _enforce_min_cohort(result["baseline_answer"], cfg.min_cohort_size, context="invariance check")
        return suppress_invariance_result(result, cfg.min_cohort_size)

    return app


app = create_app()
