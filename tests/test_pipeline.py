"""Pipeline ingestion, normalization, deduplication, and audit tests."""

from __future__ import annotations

from pathlib import Path
import sqlite3

import pytest

from core.ingestion import run_pipeline
from core.normalization import (
    convert_hba1c_to_percent,
    normalize_calendar_date,
    normalize_generic_medication_name,
    normalize_lab_unit,
)
from core.privacy import PrivacyEngine
from core.validation import SchemaValidationError


def _write_csv(path: Path, header: str, rows: list[str]) -> None:
    content = "\n".join([header] + rows) + "\n"
    path.write_text(content, encoding="utf-8")


def test_date_normalization_preserves_calendar_day() -> None:
    iso, err = normalize_calendar_date("2020-12-31T23:59:59Z")
    assert iso == "2020-12-31"
    assert err is None

    iso2, err2 = normalize_calendar_date("2021/01/05")
    assert iso2 == "2021-01-05"
    assert err2 is None

    iso3, err3 = normalize_calendar_date("03/14/2019")
    assert iso3 == "2019-03-14"
    assert err3 is None


def test_medication_generic_normalization() -> None:
    assert (
        normalize_generic_medication_name(
            "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"
        )
        == "metformin"
    )
    assert normalize_generic_medication_name("Glucophage XR 500 mg") == "metformin"
    assert normalize_generic_medication_name("lisinopril 10 MG Oral Tablet") == "lisinopril"
    assert normalize_generic_medication_name("Warfarin Sodium 5 MG Oral Tablet") == "warfarin sodium"


def test_lab_unit_normalization_and_ifcc_conversion() -> None:
    unit, changed, err = normalize_lab_unit("ng/dl", obs_code="3024-7", obs_type="numeric")
    assert unit == "ng/dL" and changed is True and err is None

    unit2, changed2, err2 = normalize_lab_unit("K/uL", obs_code="26515-7", obs_type="numeric")
    assert unit2 == "10*3/uL" and changed2 is True and err2 is None

    # Text observations may have empty units
    unit3, _, err3 = normalize_lab_unit("", obs_code="8302-2", obs_type="text")
    assert unit3 is None and err3 is None

    # IFCC 48 mmol/mol ~= 6.54% NGSP
    pct = convert_hba1c_to_percent(48.0, "mmol/mol")
    assert 6.5 <= pct <= 6.6


def test_missing_required_file_raises_schema_error(tmp_path: Path) -> None:
    privacy = PrivacyEngine(secret="test-secret-key-0123456789abcdef")
    with pytest.raises(SchemaValidationError):
        run_pipeline(
            dataset_folder=tmp_path,
            db_path=tmp_path / "test.db",
            reports_dir=tmp_path / "reports",
            privacy=privacy,
        )


def test_pipeline_deduplicates_and_rejects_stop_before_start(tmp_path: Path) -> None:
    data_dir = tmp_path / "dataset"
    data_dir.mkdir()

    _write_csv(
        data_dir / "patients.csv",
        "Id,BIRTHDATE,DEATHDATE,SSN,FIRST,LAST,ADDRESS",
        ["p-001,1980-05-10,,999-11-2222,Alice,Synthetic,123 Main St"],
    )
    _write_csv(
        data_dir / "conditions.csv",
        "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION",
        ["2015-01-01,,p-001,e-1,44054006,Diabetes"],
    )
    _write_csv(
        data_dir / "medications.csv",
        "START,STOP,PATIENT,PAYER,ENCOUNTER,CODE,DESCRIPTION",
        [
            "2018-06-01T10:00:00Z,2018-05-01T10:00:00Z,p-001,pay-1,e-1,855332,Warfarin Sodium 5 MG Oral Tablet",
            "2018-06-01T10:00:00Z,,p-001,pay-1,e-1,860975,24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet",
        ],
    )
    _write_csv(
        data_dir / "observations.csv",
        "DATE,PATIENT,ENCOUNTER,CODE,DESCRIPTION,VALUE,UNITS,TYPE",
        [
            "2018-07-01T08:00:00Z,p-001,e-2,4548-4,Hemoglobin A1c,6.4,%,numeric",
            "2018-07-01T08:00:00Z,p-001,e-2,4548-4,Hemoglobin A1c,6.4,%,numeric",
        ],
    )

    db_path = tmp_path / "cliniq.db"
    reports_dir = tmp_path / "reports"
    privacy = PrivacyEngine(secret="test-secret-key-0123456789abcdef")

    report = run_pipeline(data_dir, db_path, reports_dir, privacy)
    assert report.tables["medications"].accepted_rows == 1
    assert report.tables["medications"].rejected_rows == 1
    assert report.tables["medications"].rejection_reasons["INVALID_DATE_RANGE"] == 1
    assert report.tables["observations"].accepted_rows == 1
    assert report.tables["observations"].duplicate_rows == 1
    assert (reports_dir / "audit_report.json").is_file()

    # Verify normalized generic name stored cleanly
    conn = sqlite3.connect(str(db_path))
    generic = conn.execute("SELECT generic_name FROM medications").fetchone()[0]
    conn.close()
    assert generic == "metformin"
