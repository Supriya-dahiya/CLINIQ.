"""Chunked, auditable clinical CSV ingestion pipeline into a pseudonymized SQLite warehouse."""

from __future__ import annotations

import logging
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import pandas as pd

from core.audit import (
    PipelineAuditReport,
    TableAudit,
    save_audit_report_json,
    save_audit_to_sqlite,
    utc_now_iso,
)
from core.config import DEFAULT_CHUNK_SIZE, HBA1C_LOINC_CODE
from core.normalization import (
    convert_hba1c_to_percent,
    normalize_calendar_date,
    normalize_generic_medication_name,
    normalize_lab_unit,
)
from core.privacy import PrivacyEngine
from core.validation import (
    is_blank,
    row_digest,
    validate_dataset_folder,
    validate_numeric_value,
)

logger = logging.getLogger("cliniq.ingestion")

MAX_REJECTION_LOG_ROWS = 5_000
MAX_SAMPLE_REJECTIONS = 250


def _clean_optional_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    if not s or s.lower() in {"nan", "none", "null"}:
        return None
    return s


def _clean_optional_float(value: Any) -> Optional[float]:
    s = _clean_optional_str(value)
    if s is None:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _clean_optional_int(value: Any) -> Optional[int]:
    f = _clean_optional_float(value)
    return int(round(f)) if f is not None else None


def _init_database(conn: sqlite3.Connection) -> None:
    """Create clean pseudonymized warehouse schema."""
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=OFF;")
    conn.execute("PRAGMA cache_size=-64000;")
    conn.execute("PRAGMA temp_store=MEMORY;")

    conn.executescript(
        """
        DROP TABLE IF EXISTS observations;
        DROP TABLE IF EXISTS medications;
        DROP TABLE IF EXISTS conditions;
        DROP TABLE IF EXISTS patients;
        DROP TABLE IF EXISTS audit_rejections;

        CREATE TABLE patients (
            patient_id TEXT PRIMARY KEY,
            birth_date TEXT NOT NULL,
            death_date TEXT,
            gender TEXT,
            race TEXT,
            ethnicity TEXT,
            marital TEXT,
            state TEXT,
            county TEXT,
            healthcare_expenses REAL,
            healthcare_coverage REAL
        );

        CREATE TABLE conditions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id TEXT NOT NULL,
            encounter_id TEXT,
            start_date TEXT NOT NULL,
            stop_date TEXT,
            code TEXT NOT NULL,
            description TEXT NOT NULL,
            FOREIGN KEY (patient_id) REFERENCES patients(patient_id)
        );

        CREATE TABLE medications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id TEXT NOT NULL,
            payer_id TEXT,
            encounter_id TEXT,
            start_date TEXT NOT NULL,
            stop_date TEXT,
            code TEXT NOT NULL,
            description TEXT NOT NULL,
            generic_name TEXT NOT NULL,
            base_cost REAL,
            payer_coverage REAL,
            dispenses INTEGER,
            total_cost REAL,
            reason_code TEXT,
            reason_description TEXT,
            FOREIGN KEY (patient_id) REFERENCES patients(patient_id)
        );

        CREATE TABLE observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id TEXT NOT NULL,
            encounter_id TEXT,
            obs_date TEXT NOT NULL,
            code TEXT NOT NULL,
            description TEXT NOT NULL,
            value_raw TEXT,
            value_numeric REAL,
            unit_raw TEXT,
            unit_normalized TEXT,
            obs_type TEXT,
            FOREIGN KEY (patient_id) REFERENCES patients(patient_id)
        );

        CREATE TABLE audit_rejections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            table_name TEXT NOT NULL,
            row_number INTEGER NOT NULL,
            patient_token TEXT,
            reason_code TEXT NOT NULL,
            reason_detail TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS audit_runs (
            run_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            started_at_utc TEXT NOT NULL,
            finished_at_utc TEXT NOT NULL,
            duration_seconds REAL NOT NULL,
            dataset_folder TEXT NOT NULL,
            total_records INTEGER NOT NULL,
            accepted_records INTEGER NOT NULL,
            rejected_records INTEGER NOT NULL,
            duplicate_records INTEGER NOT NULL,
            report_json TEXT NOT NULL
        );
        """
    )
    conn.commit()


