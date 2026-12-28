"""Schema and record validation helpers."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import pandas as pd

from core.config import REQUIRED_COLUMNS, REQUIRED_FILES


class SchemaValidationError(ValueError):
    """Raised when a required CSV file or required column is missing."""


def validate_dataset_folder(dataset_dir: Path) -> Dict[str, Path]:
    """Validate that all four required CSV files exist and contain required columns."""
    if not dataset_dir.exists() or not dataset_dir.is_dir():
        raise SchemaValidationError(f"Dataset folder does not exist: {dataset_dir}")

    resolved: Dict[str, Path] = {}
    missing_files: List[str] = []
    for key, filename in REQUIRED_FILES.items():
        path = dataset_dir / filename
        if not path.is_file():
            missing_files.append(filename)
        else:
            resolved[key] = path

    if missing_files:
        raise SchemaValidationError(
            f"Missing required CSV file(s) in {dataset_dir}: {', '.join(missing_files)}"
        )

    for key, path in resolved.items():
        header_df = pd.read_csv(path, nrows=0, dtype=str)
        actual_cols = set(header_df.columns)
        required = REQUIRED_COLUMNS[key]
        missing_cols = [c for c in required if c not in actual_cols]
        if missing_cols:
            raise SchemaValidationError(
                f"File {path.name} is missing required column(s): {', '.join(missing_cols)}"
            )

    return resolved


def is_blank(value: Optional[str]) -> bool:
    """Return True if a CSV string field is None, empty, whitespace, or 'nan'."""
    if value is None:
        return True
    s = str(value).strip()
    return not s or s.lower() in {"nan", "none", "null"}


def row_digest(values: Iterable[str]) -> bytes:
    """Compute a compact 8-byte BLAKE2b digest for cross-chunk exact duplicate detection."""
    h = hashlib.blake2b(digest_size=8)
    for v in values:
        token = "" if v is None else str(v)
        h.update(token.encode("utf-8", errors="replace"))
        h.update(b"\x1f")
    return h.digest()


def validate_numeric_value(raw_value: Optional[str]) -> Tuple[Optional[float], Optional[str]]:
    """Parse a numeric observation value; reject NaN/inf/non-numeric strings."""
    if is_blank(raw_value):
        return None, "MISSING_NUMERIC_VALUE"
    try:
        num = float(str(raw_value).strip())
    except ValueError:
        return None, f"NON_NUMERIC_VALUE:{str(raw_value)[:24]}"
    if num != num or num in (float("inf"), float("-inf")):
        return None, f"NON_FINITE_NUMERIC_VALUE:{str(raw_value)[:24]}"
    return num, None
