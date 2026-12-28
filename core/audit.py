"""Audit report builder and persistence helpers (strictly PII-free)."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class TableAudit:
    """Per-table ingestion, cleaning, and validation metrics."""

    table_name: str
    total_rows: int = 0
    accepted_rows: int = 0
    rejected_rows: int = 0
    duplicate_rows: int = 0
    missing_values_by_column: Dict[str, int] = field(default_factory=dict)
    rejection_reasons: Dict[str, int] = field(default_factory=dict)
    cleaning_rules_applied: Dict[str, int] = field(default_factory=dict)
    warnings: Dict[str, int] = field(default_factory=dict)
    pii_columns_removed: List[str] = field(default_factory=list)

    def add_rejection(self, reason: str, count: int = 1) -> None:
        self.rejected_rows += count
        category = reason.split(":", 1)[0]
        self.rejection_reasons[category] = self.rejection_reasons.get(category, 0) + count

    def add_rule(self, rule_name: str, count: int = 1) -> None:
        if count > 0:
            self.cleaning_rules_applied[rule_name] = (
                self.cleaning_rules_applied.get(rule_name, 0) + count
            )

    def add_warning(self, warning_name: str, count: int = 1) -> None:
        if count > 0:
            self.warnings[warning_name] = self.warnings.get(warning_name, 0) + count

    def add_missing(self, counts: Dict[str, int]) -> None:
        for col, cnt in counts.items():
            if cnt > 0:
                self.missing_values_by_column[col] = (
                    self.missing_values_by_column.get(col, 0) + int(cnt)
                )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "table_name": self.table_name,
            "total_rows": self.total_rows,
            "accepted_rows": self.accepted_rows,
            "rejected_rows": self.rejected_rows,
            "duplicate_rows": self.duplicate_rows,
            "acceptance_rate_pct": round(
                (self.accepted_rows / self.total_rows * 100.0) if self.total_rows else 100.0,
                4,
            ),
            "missing_values_by_column": self.missing_values_by_column,
            "rejection_reasons": dict(
                sorted(self.rejection_reasons.items(), key=lambda x: -x[1])
            ),
            "cleaning_rules_applied": dict(
                sorted(self.cleaning_rules_applied.items(), key=lambda x: -x[1])
            ),
            "warnings": dict(sorted(self.warnings.items(), key=lambda x: -x[1])),
            "pii_columns_removed": self.pii_columns_removed,
        }


@dataclass
class PipelineAuditReport:
    """Complete PII-free audit report for a single pipeline execution."""

    run_id: str
    started_at_utc: str
    finished_at_utc: str
    duration_seconds: float
    dataset_folder: str
    pseudonym_secret_source: str
    pseudonym_key_fingerprint: str
    tables: Dict[str, TableAudit]
    sample_rejections: List[Dict[str, Any]] = field(default_factory=list)
    status: str = "SUCCESS"

    def aggregate_totals(self) -> Dict[str, Any]:
        total = sum(t.total_rows for t in self.tables.values())
        accepted = sum(t.accepted_rows for t in self.tables.values())
        rejected = sum(t.rejected_rows for t in self.tables.values())
        duplicates = sum(t.duplicate_rows for t in self.tables.values())
        missing = sum(
            sum(t.missing_values_by_column.values()) for t in self.tables.values()
        )
        reason_counter: Counter = Counter()
        for t in self.tables.values():
            reason_counter.update(t.rejection_reasons)
        rule_counter: Counter = Counter()
        for t in self.tables.values():
            rule_counter.update(t.cleaning_rules_applied)
        warning_counter: Counter = Counter()
        for t in self.tables.values():
            warning_counter.update(t.warnings)
        return {
            "total_records": total,
            "accepted_records": accepted,
            "rejected_records": rejected,
            "duplicate_records": duplicates,
            "missing_field_cells": missing,
            "acceptance_rate_pct": round((accepted / total * 100.0) if total else 100.0, 4),
            "rejection_reasons": dict(reason_counter.most_common()),
            "cleaning_rules_applied": dict(rule_counter.most_common()),
            "warnings": dict(warning_counter.most_common()),
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "started_at_utc": self.started_at_utc,
            "finished_at_utc": self.finished_at_utc,
            "duration_seconds": round(self.duration_seconds, 3),
            "dataset_folder": self.dataset_folder,
            "privacy": {
                "pseudonymization_method": "HMAC-SHA256",
                "secret_source": self.pseudonym_secret_source,
                "key_fingerprint": self.pseudonym_key_fingerprint,
                "raw_identifiers_stored": False,
                "pii_columns_removed_from_patients": self.tables["patients"].pii_columns_removed
                if "patients" in self.tables
                else [],
            },
            "summary": self.aggregate_totals(),
            "tables": {name: t.to_dict() for name, t in self.tables.items()},
            "sample_rejections": self.sample_rejections[:250],
        }


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def save_audit_report_json(report: PipelineAuditReport, reports_dir: Path) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    latest_path = reports_dir / "audit_report.json"
    history_path = reports_dir / f"audit_{report.run_id}.json"
    payload = json.dumps(report.to_dict(), indent=2)
    latest_path.write_text(payload, encoding="utf-8")
    history_path.write_text(payload, encoding="utf-8")
    return latest_path


def load_latest_audit_report(reports_dir: Path) -> Optional[Dict[str, Any]]:
    path = reports_dir / "audit_report.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_audit_to_sqlite(conn: sqlite3.Connection, report: PipelineAuditReport) -> None:
    """Persist run metadata and summary JSON into the SQLite audit_runs table."""
    totals = report.aggregate_totals()
    conn.execute(
        """
        INSERT INTO audit_runs (
            run_id, status, started_at_utc, finished_at_utc, duration_seconds,
            dataset_folder, total_records, accepted_records, rejected_records,
            duplicate_records, report_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            report.run_id,
            report.status,
            report.started_at_utc,
            report.finished_at_utc,
            report.duration_seconds,
            report.dataset_folder,
            totals["total_records"],
            totals["accepted_records"],
            totals["rejected_records"],
            totals["duplicate_records"],
            json.dumps(report.to_dict()),
        ),
    )
    conn.commit()