def _create_indexes(conn: sqlite3.Connection) -> None:
    """Create research and API performance indexes after bulk load."""
    conn.executescript(
        """
        CREATE INDEX idx_conditions_code_patient ON conditions(code, patient_id);
        CREATE INDEX idx_conditions_patient ON conditions(patient_id);
        CREATE INDEX idx_medications_generic_patient ON medications(generic_name, patient_id, start_date);
        CREATE INDEX idx_medications_code_patient ON medications(code, patient_id);
        CREATE INDEX idx_observations_code_patient_date ON observations(code, patient_id, obs_date);
        CREATE INDEX idx_observations_patient ON observations(patient_id);
        CREATE INDEX idx_rejections_table_reason ON audit_rejections(table_name, reason_code);
        """
    )
    conn.commit()


def _record_rejection(
    audit: TableAudit,
    rejection_buffer: List[Tuple[str, str, int, str, str, str]],
    sample_rejections: List[Dict[str, Any]],
    run_id: str,
    row_number: int,
    patient_token: str,
    full_reason: str,
) -> None:
    reason_code = full_reason.split(":", 1)[0]
    audit.add_rejection(full_reason)
    if len(rejection_buffer) < MAX_REJECTION_LOG_ROWS:
        rejection_buffer.append(
            (run_id, audit.table_name, row_number, patient_token, reason_code, full_reason)
        )
    if len(sample_rejections) < MAX_SAMPLE_REJECTIONS:
        sample_rejections.append(
            {
                "table": audit.table_name,
                "row_number": row_number,
                "patient_token": patient_token,
                "reason_code": reason_code,
                "reason_detail": full_reason,
            }
        )


