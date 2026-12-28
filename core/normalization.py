"""Normalization rules for calendar dates, generic medication names, and lab units."""

from __future__ import annotations

import re
from datetime import date
from typing import Dict, Optional, Tuple

# Known non-canonical or casing variations -> canonical UCUM-like unit representation.
UNIT_CANONICAL_MAP: Dict[str, str] = {
    "%": "%",
    "percent": "%",
    "pct": "%",
    "mg/dl": "mg/dL",
    "mg/dL": "mg/dL",
    "ng/dl": "ng/dL",
    "ng/dL": "ng/dL",
    "ug/dl": "ug/dL",
    "ug/dL": "ug/dL",
    "g/dl": "g/dL",
    "g/dL": "g/dL",
    "mmol/l": "mmol/L",
    "mmol/L": "mmol/L",
    "mmol/mol": "mmol/mol",
    "g/l": "g/L",
    "g/L": "g/L",
    "ng/ml": "ng/mL",
    "ng/mL": "ng/mL",
    "pg/ml": "pg/mL",
    "pg/mL": "pg/mL",
    "ug/l": "ug/L",
    "ug/L": "ug/L",
    "u/l": "U/L",
    "U/L": "U/L",
    "[iu]/l": "U/L",
    "[iU]/L": "U/L",
    "iu/l": "U/L",
    "m[iu]/l": "mIU/L",
    "m[IU]/L": "mIU/L",
    "miu/l": "mIU/L",
    "ku/l": "kU/L",
    "kU/L": "kU/L",
    "k/ul": "10*3/uL",
    "K/uL": "10*3/uL",
    "10*3/ul": "10*3/uL",
    "10*3/uL": "10*3/uL",
    "10*6/ul": "10*6/uL",
    "10*6/uL": "10*6/uL",
    "mm[hg]": "mm[Hg]",
    "mm[Hg]": "mm[Hg]",
    "mmhg": "mm[Hg]",
    "/min": "/min",
    "bpm": "/min",
    "kg": "kg",
    "cm": "cm",
    "mm": "mm",
    "m": "m",
    "kg/m2": "kg/m2",
    "a": "a",
    "fl": "fL",
    "fL": "fL",
    "pg": "pg",
    "ph": "pH",
    "pH": "pH",
    "cel": "Cel",
    "Cel": "Cel",
    "mg/g": "mg/g",
    "ml/min": "mL/min",
    "mL/min": "mL/min",
    "ml/min/{1.73_m2}": "mL/min/{1.73_m2}",
    "mL/min/{1.73_m2}": "mL/min/{1.73_m2}",
    "{score}": "{score}",
    "units": "{score}",
    "{nominal}": "{nominal}",
    "{t-score}": "{T-score}",
    "{T-score}": "{T-score}",
    "{count}": "{count}",
    "{#}": "{#}",
    "ratio": "ratio",
}

VALID_CANONICAL_UNITS = set(UNIT_CANONICAL_MAP.values())

# Valid units accepted for HbA1c (LOINC 4548-4). mmol/mol is converted via NGSP formula.
HBA1C_ALLOWED_UNITS = {"%", "mmol/mol"}

# Known metformin brand-to-generic aliases (lowercase) for robust normalization.
METFORMIN_ALIASES = (
    "metformin",
    "glucophage",
    "fortamet",
    "glumetza",
    "riomet",
    "glucovance",
    "janumet",
    "invokamet",
    "synjardy",
    "xigduo",
    "kombiglyze",
    "jentadueto",
    "actoplus",
    "avandamet",
)

# Regex patterns to strip leading dosage prefixes (e.g., "24 HR ", "3 ML ", "12 HR ")
_LEADING_PREFIX_RE = re.compile(
    r"^\s*(?:\d+(?:\.\d+)?\s*(?:hr|ml|mg|mcg|unt|actuat|g|%)(?:/[a-z0-9.]+)?\s+)+",
    re.IGNORECASE,
)
# Regex to split at strength/dose markers (e.g., " 500 MG", " 100 UNT/ML")
_STRENGTH_SPLIT_RE = re.compile(
    r"\s+\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|unt|iu|%|meq|mmol)\b",
    re.IGNORECASE,
)
_WHITESPACE_RE = re.compile(r"\s+")
_ISO_DATE_PREFIX_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:$|[T\s])")
_SLASH_DATE_RE = re.compile(r"^(\d{4})/(\d{2})/(\d{2})(?:$|[T\s])")
_US_DATE_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")


