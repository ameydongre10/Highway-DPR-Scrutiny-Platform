# DPR SENTINEL

A prototype for NHAI Innovation Hackathon 8.0 that checks National Highway Detailed Project Reports (DPRs) and shows the source of every finding.

> Hackathon prototype, not an official NHAI system. Findings are machine-generated and are for review by an NHAI officer.

## What it does

Upload a DPR package (reports, technical schedules, drawings, cost estimate, alignment files). The tool reads the files, runs rule-based checks, and lists observations with their severity, source document, page, extracted value, IRC clause where one applies, and a suggested action.

| Check | Examples |
|---|---|
| Technical schedules | Gaps, overlaps and wrong lengths in Schedule B; cross-section (TCS) differences between two schedules |
| Cross-document consistency | Structure chainage, span, skew or presence that differs between Schedule B, the report and drawings; structure totals; cost summaries |
| Design parameters | Radius, superelevation, transition length, gradient, vertical curve K and underpass clearance against IRC:SP:84-2019, IRC:SP:87-2019 and IRC:73 |
| Cost estimate | Quantity x rate, broken Excel formulas, repeated items, one item with two rates |
| Coverage | Pages and tables that could not be read are listed as **Unable to Validate**. They never count as passed |

Numbers are decided by fixed rules, so results can be repeated and explained. Text similarity (TF-IDF) and outlier statistics are used only to suggest items for review.

## Accuracy

`backend/tools/accuracy_benchmark.py` generates DPR packages as real PDF and Excel files, plants known errors, runs the full pipeline and counts what was found, missed and wrongly flagged:

```bash
cd backend
python tools/accuracy_benchmark.py 40 10 2026   # packages with errors, clean packages, random seed
```

Generated files are cleaner than real ones, so treat the result as a test of the checks and not as accuracy on every DPR.

## Run locally

Requires Python 3.11 to 3.13 and Node 20 or later.

```bash
cp .env.example .env
python -m venv .venv
.venv/Scripts/activate            # Linux/macOS: source .venv/bin/activate
pip install -r backend/requirements.txt

cd backend
uvicorn app.main:app --port 8000
```

In a second terminal:

```bash
cd frontend
npm ci
npm run dev                       # http://localhost:5173
```

In development mode, demo users are created and shown on the login page. Set `DEMO_USER_PASSWORD` to change their password. Never enable demo users on a public server.

Tests: `cd backend && python -m pytest tests`

## How it works

1. **Read** (`backend/app/ingestion`): PDF text and ruled tables, Excel, CSV, KML/KMZ and DXF. Tables that continue across pages and Civil 3D curve reports are supported.
2. **Normalise** (`engine/normalizer.py`): chainages, carriageways and structure names are put in one form.
3. **Check** (`engine/verifiers.py`, `engine/cross_document.py`): rules are in `rules/*.json` with their clause references.
4. **Report coverage** (`engine/vision_assist.py`): unread pages, empty pages and hidden sheets.
5. **Review**: Gate 1 is `BLOCKED`, `UNABLE_TO_VALIDATE` or `PASSED`. An officer records decisions and signs off at Gate 2. Every action goes to a hash-chained audit log.

Backend: FastAPI, SQLAlchemy, PostgreSQL or SQLite. Frontend: React, TypeScript, Tailwind, PDF.js, Leaflet.

## Limitations

- Scanned pages and tables without ruled lines are reported, not read. There is no OCR.
- Drawings are read only where they carry text labels. Geometry inside drawings is not checked. DWG is not supported.
- Hidden Excel sheets are skipped and listed.
- Paved shoulder rules exist, but shoulder widths are not extracted yet.
- The bundled rate list is illustrative, so the rate comparison is off (`SOR_REFERENCE_CHECK=false`) until real Schedule of Rates data is loaded.

## Deployment

`render.yaml` deploys the API to Render and `frontend/` deploys to Vercel. `docker compose up -d --build` runs the full stack on one server. With local storage, files up to `DB_FILE_COPY_MAX_MB` are also kept in the database, because free hosts wipe the disk on restart.

NHAI's sample DPR is confidential. It is not in this repository and must not be uploaded to the public site.
