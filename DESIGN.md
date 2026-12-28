# CLINIQ — One-Page Architecture & Privacy Design

## 1. Problem & Research Objective

CLINIQ transforms four fragmented clinical CSV datasets (~1.89M total records) into a clean, auditable, privacy-preserving SQLite warehouse to answer:

> *"How many patients aged 18 or over when they started metformin, with type 2 diabetes, had at least one HbA1c above 5.7% after their first metformin date?"*

## 2. Data Architecture

```
Raw CSVs (patients, conditions, medications, observations)
   │  (read-only, chunked streaming: 150,000 rows/chunk)
   ▼
[Validation & Normalization]
   • Schema & required-column verification
   • Calendar-date parsing as written (YYYY-MM-DD, no timezone shifting)
   • Generic medication normalization (brand/strength → generic name)
   • Lab unit normalization + IFCC (mmol/mol) → NGSP (%) HbA1c conversion
   • Cross-chunk exact duplicate detection (8-byte BLAKE2b row digest)
   • Foreign-key check against known patients; STOP < START rejection
   │
   ▼
[Privacy Engine — HMAC-SHA256]
   • Drops 14 direct PII columns from patients.csv (SSN, names, address, ZIP, lat/lon, etc.)
   • Replaces patient IDs (PT_<16-hex>), encounter IDs (ENC_<12-hex>), payer IDs (PAY_<10-hex>)
   • Redacts unknown patient refs in audit logs as UNKNOWN_REF_<8-hex>
   • Uses CLINIQ_PSEUDONYM_SECRET (or gitignored local CSPRNG key file; never hardcoded)
   │
   ├──────────────────────────► PII-Free Audit Reports (reports/*.json + audit_runs table)
   ▼
Pseudonymized Indexed SQLite Warehouse (cliniq.db)
   │
   ├──► Exact Research Query Engine + Date-Shifting Invariance Verifier
   ├──► FastAPI Aggregate-Only Query API (k >= 10 small-cell suppression)
   └──► 5-Page Streamlit Analytics Dashboard
```

## 3. Exact Clinical Query Rules

1. **Type 2 Diabetes**: SNOMED code `44054006` regardless of diagnosis date.
2. **Metformin**: All records with normalized `generic_name = 'metformin'`.
3. **Index Date**: Earliest calendar `START` date across all metformin prescriptions per patient.
4. **Adult Filter**: Completed calendar age on first metformin date `>= 18` (`ry - by - ((rm, rd) < (bm, bd))`).
5. **HbA1c**: LOINC code `4548-4` with unit `%` (or converted from `mmol/mol`).
6. **Threshold**: Strictly `> 5.7%` (exact `5.7%` excluded).
7. **Temporal Rule**: Strictly later calendar day (`obs_date > first_metformin_date`; same-day tests excluded).
8. **Aggregation**: Distinct qualifying pseudonymized `patient_id` count.

## 4. Privacy & Threat Mitigation

- **Zero PII persistence**: Original UUIDs, names, SSNs, driver's licenses, passports, addresses, cities, ZIPs, coordinates, and birthplaces are never written to SQLite, logs, API payloads, dashboards, or exported JSON.
- **Small-cell suppression (`k >= 10`)**: Any API query matching fewer than 10 distinct patients returns `HTTP 403 SMALL_CELL_SUPPRESSION` without revealing the suppressed count.
- **Differencing-attack defense**: Repeated overlapping queries can bypass simple `k >= 10` floors via subtraction (`count(A) - count(A AND NOT B) = 1`). CLINIQ documents this threat at `/api/v1/privacy/differencing-analysis` and recommends five layered safeguards: query delta/overlap auditing, differential privacy noise with privacy budgets, controlled rounding/bucketing, predicate whitelisting, and RBAC/rate limiting.
- **Date-shifting invariance**: Shifting every calendar date of a patient by the same integer offset preserves pairwise date orderings and research outcomes.

## 5. Verification Strategy

- **Unit & Integration Tests (`pytest`)**: Schema errors, date/medication/unit normalization, deduplication, `STOP < START` rejection, exact boundary conditions (age 17 vs 18, same-day HbA1c, exact `5.7%`, IFCC conversion, post-metformin diagnosis), PII non-leakage, and `k < 10` API suppression.
- **Deliberate Bad-Input Tests (`tests/test_bad_inputs.py`)**:
  - **TEST A**: Invalid/incompatible laboratory unit (`BANANAS`, `mg/dL` for HbA1c) → rejected.
  - **TEST B**: Impossible calendar date (`2021-02-30`, `2020-13-01`) → rejected.
  - **TEST C**: Unknown patient reference (`ghost-patient-xyz`) → rejected & redacted.
  - **TEST D**: Query yielding `< 10` distinct patients → blocked with `HTTP 403`.