def _flush_rejections(
    conn: sqlite3.Connection,
    rejection_buffer: List[Tuple[str, str, int, str, str, str]],
) -> None:
    if not rejection_buffer:
        return
    conn.executemany(
        """
        INSERT INTO audit_rejections (
            run_id, table_name, row_number, patient_token, reason_code, reason_detail
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        rejection_buffer,
    )
    rejection_buffer.clear()


def _ingest_patients(
    path: Path,
    conn: sqlite3.Connection,
    privacy: PrivacyEngine,
    run_id: str,
    rejection_buffer: List[Tuple[str, str, int, str, str, str]],
    sample_rejections: List[Dict[str, Any]],
) -> Tuple[TableAudit, Set[str], Dict[str, str]]:
    """Load, validate, strip PII, and pseudonymize patients.csv."""
    audit = TableAudit(table_name="patients")
    df = pd.read_csv(path, dtype=str, keep_default_na=True)
    audit.total_rows = len(df)
    audit.add_missing(df.isna().sum().to_dict())
    audit.pii_columns_removed = privacy.redact_patient_columns(df.columns)
    audit.add_rule("PII_COLUMNS_STRIPPED", len(audit.pii_columns_removed))

    has_col = set(df.columns)
    seen_digests: Set[bytes] = set()
    valid_raw_ids: Set[str] = set()
    death_dates_by_pseudo: Dict[str, str] = {}
    rows_to_insert: List[Tuple[Any, ...]] = []

    cols_for_hash = list(df.columns)
    df_records = df.where(pd.notna(df), None).to_dict(orient="records")

    for idx, row in enumerate(df_records, start=2):  # 1-indexed CSV with header row 1
        digest = row_digest(row.get(c) or "" for c in cols_for_hash)
        if digest in seen_digests:
            audit.duplicate_rows += 1
            _record_rejection(
                audit, rejection_buffer, sample_rejections, run_id, idx, "PT_DUPLICATE", "DUPLICATE_RECORD"
            )
            continue
        seen_digests.add(digest)

        raw_id = _clean_optional_str(row.get("Id"))
        if raw_id is None:
            _record_rejection(
                audit, rejection_buffer, sample_rejections, run_id, idx, "PT_MISSING", "MISSING_PATIENT_ID"
            )
            continue

        pseudo_id = privacy.pseudonymize_patient(raw_id)
        if raw_id in valid_raw_ids:
            audit.duplicate_rows += 1
            _record_rejection(
                audit, rejection_buffer, sample_rejections, run_id, idx, pseudo_id, "DUPLICATE_PATIENT_ID"
            )
            continue

        birth_raw = row.get("BIRTHDATE")
        birth_iso, birth_err = normalize_calendar_date(birth_raw)
        if birth_err:
            _record_rejection(
                audit, rejection_buffer, sample_rejections, run_id, idx, pseudo_id, birth_err
            )
            continue
        if birth_iso is None:
            _record_rejection(
                audit, rejection_buffer, sample_rejections, run_id, idx, pseudo_id, "MISSING_BIRTHDATE"
            )
            continue
        if birth_raw and str(birth_raw).strip() != birth_iso:
            audit.add_rule("DATE_NORMALIZED", 1)

        death_raw = row.get("DEATHDATE")
        death_iso, death_err = normalize_calendar_date(death_raw)
        if death_err:
            _record_rejection(
                audit, rejection_buffer, sample_rejections, run_id, idx, pseudo_id, f"DEATH_{death_err}"
            )
            continue
        if death_iso and death_raw and str(death_raw).strip() != death_iso:
            audit.add_rule("DATE_NORMALIZED", 1)
        if death_iso and death_iso < birth_iso:
            _record_rejection(
                audit,
                rejection_buffer,
                sample_rejections,
                run_id,
                idx,
                pseudo_id,
                "DEATHDATE_BEFORE_BIRTHDATE",
            )
            continue

        valid_raw_ids.add(raw_id)
        audit.add_rule("PATIENT_PSEUDONYMIZED", 1)
        if death_iso:
            death_dates_by_pseudo[pseudo_id] = death_iso

        rows_to_insert.append(
            (
                pseudo_id,
                birth_iso,
                death_iso,
                _clean_optional_str(row.get("GENDER")) if "GENDER" in has_col else None,
                _clean_optional_str(row.get("RACE")) if "RACE" in has_col else None,
                _clean_optional_str(row.get("ETHNICITY")) if "ETHNICITY" in has_col else None,
                _clean_optional_str(row.get("MARITAL")) if "MARITAL" in has_col else None,
                _clean_optional_str(row.get("STATE")) if "STATE" in has_col else None,
                _clean_optional_str(row.get("COUNTY")) if "COUNTY" in has_col else None,
                _clean_optional_float(row.get("HEALTHCARE_EXPENSES"))
                if "HEALTHCARE_EXPENSES" in has_col
                else None,
                _clean_optional_float(row.get("HEALTHCARE_COVERAGE"))
                if "HEALTHCARE_COVERAGE" in has_col
                else None,
            )
        )

    conn.executemany(
        """
        INSERT INTO patients (
            patient_id, birth_date, death_date, gender, race, ethnicity,
            marital, state, county, healthcare_expenses, healthcare_coverage
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows_to_insert,
    )
    audit.accepted_rows = len(rows_to_insert)
    return audit, valid_raw_ids, death_dates_by_pseudo


def _ingest_conditions(
    path: Path,
    conn: sqlite3.Connection,
    privacy: PrivacyEngine,
    valid_raw_ids: Set[str],
    run_id: str,
    chunk_size: int,
    rejection_buffer: List[Tuple[str, str, int, str, str, str]],
    sample_rejections: List[Dict[str, Any]],
) -> TableAudit:
    audit = TableAudit(table_name="conditions")
    seen_digests: Set[bytes] = set()
    row_num = 1

    for chunk in pd.read_csv(path, dtype=str, chunksize=chunk_size, keep_default_na=True):
        audit.total_rows += len(chunk)
        audit.add_missing(chunk.isna().sum().to_dict())
        cols = list(chunk.columns)
        has_stop = "STOP" in chunk.columns
        has_enc = "ENCOUNTER" in chunk.columns
        records = chunk.where(pd.notna(chunk), None).to_dict(orient="records")
        batch: List[Tuple[Any, ...]] = []

        for row in records:
            row_num += 1
            digest = row_digest(row.get(c) or "" for c in cols)
            if digest in seen_digests:
                audit.duplicate_rows += 1
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, "PT_DUPLICATE", "DUPLICATE_RECORD"
                )
                continue
            seen_digests.add(digest)

            raw_patient = _clean_optional_str(row.get("PATIENT"))
            if raw_patient is None:
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, "PT_MISSING", "MISSING_PATIENT_REF"
                )
                continue
            if raw_patient not in valid_raw_ids:
                _record_rejection(
                    audit,
                    rejection_buffer,
                    sample_rejections,
                    run_id,
                    row_num,
                    privacy.pseudonymize_unknown_ref(raw_patient),
                    "UNKNOWN_PATIENT_REFERENCE",
                )
                continue
            pseudo_id = privacy.pseudonymize_patient(raw_patient)

            start_raw = row.get("START")
            start_iso, start_err = normalize_calendar_date(start_raw)
            if start_err:
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, pseudo_id, start_err
                )
                continue
            if start_iso is None:
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, pseudo_id, "MISSING_START_DATE"
                )
                continue
            if start_raw and str(start_raw).strip() != start_iso:
                audit.add_rule("DATE_NORMALIZED", 1)

            stop_iso = None
            if has_stop:
                stop_raw = row.get("STOP")
                stop_iso, stop_err = normalize_calendar_date(stop_raw)
                if stop_err:
                    _record_rejection(
                        audit, rejection_buffer, sample_rejections, run_id, row_num, pseudo_id, f"STOP_{stop_err}"
                    )
                    continue
                if stop_iso and stop_raw and str(stop_raw).strip() != stop_iso:
                    audit.add_rule("DATE_NORMALIZED", 1)
                if stop_iso and stop_iso < start_iso:
                    _record_rejection(
                        audit,
                        rejection_buffer,
                        sample_rejections,
                        run_id,
                        row_num,
                        pseudo_id,
                        f"INVALID_DATE_RANGE:{stop_iso}<{start_iso}",
                    )
                    continue

            code = _clean_optional_str(row.get("CODE"))
            description = _clean_optional_str(row.get("DESCRIPTION"))
            if is_blank(code) or is_blank(description):
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, pseudo_id, "MISSING_CONDITION_CODE_OR_DESC"
                )
                continue

            batch.append(
                (
                    pseudo_id,
                    privacy.pseudonymize_encounter(row.get("ENCOUNTER")) if has_enc else None,
                    start_iso,
                    stop_iso,
                    code,
                    description,
                )
            )

        if batch:
            conn.executemany(
                """
                INSERT INTO conditions (
                    patient_id, encounter_id, start_date, stop_date, code, description
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
            audit.accepted_rows += len(batch)

    return audit


def _ingest_medications(
    path: Path,
    conn: sqlite3.Connection,
    privacy: PrivacyEngine,
    valid_raw_ids: Set[str],
    run_id: str,
    chunk_size: int,
    rejection_buffer: List[Tuple[str, str, int, str, str, str]],
    sample_rejections: List[Dict[str, Any]],
) -> TableAudit:
    audit = TableAudit(table_name="medications")
    seen_digests: Set[bytes] = set()
    generic_cache: Dict[str, str] = {}
    date_cache: Dict[str, Tuple[Optional[str], Optional[str]]] = {}
    row_num = 1

    for chunk in pd.read_csv(path, dtype=str, chunksize=chunk_size, keep_default_na=True):
        audit.total_rows += len(chunk)
        audit.add_missing(chunk.isna().sum().to_dict())
        cols = list(chunk.columns)
        has_stop = "STOP" in chunk.columns
        has_payer = "PAYER" in chunk.columns
        has_enc = "ENCOUNTER" in chunk.columns
        has_base = "BASE_COST" in chunk.columns
        has_cov = "PAYER_COVERAGE" in chunk.columns
        has_disp = "DISPENSES" in chunk.columns
        has_tot = "TOTALCOST" in chunk.columns
        has_rc = "REASONCODE" in chunk.columns
        has_rd = "REASONDESCRIPTION" in chunk.columns

        records = chunk.where(pd.notna(chunk), None).to_dict(orient="records")
        batch: List[Tuple[Any, ...]] = []
        date_norm_count = 0
        med_norm_count = 0

        for row in records:
            row_num += 1
            digest = row_digest(row.get(c) or "" for c in cols)
            if digest in seen_digests:
                audit.duplicate_rows += 1
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, "PT_DUPLICATE", "DUPLICATE_RECORD"
                )
                continue
            seen_digests.add(digest)

            raw_patient = _clean_optional_str(row.get("PATIENT"))
            if raw_patient is None:
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, "PT_MISSING", "MISSING_PATIENT_REF"
                )
                continue
            if raw_patient not in valid_raw_ids:
                _record_rejection(
                    audit,
                    rejection_buffer,
                    sample_rejections,
                    run_id,
                    row_num,
                    privacy.pseudonymize_unknown_ref(raw_patient),
                    "UNKNOWN_PATIENT_REFERENCE",
                )
                continue
            pseudo_id = privacy.pseudonymize_patient(raw_patient)

            start_raw = row.get("START")
            if start_raw is None:
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, pseudo_id, "MISSING_START_DATE"
                )
                continue
            s_key = str(start_raw)
            cached_start = date_cache.get(s_key)
            if cached_start is None:
                cached_start = normalize_calendar_date(s_key)
                if len(date_cache) < 200_000:
                    date_cache[s_key] = cached_start
            start_iso, start_err = cached_start
            if start_err:
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, pseudo_id, start_err
                )
                continue
            if start_iso is None:
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, pseudo_id, "MISSING_START_DATE"
                )
                continue
            if s_key.strip() != start_iso:
                date_norm_count += 1

            stop_iso = None
            if has_stop:
                stop_raw = row.get("STOP")
                if stop_raw is not None:
                    st_key = str(stop_raw)
                    cached_stop = date_cache.get(st_key)
                    if cached_stop is None:
                        cached_stop = normalize_calendar_date(st_key)
                        if len(date_cache) < 200_000:
                            date_cache[st_key] = cached_stop
                    stop_iso, stop_err = cached_stop
                    if stop_err:
                        _record_rejection(
                            audit,
                            rejection_buffer,
                            sample_rejections,
                            run_id,
                            row_num,
                            pseudo_id,
                            f"STOP_{stop_err}",
                        )
                        continue
                    if stop_iso and st_key.strip() != stop_iso:
                        date_norm_count += 1
                    if stop_iso and stop_iso < start_iso:
                        _record_rejection(
                            audit,
                            rejection_buffer,
                            sample_rejections,
                            run_id,
                            row_num,
                            pseudo_id,
                            f"INVALID_DATE_RANGE:{stop_iso}<{start_iso}",
                        )
                        continue

            code = _clean_optional_str(row.get("CODE"))
            description = _clean_optional_str(row.get("DESCRIPTION"))
            if is_blank(code) or is_blank(description):
                _record_rejection(
                    audit,
                    rejection_buffer,
                    sample_rejections,
                    run_id,
                    row_num,
                    pseudo_id,
                    "MISSING_MEDICATION_CODE_OR_DESC",
                )
                continue

            generic_name = generic_cache.get(description)
            if generic_name is None:
                generic_name = normalize_generic_medication_name(description)
                generic_cache[description] = generic_name
            if generic_name != description:
                med_norm_count += 1

            batch.append(
                (
                    pseudo_id,
                    privacy.pseudonymize_payer(row.get("PAYER")) if has_payer else None,
                    privacy.pseudonymize_encounter(row.get("ENCOUNTER")) if has_enc else None,
                    start_iso,
                    stop_iso,
                    code,
                    description,
                    generic_name,
                    _clean_optional_float(row.get("BASE_COST")) if has_base else None,
                    _clean_optional_float(row.get("PAYER_COVERAGE")) if has_cov else None,
                    _clean_optional_int(row.get("DISPENSES")) if has_disp else None,
                    _clean_optional_float(row.get("TOTALCOST")) if has_tot else None,
                    _clean_optional_str(row.get("REASONCODE")) if has_rc else None,
                    _clean_optional_str(row.get("REASONDESCRIPTION")) if has_rd else None,
                )
            )

        audit.add_rule("DATE_NORMALIZED", date_norm_count)
        audit.add_rule("MEDICATION_GENERIC_NORMALIZED", med_norm_count)

        if batch:
            conn.executemany(
                """
                INSERT INTO medications (
                    patient_id, payer_id, encounter_id, start_date, stop_date,
                    code, description, generic_name, base_cost, payer_coverage,
                    dispenses, total_cost, reason_code, reason_description
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
            audit.accepted_rows += len(batch)

    return audit


def _ingest_observations(
    path: Path,
    conn: sqlite3.Connection,
    privacy: PrivacyEngine,
    valid_raw_ids: Set[str],
    death_dates_by_pseudo: Dict[str, str],
    run_id: str,
    chunk_size: int,
    rejection_buffer: List[Tuple[str, str, int, str, str, str]],
    sample_rejections: List[Dict[str, Any]],
) -> TableAudit:
    audit = TableAudit(table_name="observations")
    seen_digests: Set[bytes] = set()
    date_cache: Dict[str, Tuple[Optional[str], Optional[str]]] = {}
    unit_cache: Dict[Tuple[str, str, str], Tuple[Optional[str], bool, Optional[str]]] = {}
    row_num = 1

    # Fast local bindings inside hot loop (~1.48M rows)
    seen_add = seen_digests.add
    p_pseudo = privacy.pseudonymize_patient
    e_pseudo = privacy.pseudonymize_encounter
    u_pseudo = privacy.pseudonymize_unknown_ref
    is_valid_patient = valid_raw_ids.__contains__

    for chunk in pd.read_csv(path, dtype=str, chunksize=chunk_size, keep_default_na=True):
        audit.total_rows += len(chunk)
        audit.add_missing(chunk.isna().sum().to_dict())
        cols = list(chunk.columns)
        has_enc = "ENCOUNTER" in chunk.columns

        # Build fast columnar arrays to avoid per-row dict overhead
        col_arrays = {c: chunk[c].tolist() for c in cols}
        n = len(chunk)
        date_arr = col_arrays["DATE"]
        pat_arr = col_arrays["PATIENT"]
        enc_arr = col_arrays["ENCOUNTER"] if has_enc else None
        code_arr = col_arrays["CODE"]
        desc_arr = col_arrays["DESCRIPTION"]
        val_arr = col_arrays["VALUE"]
        unit_arr = col_arrays["UNITS"]
        type_arr = col_arrays["TYPE"]

        batch: List[Tuple[Any, ...]] = []
        date_norm_count = 0
        unit_norm_count = 0
        hba1c_conv_count = 0
        post_death_count = 0
        all_cols_tuples = zip(*(col_arrays[c] for c in cols))

        for i, row_vals in enumerate(all_cols_tuples):
            row_num += 1
            # NaN in pandas object list is float('nan'); normalize cleanly
            digest = row_digest("" if (v is None or v != v) else v for v in row_vals)
            if digest in seen_digests:
                audit.duplicate_rows += 1
                _record_rejection(
                    audit,
                    rejection_buffer,
                    sample_rejections,
                    run_id,
                    row_num,
                    "PT_DUPLICATE",
                    "DUPLICATE_RECORD",
                )
                continue
            seen_add(digest)

            raw_patient = pat_arr[i]
            if raw_patient is None or raw_patient != raw_patient or not str(raw_patient).strip():
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, "PT_MISSING", "MISSING_PATIENT_REF"
                )
                continue
            raw_p_str = str(raw_patient).strip()
            if not is_valid_patient(raw_p_str):
                _record_rejection(
                    audit,
                    rejection_buffer,
                    sample_rejections,
                    run_id,
                    row_num,
                    u_pseudo(raw_p_str),
                    "UNKNOWN_PATIENT_REFERENCE",
                )
                continue
            pseudo_id = p_pseudo(raw_p_str)

            raw_date = date_arr[i]
            if raw_date is None or raw_date != raw_date or not str(raw_date).strip():
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, pseudo_id, "MISSING_OBS_DATE"
                )
                continue
            d_str = str(raw_date)
            cached_d = date_cache.get(d_str)
            if cached_d is None:
                cached_d = normalize_calendar_date(d_str)
                if len(date_cache) < 250_000:
                    date_cache[d_str] = cached_d
            obs_iso, date_err = cached_d
            if date_err:
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, pseudo_id, date_err
                )
                continue
            if obs_iso is None:
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, pseudo_id, "MISSING_OBS_DATE"
                )
                continue
            if d_str.strip() != obs_iso:
                date_norm_count += 1

            raw_code = code_arr[i]
            raw_desc = desc_arr[i]
            if raw_code is None or raw_code != raw_code or raw_desc is None or raw_desc != raw_desc:
                _record_rejection(
                    audit,
                    rejection_buffer,
                    sample_rejections,
                    run_id,
                    row_num,
                    pseudo_id,
                    "MISSING_OBS_CODE_OR_DESC",
                )
                continue
            code_str = str(raw_code).strip()
            desc_str = str(raw_desc).strip()
            if not code_str or not desc_str:
                _record_rejection(
                    audit,
                    rejection_buffer,
                    sample_rejections,
                    run_id,
                    row_num,
                    pseudo_id,
                    "MISSING_OBS_CODE_OR_DESC",
                )
                continue

            raw_type = type_arr[i]
            type_str = "" if (raw_type is None or raw_type != raw_type) else str(raw_type).strip()
            raw_unit = unit_arr[i]
            unit_str = "" if (raw_unit is None or raw_unit != raw_unit) else str(raw_unit).strip()

            u_key = (unit_str, code_str, type_str)
            cached_u = unit_cache.get(u_key)
            if cached_u is None:
                cached_u = normalize_lab_unit(unit_str, obs_code=code_str, obs_type=type_str)
                unit_cache[u_key] = cached_u
            canonical_unit, was_unit_norm, unit_err = cached_u
            if unit_err:
                _record_rejection(
                    audit, rejection_buffer, sample_rejections, run_id, row_num, pseudo_id, unit_err
                )
                continue
            if was_unit_norm:
                unit_norm_count += 1

            raw_val = val_arr[i]
            val_raw_str = None if (raw_val is None or raw_val != raw_val) else str(raw_val).strip()
            val_num: Optional[float] = None
            if type_str.lower() == "numeric":
                val_num, val_err = validate_numeric_value(val_raw_str)
                if val_err:
                    _record_rejection(
                        audit, rejection_buffer, sample_rejections, run_id, row_num, pseudo_id, val_err
                    )
                    continue
                if code_str == HBA1C_LOINC_CODE and canonical_unit == "mmol/mol":
                    val_num = convert_hba1c_to_percent(val_num, canonical_unit)
                    canonical_unit = "%"
                    hba1c_conv_count += 1

            death_iso = death_dates_by_pseudo.get(pseudo_id)
            if death_iso and obs_iso > death_iso:
                post_death_count += 1

            raw_enc = enc_arr[i] if enc_arr is not None else None
            enc_pseudo = (
                None
                if (raw_enc is None or raw_enc != raw_enc)
                else e_pseudo(str(raw_enc))
            )

            batch.append(
                (
                    pseudo_id,
                    enc_pseudo,
                    obs_iso,
                    code_str,
                    desc_str,
                    val_raw_str,
                    val_num,
                    unit_str or None,
                    canonical_unit,
                    type_str or None,
                )
            )

        audit.add_rule("DATE_NORMALIZED", date_norm_count)
        audit.add_rule("UNIT_NORMALIZED", unit_norm_count)
        audit.add_rule("HBA1C_IFCC_TO_NGSP_CONVERTED", hba1c_conv_count)
        audit.add_warning("OBSERVATION_AFTER_DEATHDATE", post_death_count)

        if batch:
            conn.executemany(
                """
                INSERT INTO observations (
                    patient_id, encounter_id, obs_date, code, description,
                    value_raw, value_numeric, unit_raw, unit_normalized, obs_type
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
            audit.accepted_rows += len(batch)

    return audit


def run_pipeline(
    dataset_folder: Path,
    db_path: Path,
    reports_dir: Path,
    privacy: PrivacyEngine,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    save_reports: bool = True,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> PipelineAuditReport:
    """Execute the full ingestion, cleaning, pseudonymization, and audit pipeline."""

    def _emit(msg: str) -> None:
        logger.info(msg)
        if progress_callback:
            progress_callback(msg)

    t0 = time.perf_counter()
    started_at = utc_now_iso()
    run_id = uuid.uuid4().hex[:12].upper()

    _emit(f"Validating dataset folder: {dataset_folder}")
    files = validate_dataset_folder(dataset_folder)

    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    rejection_buffer: List[Tuple[str, str, int, str, str, str]] = []
    sample_rejections: List[Dict[str, Any]] = []

    try:
        _init_database(conn)

        _emit("Ingesting and pseudonymizing patients.csv...")
        patients_audit, valid_raw_ids, death_dates = _ingest_patients(
            files["patients"], conn, privacy, run_id, rejection_buffer, sample_rejections
        )

        _emit("Ingesting and validating conditions.csv...")
        conditions_audit = _ingest_conditions(
            files["conditions"],
            conn,
            privacy,
            valid_raw_ids,
            run_id,
            chunk_size,
            rejection_buffer,
            sample_rejections,
        )

        _emit("Ingesting and normalizing medications.csv...")
        medications_audit = _ingest_medications(
            files["medications"],
            conn,
            privacy,
            valid_raw_ids,
            run_id,
            chunk_size,
            rejection_buffer,
            sample_rejections,
        )

        _emit("Ingesting, normalizing, and deduplicating observations.csv...")
        observations_audit = _ingest_observations(
            files["observations"],
            conn,
            privacy,
            valid_raw_ids,
            death_dates,
            run_id,
            chunk_size,
            rejection_buffer,
            sample_rejections,
        )

        _flush_rejections(conn, rejection_buffer)
        _emit("Building SQLite research indexes...")
        _create_indexes(conn)

        duration = time.perf_counter() - t0
        report = PipelineAuditReport(
            run_id=run_id,
            started_at_utc=started_at,
            finished_at_utc=utc_now_iso(),
            duration_seconds=duration,
            dataset_folder=str(dataset_folder.resolve()),
            pseudonym_secret_source=privacy.secret_source,
            pseudonym_key_fingerprint=privacy.fingerprint(),
            tables={
                "patients": patients_audit,
                "conditions": conditions_audit,
                "medications": medications_audit,
                "observations": observations_audit,
            },
            sample_rejections=sample_rejections,
            status="SUCCESS",
        )
        save_audit_to_sqlite(conn, report)
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.commit()
    finally:
        conn.close()

    if save_reports:
        save_audit_report_json(report, reports_dir)

    totals = report.aggregate_totals()
    _emit(
        f"Pipeline complete in {duration:.2f}s — "
        f"{totals['accepted_records']:,} accepted, {totals['rejected_records']:,} rejected, "
        f"{totals['duplicate_records']:,} duplicates."
    )
    return report
