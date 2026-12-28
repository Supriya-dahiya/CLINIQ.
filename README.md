# CLINIQ — Privacy-First Clinical Intelligence Platform

> Turning fragmented clinical records into trustworthy research insights.

Submission for **Dumroo Hackathon 2026 — Problem 3: Mini Clinical Data Platform**.

CLINIQ ingests four synthetic clinical CSV files (`patients.csv`, `conditions.csv`, `medications.csv`, `observations.csv`), normalizes dates/medications/lab units, removes duplicates, rejects invalid rows with explicit auditable reasons, strips direct PII, pseudonymizes all identifiers with HMAC-SHA256, serves aggregate-only counts through FastAPI with strict `k >= 10` small-cell suppression, and visualizes insights inside a clean Streamlit analytics dashboard.

---

## Quick Start

### 1. Install dependencies

```powershell
python -m pip install -r requirements.txt
```

### 2. Configure secret (recommended)

Copy `.env.example` to `.env` and set a strong secret:

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
```

Paste the generated value into `CLINIQ_PSEUDONYM_SECRET=` inside `.env`.

> **Note:** If `CLINIQ_PSEUDONYM_SECRET` is omitted during local development, CLINIQ automatically generates a cryptographically random 256-bit key in `.cliniq_local_key` (gitignored). No secret is ever hardcoded in source code.

### 3. Prepare the dataset

Extract your dataset ZIP into a folder containing all four CSV files:

```
data/coherent-clinical-data-csv/
    patients.csv
    conditions.csv
    medications.csv
    observations.csv
```

Original CSV files are **never modified**.

### 4. Run the ingestion pipeline

```powershell
python main.py ingest data/coherent-clinical-data-csv
```

This single command works on **any** folder containing those four CSV files. It:
- Validates file existence and required schemas
- Strips direct PII columns from `patients.csv`
- Pseudonymizes patient, encounter, and payer IDs using HMAC-SHA256
- Normalizes calendar dates (as written, no timezone conversion), generic medication names, and lab units
- Converts IFCC HbA1c (`mmol/mol`) to NGSP (`%`) when present
- Deduplicates exact duplicate rows across chunks using BLAKE2b digests
- Rejects invalid units, impossible dates, `STOP < START` ranges, invalid numeric values, and unknown patient references — recording every decision transparently
- Builds an indexed SQLite warehouse (`cliniq.db`) and writes PII-free audit JSON reports into `reports/`
- Prints the exact Problem 3 research answer and runs date-shifting invariance verification

### 5. Run the test suite (including TEST A, B, C & k<10 privacy rule)

```powershell
pytest -v
```

### 6. Start the FastAPI query server

```powershell
python main.py api --host 127.0.0.1 --port 8000
```

Interactive OpenAPI docs: `http://127.0.0.1:8000/docs`

### 7. Start the Streamlit dashboard

```powershell
streamlit run app.py
```

---

## Core CLI Commands

| Command | Description |
| --- | --- |
| `python main.py ingest <folder>` | Run full ETL, pseudonymization, audit, research query & invariance check |
| `python main.py query` | Print exact Problem 3 research query result & funnel (JSON) |
| `python main.py verify-invariance` | Verify date-shifting invariance across randomized patient offsets |
| `python main.py api` | Launch FastAPI aggregate query server on port 8000 |

---

## API Endpoints

- `GET /api/v1/health` — Readiness and privacy-floor status
- `GET /api/v1/research-question` — Verified Problem 3 aggregate count, funnel, and edge-case summary
- `POST /api/v1/query` — Aggregate count query by SNOMED condition code, medication generic name, and/or LOINC lab criteria (`HTTP 403 SMALL_CELL_SUPPRESSION` if count `< 10`)
- `GET /api/v1/counts/conditions` — Top conditions (`k >= 10`)
- `GET /api/v1/counts/medications` — Top medications (`k >= 10`)
- `GET /api/v1/audit/summary` — Latest PII-free audit summary
- `GET /api/v1/privacy/differencing-analysis` — Differencing attack explanation & safeguards
- `GET /api/v1/privacy/date-shifting-invariance` — Date-shifting invariance verification

---

## Project Structure

```
app.py                  # 5-page Streamlit dashboard
main.py                 # CLI entrypoint
requirements.txt
DESIGN.md               # One-page architecture & privacy design explanation
.env.example
core/
    config.py           # Env configuration & clinical coding constants
    privacy.py          # HMAC-SHA256 pseudonymization & PII stripping
    normalization.py    # Calendar date, generic med, lab unit & HbA1c normalization
    validation.py       # Schema, blank, numeric & BLAKE2b duplicate checks
    audit.py            # Audit report builder & persistence (SQLite + JSON)
    ingestion.py        # Chunked CSV -> pseudonymized SQLite warehouse
    research_query.py   # Exact Problem 3 query & date-shifting invariance verifier
api/
    routes.py           # FastAPI aggregate-only query API (k>=10 enforcement)
dashboard/
    components.py       # Healthcare analytics theme CSS, KPI cards & Plotly charts
tests/
    test_pipeline.py
    test_privacy.py
    test_research_query.py
    test_bad_inputs.py  # TEST A, TEST B, TEST C, TEST D (k<10 rule)
reports/
    .gitkeep
```

---

## Troubleshooting

- **`WarehouseNotFound` / dashboard shows "Warehouse Not Initialized"**: Run `python main.py ingest <path-to-csv-folder>` first.
- **`SchemaValidationError: Missing required CSV file(s)`**: Ensure the folder passed to `ingest` directly contains all four CSV files (not a parent folder).
- **Port 8000 already in use**: Pass `--port 8001` to `python main.py api --port 8001`.
- **Streamlit port 8501 in use**: Run `streamlit run app.py --server.port 8502`.
- **Changing `CLINIQ_PSEUDONYM_SECRET`**: Re-run `python main.py ingest <folder>` so all foreign keys use the same deterministic key.
