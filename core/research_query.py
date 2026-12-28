"""Exact clinical research query engine and date-shifting invariance verification."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List

from core.config import (
    HBA1C_LOINC_CODE,
    HBA1C_THRESHOLD_PCT,
    METFORMIN_GENERIC_NAME,
    MIN_ADULT_AGE,
    T2D_SNOMED_CODE,
)
from core.normalization import calculate_calendar_age

RESEARCH_QUESTION = (
    "How many patients aged 18 or over when they started metformin, "
    "with type 2 diabetes, had at least one HbA1c above 5.7% after their first metformin date?"
)


def _connect_readonly(db_path: Path) -> sqlite3.Connection:
    if not db_path.is_file():
        raise FileNotFoundError(
            f"Warehouse database not found at {db_path}. Run the ingestion pipeline first."
        )
    conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def run_research_question(db_path: Path) -> Dict[str, Any]:
    """Execute the exact Problem 3 research query against the pseudonymized SQLite warehouse.

    Rules enforced strictly:
      1. Type 2 diabetes via SNOMED code 44054006 (any diagnosis date).
      2. All metformin medication records (normalized generic_name = 'metformin').
      3. Earliest calendar START date of any metformin record per patient.
      4. Completed calendar age on that first metformin date using patient's birth_date.
      5. Include only patients aged >= 18 on that date.
      6. HbA1c observations via LOINC code 4548-4 (normalized unit '%').
      7. Strictly greater than 5.7%.
      8. Strictly later calendar day than first metformin date (obs_date > first_metformin_date).
      9. Count DISTINCT qualifying patients.
    """
    conn = _connect_readonly(db_path)
    try:
        # Step 1: Total patients & Type 2 diabetes (44054006)
        total_patients = conn.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
        t2d_patients = {
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT patient_id FROM conditions WHERE code = ?",
                (T2D_SNOMED_CODE,),
            )
        }

        # Step 2 & 3: Earliest metformin START calendar date per patient
        first_met_rows = conn.execute(
            """
            SELECT m.patient_id, MIN(m.start_date) AS first_met_date, p.birth_date
            FROM medications m
            JOIN patients p ON p.patient_id = m.patient_id
            WHERE m.generic_name = ?
            GROUP BY m.patient_id, p.birth_date
            """,
            (METFORMIN_GENERIC_NAME,),
        ).fetchall()

        metformin_count = len(first_met_rows)

        # Intersect with T2D (any diagnosis date)
        t2d_and_metformin: Dict[str, Dict[str, Any]] = {}
        for row in first_met_rows:
            pid = row["patient_id"]
            if pid in t2d_patients:
                age = calculate_calendar_age(row["birth_date"], row["first_met_date"])
                t2d_and_metformin[pid] = {
                    "first_met_date": row["first_met_date"],
                    "birth_date": row["birth_date"],
                    "age_at_first_metformin": age,
                }

        # Step 4 & 5: Age >= 18 on first metformin date
        adults: Dict[str, Dict[str, Any]] = {
            pid: info
            for pid, info in t2d_and_metformin.items()
            if info["age_at_first_metformin"] >= MIN_ADULT_AGE
        }
        excluded_under_18 = len(t2d_and_metformin) - len(adults)

        # Step 6, 7 & 8: HbA1c (LOINC 4548-4), unit '%', value > 5.7, strictly later calendar day
        a1c_rows = conn.execute(
            """
            SELECT patient_id, obs_date, value_numeric
            FROM observations
            WHERE code = ?
              AND unit_normalized = '%'
              AND value_numeric IS NOT NULL
            """,
            (HBA1C_LOINC_CODE,),
        ).fetchall()

        pts_any_a1c = set()
        pts_same_day_a1c = set()
        pts_same_day_high_only_check = set()
        pts_later_a1c = set()
        pts_later_eq_threshold = set()
        qualifying_patients = set()
        qualifying_a1c_values: List[float] = []
        qualifying_ages: List[int] = []
        days_to_first_elevated: List[int] = []
        first_elevated_delta_map: Dict[str, int] = {}

        for row in a1c_rows:
            pid = row["patient_id"]
            info = adults.get(pid)
            if info is None:
                continue
            pts_any_a1c.add(pid)
            obs_date = row["obs_date"]
            first_met = info["first_met_date"]
            val = float(row["value_numeric"])

            if obs_date == first_met:
                pts_same_day_a1c.add(pid)
                if val > HBA1C_THRESHOLD_PCT:
                    pts_same_day_high_only_check.add(pid)
            elif obs_date > first_met:
                pts_later_a1c.add(pid)
                if val == HBA1C_THRESHOLD_PCT:
                    pts_later_eq_threshold.add(pid)
                if val > HBA1C_THRESHOLD_PCT:
                    qualifying_patients.add(pid)
                    qualifying_a1c_values.append(val)
                    delta = (
                        date.fromisoformat(obs_date) - date.fromisoformat(first_met)
                    ).days
                    prev = first_elevated_delta_map.get(pid)
                    if prev is None or delta < prev:
                        first_elevated_delta_map[pid] = delta

        for pid in qualifying_patients:
            qualifying_ages.append(adults[pid]["age_at_first_metformin"])
            days_to_first_elevated.append(first_elevated_delta_map[pid])

        same_day_only_excluded = len(pts_same_day_high_only_check - qualifying_patients)

        # Aggregate age bands (no small cells revealed in API; safe bands for dashboard)
        age_bands = {
            "18-29": sum(1 for a in qualifying_ages if 18 <= a <= 29),
            "30-39": sum(1 for a in qualifying_ages if 30 <= a <= 39),
            "40-49": sum(1 for a in qualifying_ages if 40 <= a <= 49),
            "50-59": sum(1 for a in qualifying_ages if 50 <= a <= 59),
            "60+": sum(1 for a in qualifying_ages if a >= 60),
        }

        hba1c_bands = {
            "5.8-6.4%": sum(1 for v in qualifying_a1c_values if 5.7 < v < 6.5),
            "6.5-7.4%": sum(1 for v in qualifying_a1c_values if 6.5 <= v < 7.5),
            "7.5-8.4%": sum(1 for v in qualifying_a1c_values if 7.5 <= v < 8.5),
            "8.5%+": sum(1 for v in qualifying_a1c_values if v >= 8.5),
        }

        return {
            "research_question": RESEARCH_QUESTION,
            "answer_distinct_patients": len(qualifying_patients),
            "criteria": {
                "diabetes_snomed_code": T2D_SNOMED_CODE,
                "medication_generic_name": METFORMIN_GENERIC_NAME,
                "min_age_at_first_metformin": MIN_ADULT_AGE,
                "hba1c_loinc_code": HBA1C_LOINC_CODE,
                "hba1c_unit": "%",
                "hba1c_threshold_strictly_above": HBA1C_THRESHOLD_PCT,
                "temporal_rule": "obs_date > first_metformin_date (strictly later calendar day)",
            },
            "funnel": [
                {"stage": "Total Patients in Warehouse", "count": total_patients},
                {"stage": "Type 2 Diabetes (SNOMED 44054006)", "count": len(t2d_patients)},
                {"stage": "Any Metformin Prescription", "count": metformin_count},
                {"stage": "Both T2D & Metformin", "count": len(t2d_and_metformin)},
                {"stage": "Aged >= 18 at First Metformin", "count": len(adults)},
                {"stage": "Any HbA1c (LOINC 4548-4)", "count": len(pts_any_a1c)},
                {"stage": "HbA1c Strictly After First Metformin", "count": len(pts_later_a1c)},
                {"stage": "Qualifying: HbA1c > 5.7% After First Metformin", "count": len(qualifying_patients)},
            ],
            "edge_cases": {
                "excluded_under_18": excluded_under_18,
                "patients_with_same_day_hba1c": len(pts_same_day_a1c),
                "excluded_same_day_high_hba1c_only": same_day_only_excluded,
                "patients_with_exact_5_7_after": len(pts_later_eq_threshold),
                "total_qualifying_elevated_hba1c_tests": len(qualifying_a1c_values),
            },
            "aggregate_stats": {
                "qualifying_age_min": min(qualifying_ages) if qualifying_ages else None,
                "qualifying_age_max": max(qualifying_ages) if qualifying_ages else None,
                "qualifying_age_avg": round(sum(qualifying_ages) / len(qualifying_ages), 1)
                if qualifying_ages
                else None,
                "elevated_hba1c_min": round(min(qualifying_a1c_values), 2)
                if qualifying_a1c_values
                else None,
                "elevated_hba1c_max": round(max(qualifying_a1c_values), 2)
                if qualifying_a1c_values
                else None,
                "elevated_hba1c_avg": round(sum(qualifying_a1c_values) / len(qualifying_a1c_values), 2)
                if qualifying_a1c_values
                else None,
                "median_days_to_first_elevated": sorted(days_to_first_elevated)[
                    len(days_to_first_elevated) // 2
                ]
                if days_to_first_elevated
                else None,
                "age_bands_qualifying": age_bands,
                "hba1c_bands_elevated_tests": hba1c_bands,
            },
        }
    finally:
        conn.close()


def _shift_iso(iso_date: str, days: int) -> str:
    return (date.fromisoformat(iso_date) + timedelta(days=days)).isoformat()


def verify_date_shifting_invariance(
    db_path: Path,
    max_shift_days: int = 365,
    trials: int = 3,
    preserve_leap_cycle: bool = False,
) -> Dict[str, Any]:
    """Verify that shifting every calendar date of each patient by the same integer offset
    preserves the exact research query answer and all pairwise calendar-day orderings.

    Note: Uses deterministic per-patient offsets derived via SHA-256 (never modifies DB).
    When ``preserve_leap_cycle=True``, offsets are multiples of 1,461 days (4-year Gregorian cycle)
    so even exact 18th-birthday boundary patients cannot flip age due to crossing a leap day.
    """
    conn = _connect_readonly(db_path)
    try:
        t2d_patients = {
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT patient_id FROM conditions WHERE code = ?",
                (T2D_SNOMED_CODE,),
            )
        }
        first_met_rows = conn.execute(
            """
            SELECT m.patient_id, MIN(m.start_date) AS first_met_date, p.birth_date
            FROM medications m
            JOIN patients p ON p.patient_id = m.patient_id
            WHERE m.generic_name = ?
            GROUP BY m.patient_id, p.birth_date
            """,
            (METFORMIN_GENERIC_NAME,),
        ).fetchall()

        cohort = [
            (r["patient_id"], r["birth_date"], r["first_met_date"])
            for r in first_met_rows
            if r["patient_id"] in t2d_patients
        ]
        a1c_by_patient: Dict[str, List[tuple[str, float]]] = {}
        for r in conn.execute(
            """
            SELECT patient_id, obs_date, value_numeric
            FROM observations
            WHERE code = ? AND unit_normalized = '%' AND value_numeric IS NOT NULL
            """,
            (HBA1C_LOINC_CODE,),
        ):
            a1c_by_patient.setdefault(r["patient_id"], []).append(
                (r["obs_date"], float(r["value_numeric"]))
            )

        def _compute(shift_fn) -> tuple[int, bool]:
            qualified = 0
            interval_ok = True
            for pid, birth, first_met in cohort:
                offset = shift_fn(pid)
                s_birth = _shift_iso(birth, offset)
                s_met = _shift_iso(first_met, offset)
                for obs_d, _val in a1c_by_patient.get(pid, []):
                    if (obs_d > first_met) != (_shift_iso(obs_d, offset) > s_met):
                        interval_ok = False
                if calculate_calendar_age(s_birth, s_met) < MIN_ADULT_AGE:
                    continue
                if any(
                    _shift_iso(obs_d, offset) > s_met and val > HBA1C_THRESHOLD_PCT
                    for obs_d, val in a1c_by_patient.get(pid, [])
                ):
                    qualified += 1
            return qualified, interval_ok

        baseline, _ = _compute(lambda _pid: 0)
        trial_results: List[Dict[str, Any]] = []
        all_match = True
        all_intervals_ok = True
        for t in range(1, trials + 1):
            def _offset_for(pid: str, trial_num: int = t) -> int:
                h = hashlib.sha256(f"shift:{trial_num}:{pid}".encode("utf-8")).digest()
                raw = int.from_bytes(h[:4], "big")
                if preserve_leap_cycle:
                    # Shift by {-3, -2, -1, 0, +1, +2, +3} full 4-year cycles (1,461 days each)
                    cycle = (raw % 7) - 3
                    return cycle * 1461
                return (raw % (2 * max_shift_days + 1)) - max_shift_days

            shifted_count, interval_ok = _compute(_offset_for)
            matched = shifted_count == baseline
            if not matched:
                all_match = False
            if not interval_ok:
                all_intervals_ok = False
            trial_results.append(
                {
                    "trial": t,
                    "shift_range_days": "[-4383, +4383] (1461-day leap-aligned)"
                    if preserve_leap_cycle
                    else f"[-{max_shift_days}, +{max_shift_days}]",
                    "shifted_answer": shifted_count,
                    "interval_ordering_preserved": interval_ok,
                    "matches_baseline": matched,
                }
            )

        return {
            "baseline_answer": baseline,
            "invariant": all_match,
            "interval_ordering_invariant": all_intervals_ok,
            "trials": trial_results,
            "note": (
                "Shifting all dates of a patient by the same integer offset preserves "
                "all pairwise calendar-day orderings (obs_date > first_metformin_date) "
                "and adult age qualification (note: patients born exactly 18 years prior "
                "can shift ±1 day across a leap-day count change unless leap-cycle aligned)."
            ),
        }
    finally:
        conn.close()
