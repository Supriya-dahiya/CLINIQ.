# CLINIQ

**Privacy-First Clinical Intelligence Platform**

Turning fragmented clinical records into trustworthy research insights.


---

## Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Architecture](#architecture)
- [Getting Started](#getting-started)
- [Usage](#usage)
- [API Reference](#api-reference)
- [Privacy and Data Quality](#privacy-and-data-quality)
- [Testing](#testing)
- [Project Structure](#project-structure)
- [Troubleshooting](#troubleshooting)

---

## Overview

CLINIQ ingests four synthetic clinical CSV files, cleans and pseudonymizes them, and loads them into an indexed SQLite warehouse. Aggregate-only counts are served through a FastAPI service and visualized in a Streamlit analytics dashboard.

## Key Features

| Area | Capability |
| --- | --- |
| **Ingestion** | Chunked CSV processing with file and schema validation |
| **Normalization** | Calendar dates, generic medication names, lab units, HbA1c conversion |
| **Data quality** | Duplicate removal and rejection of invalid rows with auditable reasons |
| **Privacy** | Direct PII removal, HMAC-SHA256 pseudonymization, `k >= 10` suppression |
| **Access** | Command-line interface, REST API, and five-page dashboard |
| **Auditability** | PII-free audit reports stored in SQLite and JSON |

## Architecture

```mermaid
flowchart LR
    A[Clinical CSV files] --> B[Validation and normalization]
    B --> C[PII removal and pseudonymization]
    C --> D[(SQLite warehouse)]
    C --> E[Audit reports]
    D --> F[FastAPI aggregate API]
    D --> G[Streamlit dashboard]
```

See [DESIGN.md](DESIGN.md) for the one-page architecture and privacy design.

---

## Getting Started

### Prerequisites

- Python with `pip`
- A dataset containing the four required CSV files

The commands below use PowerShell.

### 1. Install dependencies

```powershell
python -m pip install -r requirements.txt
```

### 2. Configure the pseudonymization secret

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
```

Paste the generated value into `CLINIQ_PSEUDONYM_SECRET=` in `.env`.

> **Note:** If the secret is omitted during local development, CLINIQ generates a random 256-bit key in `.cliniq_local_key` (gitignored). No secret is hardcoded in the source code.

### 3. Prepare the dataset

Extract the dataset ZIP so that the folder directly contains all four files:

```text
data/coherent-clinical-data-csv/
├── patients.csv
├── conditions.csv
├── medications.csv
└── observations.csv
```

The original CSV files are never modified.

### 4. Run the ingestion pipeline

```powershell
python main.py ingest data/coherent-clinical-data-csv
```

The command works on any folder containing these four files. It builds the warehouse (`cliniq.db`), writes audit reports to `reports/`, prints the Problem 3 research answer, and runs the date-shifting invariance check.

---

## Usage

### Start the API

```powershell
python main.py api --host 127.0.0.1 --port 8000
```

Interactive OpenAPI documentation is available at <http://127.0.0.1:8000/docs>.

### Start the dashboard

```powershell
streamlit run app.py
```

### CLI commands

| Command | Description |
| --- | --- |
| `python main.py ingest <folder>` | Run ETL, pseudonymization, audit, research query, and invariance check |
| `python main.py query` | Print the Problem 3 research result and funnel as JSON |
| `python main.py verify-invariance` | Verify date-shifting invariance across randomized patient offsets |
| `python main.py api` | Launch the API server on port 8000 |

---

## API Reference

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/v1/health` | Readiness and privacy-floor status |
| `GET` | `/api/v1/research-question` | Problem 3 aggregate count, funnel, and edge-case summary |
| `POST` | `/api/v1/query` | Count by SNOMED condition code, generic medication name, and/or LOINC lab criteria |
| `GET` | `/api/v1/counts/conditions` | Top conditions (`k >= 10`) |
| `GET` | `/api/v1/counts/medications` | Top medications (`k >= 10`) |
| `GET` | `/api/v1/audit/summary` | Latest PII-free audit summary |
| `GET` | `/api/v1/privacy/differencing-analysis` | Differencing attack explanation and safeguards |
| `GET` | `/api/v1/privacy/date-shifting-invariance` | Date-shifting invariance verification |

`POST /api/v1/query` returns `HTTP 403 SMALL_CELL_SUPPRESSION` when the count is below 10.

---

## Privacy and Data Quality

### Privacy safeguards

- Direct PII columns are stripped from `patients.csv`.
- Patient, encounter, and payer IDs are pseudonymized with HMAC-SHA256.
- The API exposes aggregate results only.
- Counts below 10 are suppressed.
- Audit reports contain no PII.

### Processing rules

- Dates are normalized as written, with no timezone conversion.
- Medication names are normalized to generic names.
- Lab units are normalized, and IFCC HbA1c (`mmol/mol`) is converted to NGSP (`%`).
- Exact duplicate rows are removed across chunks using BLAKE2b digests.

### Rejection rules

Rows are rejected, and the decision recorded, for:

- Invalid units or numeric values
- Impossible dates
- `STOP` earlier than `START`
- References to unknown patients

---

## Testing

```powershell
pytest -v
```

The suite includes Tests A, B, and C, plus the `k < 10` privacy rule (Test D).

---

## Project Structure

```text
.
├── app.py                  # Five-page Streamlit dashboard
├── main.py                 # CLI entry point
├── requirements.txt
├── DESIGN.md               # Architecture and privacy design
├── .env.example
├── core/
│   ├── config.py           # Environment configuration and clinical codes
│   ├── privacy.py          # Pseudonymization and PII stripping
│   ├── normalization.py    # Dates, medications, lab units, HbA1c
│   ├── validation.py       # Schema, blank, numeric, and duplicate checks
│   ├── audit.py            # Audit report builder and persistence
│   ├── ingestion.py        # Chunked CSV to SQLite warehouse
│   └── research_query.py   # Problem 3 query and invariance verifier
├── api/
│   └── routes.py           # Aggregate-only API with k >= 10 enforcement
├── dashboard/
│   └── components.py       # Theme, KPI cards, and Plotly charts
├── tests/
│   ├── test_pipeline.py
│   ├── test_privacy.py
│   ├── test_research_query.py
│   └── test_bad_inputs.py
└── reports/
    └── .gitkeep
```

---

## Troubleshooting

| Problem | Solution |
| --- | --- |
| `WarehouseNotFound` or "Warehouse Not Initialized" | Run `python main.py ingest <folder>` first. |
| `SchemaValidationError: Missing required CSV file(s)` | Pass the folder that directly contains all four CSV files, not its parent. |
| Port 8000 is in use | Run `python main.py api --port 8001`. |
| Port 8501 is in use | Run `streamlit run app.py --server.port 8502`. |
| `CLINIQ_PSEUDONYM_SECRET` was changed | Re-run ingestion so all foreign keys use the same key. |
