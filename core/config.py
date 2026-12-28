"""Centralized configuration for CLINIQ loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# Official clinical coding constants for the primary research question
T2D_SNOMED_CODE = "44054006"
HBA1C_LOINC_CODE = "4548-4"
HBA1C_THRESHOLD_PCT = 5.7
MIN_ADULT_AGE = 18
METFORMIN_GENERIC_NAME = "metformin"

# Privacy and ingestion defaults
DEFAULT_MIN_COHORT_SIZE = 10
DEFAULT_CHUNK_SIZE = 150_000

REQUIRED_FILES = {
    "patients": "patients.csv",
    "conditions": "conditions.csv",
    "medications": "medications.csv",
    "observations": "observations.csv",
}

REQUIRED_COLUMNS = {
    "patients": ["Id", "BIRTHDATE"],
    "conditions": ["START", "PATIENT", "CODE", "DESCRIPTION"],
    "medications": ["START", "PATIENT", "CODE", "DESCRIPTION"],
    "observations": ["DATE", "PATIENT", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"],
}


@dataclass(frozen=True)
class Settings:
    """Runtime settings for CLINIQ."""

    db_path: Path
    reports_dir: Path
    min_cohort_size: int
    chunk_size: int
    secret_key_file: Path

    @classmethod
    def from_env(cls) -> "Settings":
        db_raw = os.getenv("CLINIQ_DB_PATH", "cliniq.db")
        reports_raw = os.getenv("CLINIQ_REPORTS_DIR", "reports")
        db_path = Path(db_raw) if Path(db_raw).is_absolute() else PROJECT_ROOT / db_raw
        reports_dir = (
            Path(reports_raw)
            if Path(reports_raw).is_absolute()
            else PROJECT_ROOT / reports_raw
        )
        min_cohort = int(os.getenv("CLINIQ_MIN_COHORT_SIZE", str(DEFAULT_MIN_COHORT_SIZE)))
        if min_cohort < 10:
            # Enforce minimum privacy floor unless explicitly bypassed in unit test helpers.
            min_cohort = DEFAULT_MIN_COHORT_SIZE
        chunk_size = max(1_000, int(os.getenv("CLINIQ_CHUNK_SIZE", str(DEFAULT_CHUNK_SIZE))))
        return cls(
            db_path=db_path,
            reports_dir=reports_dir,
            min_cohort_size=min_cohort,
            chunk_size=chunk_size,
            secret_key_file=PROJECT_ROOT / ".cliniq_local_key",
        )
