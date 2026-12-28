"""Privacy, pseudonymization, PII stripping, and k-anonymity enforcement tests."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from api.routes import create_app
from core.config import Settings
from core.ingestion import run_pipeline
from core.privacy import PrivacyEngine


def _build_synthetic_cohort(tmp_path: Path, count: int) -> tuple[Path, Path, Path]:
    data_dir = tmp_path / "synthetic"
    data_dir.mkdir(parents=True, exist_ok=True)
    patients_rows = [
        f"raw-uuid-{i:04d},1975-03-15,,999-00-{i:04d},PatientFirst{i},PatientLast{i},{i} Secret Ave"
        for i in range(count)
    ]
    cond_rows = [f"2010-01-01,,raw-uuid-{i:04d},enc-{i},44054006,Diabetes" for i in range(count)]
    med_rows = [
        f"2018-01-10T09:00:00Z,,raw-uuid-{i:04d},pay-1,enc-{i},860975,24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"
        for i in range(count)
    ]
    obs_rows = [
        f"2018-05-20T12:00:00Z,raw-uuid-{i:04d},enc-{i},4548-4,Hemoglobin A1c,6.5,%,numeric"
        for i in range(count)
    ]

    (data_dir / "patients.csv").write_text(
        "Id,BIRTHDATE,DEATHDATE,SSN,FIRST,LAST,ADDRESS\n" + "\n".join(patients_rows) + "\n",
        encoding="utf-8",
    )
    (data_dir / "conditions.csv").write_text(
        "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION\n" + "\n".join(cond_rows) + "\n",
        encoding="utf-8",
    )
    (data_dir / "medications.csv").write_text(
        "START,STOP,PATIENT,PAYER,ENCOUNTER,CODE,DESCRIPTION\n" + "\n".join(med_rows) + "\n",
        encoding="utf-8",
    )
    (data_dir / "observations.csv").write_text(
        "DATE,PATIENT,ENCOUNTER,CODE,DESCRIPTION,VALUE,UNITS,TYPE\n" + "\n".join(obs_rows) + "\n",
        encoding="utf-8",
    )
    return data_dir, tmp_path / "cliniq.db", tmp_path / "reports"


def test_deterministic_hmac_pseudonymization() -> None:
    p1 = PrivacyEngine(secret="secret-alpha-0123456789abcdef")
    p2 = PrivacyEngine(secret="secret-alpha-0123456789abcdef")
    p3 = PrivacyEngine(secret="secret-bravo-0123456789abcdef")

    token1 = p1.pseudonymize_patient("abc-123-raw-id")
    token2 = p2.pseudonymize_patient("abc-123-raw-id")
    token3 = p3.pseudonymize_patient("abc-123-raw-id")

    assert token1.startswith("PT_")
    assert token1 == token2
    assert token1 != token3
    assert "abc-123-raw-id" not in token1


def test_no_raw_pii_in_sqlite_or_audit_report(tmp_path: Path) -> None:
    data_dir, db_path, reports_dir = _build_synthetic_cohort(tmp_path, count=5)
    privacy = PrivacyEngine(secret="test-secret-key-0123456789abcdef")
    run_pipeline(data_dir, db_path, reports_dir, privacy)

    conn = sqlite3.connect(str(db_path))
    cols = [r[1] for r in conn.execute("PRAGMA table_info(patients)").fetchall()]
    for forbidden in ["SSN", "FIRST", "LAST", "ADDRESS", "ssn", "first", "last", "address"]:
        assert forbidden not in cols

    ids = [r[0] for r in conn.execute("SELECT patient_id FROM patients").fetchall()]
    assert all(pid.startswith("PT_") for pid in ids)
    assert all("raw-uuid" not in pid for pid in ids)
    conn.close()

    audit_text = (reports_dir / "audit_report.json").read_text(encoding="utf-8")
    assert "raw-uuid-0000" not in audit_text
    assert "PatientFirst0" not in audit_text
    assert "PatientLast0" not in audit_text
    assert "Secret Ave" not in audit_text
    assert "999-00-0000" not in audit_text


def test_api_enforces_minimum_cohort_size_10(tmp_path: Path) -> None:
    # Build cohort of 9 patients (strictly below 10 -> MUST be rejected!)
    data_dir, db_path, reports_dir = _build_synthetic_cohort(tmp_path / "small", count=9)
    privacy = PrivacyEngine(secret="test-secret-key-0123456789abcdef")
    run_pipeline(data_dir, db_path, reports_dir, privacy)

    cfg = Settings(
        db_path=db_path,
        reports_dir=reports_dir,
        min_cohort_size=10,
        chunk_size=1000,
        secret_key_file=tmp_path / ".key",
    )
    client = TestClient(create_app(cfg))

    r_small = client.post("/api/v1/query", json={"condition_code": "44054006"})
    assert r_small.status_code == 403
    body = r_small.json()
    assert body["detail"]["error"] == "SMALL_CELL_SUPPRESSION"
    assert "9" not in json.dumps(body)  # Must not leak exact suppressed count!

    # Now build cohort of 12 patients (>= 10 -> MUST succeed!)
    data_dir2, db_path2, reports_dir2 = _build_synthetic_cohort(tmp_path / "large", count=12)
    run_pipeline(data_dir2, db_path2, reports_dir2, privacy)
    cfg2 = Settings(
        db_path=db_path2,
        reports_dir=reports_dir2,
        min_cohort_size=10,
        chunk_size=1000,
        secret_key_file=tmp_path / ".key",
    )
    client2 = TestClient(create_app(cfg2))
    r_ok = client2.post("/api/v1/query", json={"condition_code": "44054006"})
    assert r_ok.status_code == 200
    assert r_ok.json()["distinct_patient_count"] == 12
    assert r_ok.json()["individual_records_returned"] is False

    # Also verify differencing analysis documentation endpoint
    r_diff = client2.get("/api/v1/privacy/differencing-analysis")
    assert r_diff.status_code == 200
    assert len(r_diff.json()["proposed_safeguards"]) >= 3
