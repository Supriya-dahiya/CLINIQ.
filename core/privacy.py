"""Privacy engine providing deterministic HMAC-SHA256 pseudonymization and PII stripping."""

from __future__ import annotations

import copy
import hashlib
import hmac
import os
import secrets
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

# Direct identifiers in Synthea patients.csv that must never leave internal ingestion memory.
PATIENT_PII_COLUMNS: List[str] = [
    "SSN",
    "DRIVERS",
    "PASSPORT",
    "PREFIX",
    "FIRST",
    "LAST",
    "SUFFIX",
    "MAIDEN",
    "ADDRESS",
    "CITY",
    "ZIP",
    "LAT",
    "LON",
    "BIRTHPLACE",
]


class PrivacyEngine:
    """Deterministic, secret-keyed pseudonymizer for clinical identifiers.

    Uses HMAC-SHA256 keyed with ``CLINIQ_PSEUDONYM_SECRET``. If the environment
    variable is not set, a cryptographically random 256-bit secret is generated
    once and stored in a gitignored local key file so IDs remain stable across runs
    without ever hardcoding a secret in source code.
    """

    def __init__(
        self,
        secret: Optional[str] = None,
        key_file: Optional[Path] = None,
    ) -> None:
        self._secret_source = "explicit"
        if secret:
            raw_secret = secret.strip()
        else:
            env_secret = os.getenv("CLINIQ_PSEUDONYM_SECRET", "").strip()
            if env_secret:
                raw_secret = env_secret
                self._secret_source = "environment"
            else:
                if key_file is None:
                    raise ValueError(
                        "CLINIQ_PSEUDONYM_SECRET is not set and no key_file path was provided."
                    )
                raw_secret = self._load_or_create_local_key(key_file)
                self._secret_source = "local_key_file"

        if len(raw_secret) < 16:
            raise ValueError(
                "Pseudonymization secret must be at least 16 characters long."
            )

        self._key_bytes = raw_secret.encode("utf-8")
        self._patient_cache: Dict[str, str] = {}
        self._encounter_cache: Dict[str, str] = {}

    @staticmethod
    def _load_or_create_local_key(key_file: Path) -> str:
        if key_file.exists():
            existing = key_file.read_text(encoding="utf-8").strip()
            if len(existing) >= 32:
                return existing
        generated = secrets.token_hex(32)
        key_file.parent.mkdir(parents=True, exist_ok=True)
        key_file.write_text(generated, encoding="utf-8")
        return generated

    @property
    def secret_source(self) -> str:
        return self._secret_source

    def _hmac_hex(self, namespace: str, value: str, length: int) -> str:
        payload = f"{namespace}:{value.strip()}".encode("utf-8")
        digest = hmac.new(self._key_bytes, payload, hashlib.sha256).hexdigest()
        return digest[:length].upper()

    def pseudonymize_patient(self, raw_id: str) -> str:
        """Return a stable artificial patient identifier (PT_<16 hex>)."""
        if not raw_id:
            return "PT_MISSING"
        cached = self._patient_cache.get(raw_id)
        if cached is not None:
            return cached
        pseudo = f"PT_{self._hmac_hex('patient', raw_id, 16)}"
        self._patient_cache[raw_id] = pseudo
        return pseudo

    def pseudonymize_unknown_ref(self, raw_id: str) -> str:
        """Return a redacted token for an unknown patient reference in audit logs."""
        if not raw_id:
            return "UNKNOWN_REF_EMPTY"
        return f"UNKNOWN_REF_{self._hmac_hex('unknown_patient', raw_id, 8)}"

    def pseudonymize_encounter(self, raw_id: Optional[str]) -> Optional[str]:
        """Return a stable artificial encounter identifier (ENC_<12 hex>)."""
        if raw_id is None:
            return None
        cleaned = str(raw_id).strip()
        if not cleaned or cleaned.lower() == "nan":
            return None
        cached = self._encounter_cache.get(cleaned)
        if cached is not None:
            return cached
        pseudo = f"ENC_{self._hmac_hex('encounter', cleaned, 12)}"
        self._encounter_cache[cleaned] = pseudo
        return pseudo

    def pseudonymize_payer(self, raw_id: Optional[str]) -> Optional[str]:
        """Return a stable artificial payer identifier (PAY_<10 hex>)."""
        if raw_id is None:
            return None
        cleaned = str(raw_id).strip()
        if not cleaned or cleaned.lower() == "nan":
            return None
        return f"PAY_{self._hmac_hex('payer', cleaned, 10)}"

    def redact_patient_columns(self, available_columns: Iterable[str]) -> List[str]:
        """Return the list of direct PII columns present that must be stripped."""
        col_set = set(available_columns)
        return [c for c in PATIENT_PII_COLUMNS if c in col_set]

    def fingerprint(self) -> str:
        """Non-sensitive fingerprint of the active key for audit metadata (not reversible)."""
        return hashlib.sha256(b"cliniq-key-fp:" + self._key_bytes).hexdigest()[:12].upper()