def normalize_calendar_date(raw_value: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Extract and validate a calendar date (YYYY-MM-DD) as written without timezone shifting.

    Returns ``(normalized_iso_date, error_reason)``.
    If ``raw_value`` is empty/null, returns ``(None, None)``.
    If ``raw_value`` is malformed or an impossible calendar date (e.g. 2021-02-30),
    returns ``(None, reason_string)``.
    """
    if raw_value is None:
        return None, None
    text = str(raw_value).strip()
    if not text or text.lower() in {"nan", "none", "null", "nat"}:
        return None, None

    year: int
    month: int
    day: int

    m = _ISO_DATE_PREFIX_RE.match(text)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = _SLASH_DATE_RE.match(text)
        if m:
            year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        else:
            m = _US_DATE_RE.match(text)
            if m:
                month, day, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
            else:
                return None, f"UNRECOGNIZED_DATE_FORMAT:{text[:32]}"

    # Validate actual calendar date (catches month 13, day 32, Feb 29 on non-leap year, etc.)
    try:
        parsed = date(year, month, day)
    except ValueError:
        return None, f"IMPOSSIBLE_CALENDAR_DATE:{year:04d}-{month:02d}-{day:02d}"

    # Sanity bound for impossible historical/distant-future clinical dates
    if parsed.year < 1850 or parsed.year > 2100:
        return None, f"OUT_OF_RANGE_DATE:{parsed.isoformat()}"

    return parsed.isoformat(), None


def normalize_generic_medication_name(raw_description: Optional[str]) -> str:
    """Normalize a medication description into a clean generic drug name.

    Examples:
      "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet" -> "metformin"
      "lisinopril 10 MG Oral Tablet" -> "lisinopril"
      "Warfarin Sodium 5 MG Oral Tablet" -> "warfarin sodium"
    """
    if raw_description is None:
        return ""
    text = _WHITESPACE_RE.sub(" ", str(raw_description).strip()).lower()
    if not text or text == "nan":
        return ""

    # Explicit alias check for metformin (including combination/brand names).
    if any(alias in text for alias in METFORMIN_ALIASES):
        return "metformin"

    # Remove bracketed brand suffixes like "[Humulin]" or "[Humalog]".
    no_brackets = re.sub(r"\[[^\]]*\]", "", text).strip()
    stripped = _LEADING_PREFIX_RE.sub("", no_brackets).strip()
    parts = _STRENGTH_SPLIT_RE.split(stripped, maxsplit=1)
    candidate = parts[0].strip(" -/,")
    candidate = _WHITESPACE_RE.sub(" ", candidate)
    return candidate or text


def normalize_lab_unit(
    raw_unit: Optional[str],
    obs_code: Optional[str] = None,
    obs_type: Optional[str] = None,
) -> Tuple[Optional[str], bool, Optional[str]]:
    """Normalize laboratory unit strings and validate acceptability.

    Returns ``(canonical_unit, was_modified, error_reason)``.
    Text observations with missing units are accepted with ``None``.
    Numeric observations with missing or unrecognized units, or HbA1c (4548-4)
    observations with incompatible units, are rejected with an explicit reason.
    """
    is_numeric = (obs_type or "").strip().lower() == "numeric"
    if raw_unit is None:
        cleaned = ""
    else:
        cleaned = str(raw_unit).strip()
        if cleaned.lower() in {"nan", "none", "null"}:
            cleaned = ""

    if not cleaned:
        if is_numeric:
            return None, False, "MISSING_UNIT_FOR_NUMERIC_OBS"
        return None, False, None

    canonical = UNIT_CANONICAL_MAP.get(cleaned) or UNIT_CANONICAL_MAP.get(cleaned.lower())
    if canonical is None:
        return None, False, f"INVALID_LAB_UNIT:{cleaned[:32]}"

    # Enforce analyte-specific unit check for HbA1c (LOINC 4548-4)
    if obs_code and obs_code.strip() == "4548-4" and canonical not in HBA1C_ALLOWED_UNITS:
        return None, False, f"INCOMPATIBLE_HBA1C_UNIT:{canonical}"

    return canonical, (canonical != cleaned), None


def convert_hba1c_to_percent(value: float, canonical_unit: str) -> float:
    """Convert HbA1c value to NGSP percentage (%) if supplied in IFCC mmol/mol."""
    if canonical_unit == "%":
        return value
    if canonical_unit == "mmol/mol":
        # Official IFCC -> NGSP master equation
        return round((0.09148 * value) + 2.152, 4)
    raise ValueError(f"Unsupported HbA1c unit for conversion: {canonical_unit}")


def calculate_calendar_age(birth_iso: str, reference_iso: str) -> int:
    """Compute exact completed calendar years between two YYYY-MM-DD dates."""
    by, bm, bd = int(birth_iso[0:4]), int(birth_iso[5:7]), int(birth_iso[8:10])
    ry, rm, rd = int(reference_iso[0:4]), int(reference_iso[5:7]), int(reference_iso[8:10])
    return ry - by - ((rm, rd) < (bm, bd))