# ---------------------------------------------------------------------------
# Shared small-cell suppression helpers (single source of truth for API & UI)
# ---------------------------------------------------------------------------

def is_suppressed_token(value: Any, min_cohort_size: int = 10) -> bool:
    """Return True if ``value`` is already a small-cell suppression label."""
    return isinstance(value, str) and value.strip() == f"<{min_cohort_size}"


def suppress_count(value: Any, min_cohort_size: int = 10) -> Any:
    """Replace any integer aggregate count strictly below ``min_cohort_size`` with ``'<k>'``."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value < min_cohort_size:
        return f"<{min_cohort_size}"
    return value


def format_aggregate_count(value: Any, min_cohort_size: int = 10) -> str:
    """Format an aggregate count safely for display (comma-separated or ``'<k>'``)."""
    safe = suppress_count(value, min_cohort_size)
    if isinstance(safe, int):
        return f"{safe:,}"
    if safe is None:
        return "—"
    return str(safe)


def suppress_count_mapping(mapping: Dict[str, Any], min_cohort_size: int = 10) -> Dict[str, Any]:
    """Apply small-cell suppression to every value in a count dictionary."""
    return {k: suppress_count(v, min_cohort_size) for k, v in mapping.items()}


def suppress_research_result(
    result: Dict[str, Any],
    min_cohort_size: int = 10,
) -> Dict[str, Any]:
    """Return a deep copy of ``run_research_question()`` output with all counts < k suppressed.

    Never mutates the input dictionary or underlying research calculation.
    """
    safe = copy.deepcopy(result)

    safe["answer_distinct_patients"] = suppress_count(
        safe.get("answer_distinct_patients"), min_cohort_size
    )

    if isinstance(safe.get("funnel"), list):
        for step in safe["funnel"]:
            if isinstance(step, dict) and "count" in step:
                step["count"] = suppress_count(step["count"], min_cohort_size)

    if isinstance(safe.get("edge_cases"), dict):
        safe["edge_cases"] = suppress_count_mapping(safe["edge_cases"], min_cohort_size)

    stats = safe.get("aggregate_stats")
    if isinstance(stats, dict):
        if isinstance(stats.get("age_bands_qualifying"), dict):
            stats["age_bands_qualifying"] = suppress_count_mapping(
                stats["age_bands_qualifying"], min_cohort_size
            )
        if isinstance(stats.get("hba1c_bands_elevated_tests"), dict):
            stats["hba1c_bands_elevated_tests"] = suppress_count_mapping(
                stats["hba1c_bands_elevated_tests"], min_cohort_size
            )

    safe["min_cohort_size"] = min_cohort_size
    return safe


def suppress_invariance_result(
    result: Dict[str, Any],
    min_cohort_size: int = 10,
) -> Dict[str, Any]:
    """Return a deep copy of date-shifting invariance output with counts < k suppressed."""
    safe = copy.deepcopy(result)
    safe["baseline_answer"] = suppress_count(safe.get("baseline_answer"), min_cohort_size)
    if isinstance(safe.get("trials"), list):
        for trial in safe["trials"]:
            if isinstance(trial, dict) and "shifted_answer" in trial:
                trial["shifted_answer"] = suppress_count(
                    trial["shifted_answer"], min_cohort_size
                )
    return safe


def _suppress_rate_if_needed(
    row_dict: Dict[str, Any],
    min_cohort_size: int,
) -> None:
    """Mask exact acceptance percentage whenever accepted or rejected count is suppressed
    so the suppressed count cannot be reconstructed via arithmetic subtraction.
    """
    if is_suppressed_token(row_dict.get("accepted_rows"), min_cohort_size) or is_suppressed_token(
        row_dict.get("rejected_rows"), min_cohort_size
    ):
        row_dict["acceptance_rate_pct"] = f"Suppressed (<{min_cohort_size} cell)"
    if is_suppressed_token(row_dict.get("accepted_records"), min_cohort_size) or is_suppressed_token(
        row_dict.get("rejected_records"), min_cohort_size
    ):
        row_dict["acceptance_rate_pct"] = f"Suppressed (<{min_cohort_size} cell)"


def suppress_audit_report(
    report: Dict[str, Any],
    min_cohort_size: int = 10,
) -> Dict[str, Any]:
    """Return a deep copy of an audit report with all aggregate counts < k suppressed.

    Also masks exact acceptance percentages when a sibling accepted/rejected count is
    suppressed so exact counts cannot be recovered by back-calculation.
    """
    safe = copy.deepcopy(report)

    summary = safe.get("summary")
    if isinstance(summary, dict):
        for field in (
            "total_records",
            "accepted_records",
            "rejected_records",
            "duplicate_records",
            "missing_field_cells",
        ):
            if field in summary:
                summary[field] = suppress_count(summary[field], min_cohort_size)
        for map_field in ("rejection_reasons", "cleaning_rules_applied", "warnings"):
            if isinstance(summary.get(map_field), dict):
                summary[map_field] = suppress_count_mapping(summary[map_field], min_cohort_size)
        _suppress_rate_if_needed(summary, min_cohort_size)

    tables = safe.get("tables")
    if isinstance(tables, dict):
        for tdata in tables.values():
            if not isinstance(tdata, dict):
                continue
            for field in ("total_rows", "accepted_rows", "rejected_rows", "duplicate_rows"):
                if field in tdata:
                    tdata[field] = suppress_count(tdata[field], min_cohort_size)
            for map_field in (
                "missing_values_by_column",
                "rejection_reasons",
                "cleaning_rules_applied",
                "warnings",
            ):
                if isinstance(tdata.get(map_field), dict):
                    tdata[map_field] = suppress_count_mapping(tdata[map_field], min_cohort_size)
            _suppress_rate_if_needed(tdata, min_cohort_size)

    # Suppress sample_rejections if any (table, reason_code) group has < min_cohort_size rows
    # to avoid leaking small rejection counts via row enumeration.
    samples = safe.get("sample_rejections")
    if isinstance(samples, list) and isinstance(tables, dict):
        kept_samples = []
        for entry in samples:
            tname = entry.get("table")
            rcode = entry.get("reason_code")
            table_reasons = (tables.get(tname) or {}).get("rejection_reasons") or {}
            if is_suppressed_token(table_reasons.get(rcode), min_cohort_size):
                continue
            kept_samples.append(entry)
        safe["sample_rejections"] = kept_samples

    return safe


def suppress_audit_history_rows(
    rows: List[Dict[str, Any]],
    min_cohort_size: int = 10,
) -> List[Dict[str, Any]]:
    """Suppress aggregate count columns < k in Audit Center run history rows."""
    result: List[Dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        for field in (
            "total_records",
            "accepted_records",
            "rejected_records",
            "duplicate_records",
        ):
            if field in item:
                item[field] = suppress_count(item[field], min_cohort_size)
        result.append(item)
    return result
