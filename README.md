# DPR SENTINEL — NHAI Deterministic Engineering Scrutiny Platform

A deterministic neuro-symbolic engineering verification workbench for reviewing National Highways Authority of India (NHAI) Detailed Project Reports (DPRs).

> **Notice:** `Machine-Generated · For NHAI Officer Review`. Machine outputs never constitute official NHAI certification.

## Architecture Overview

- **Backend (`backend/`)**: Python 3.11+, FastAPI, SQLAlchemy 2.x, Alembic, Pydantic v2, Celery + Redis (with local eager fallback for Windows dev), SHA-256 content-addressed object storage (MinIO/S3 or local blob store).
- **Deterministic Scrutiny Engine (`backend/app/engine/`, `backend/app/ingestion/`)**:
  - **Stage 1 (Digital Quality Gate)**: Streaming page-by-page PDF extraction (PyMuPDF), OpenPyXL formula & cached-value auditing (`#REF!`, `#DIV/0!`, `#N/A`, `#VALUE!`, `#NAME?`, `#NUM!`), low-DPI scan & empty annexure detection, safe KML/KMZ XML parsing (`lxml` with XXE disabled), DXF extraction (`ezdxf`).
  - **Stage 2 (Canonical Normalization)**: Chainage normalization (`14+200`, `Km 14.200`, `CH 14+200`, `14.200 KM`) across isolated spatial tracks (`MCW`, `SR_LHS`, `SR_RHS`, `RAMP`).
  - **Stage 3 (Deterministic Verification)**: Three-way corridor reconciliation (DPR vs. Schedule B vs. Alignment), Schedule B continuity & length arithmetic, versioned JSON statutory rules (`rules/irc_sp_84_2019.json`, `rules/irc_sp_87_2019.json`) with Schedule-D exemption checks, exact `Decimal` BOQ auditing, TF-IDF semantic duplicate detection, and stratified MAD outlier screening (`N >= 8`, `k = 3.5`, strictly `POTENTIAL`).
  - **Stage 4 (Optional Bounded Vision)**: Disabled by default for air-gapped safety; any AI-assisted visual observation is tagged `ai_assisted=True`, `ai_tainted=True`, and capped at `POTENTIAL`.
  - **Stage 5 (Gates & Revision Diffing)**: Gate-1 Submission Gate vs. Gate-2 Officer Sign-off, R1/R2/R3 delta comparison, and append-only SHA-256 hash-chained `audit_events`.
- **Frontend (`frontend/`)**: React 18, TypeScript, Tailwind CSS, Leaflet.js, PDF.js, Recharts, TanStack Query across all 16 NHAI workbench modules.

## Running Locally (Windows Dev Mode)

1. Copy `.env.example` to `.env` (keep `ENABLE_PUBLIC_DEMO_CREDENTIALS=true` only in non-production environments).
2. Backend:
   ```powershell
   d:\NHAI\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir d:\NHAI\backend --host 127.0.0.1 --port 8000
   ```
3. Frontend:
   ```powershell
   Set-Location d:\NHAI\frontend
   npm run dev
   ```
4. Tests:
   ```powershell
   d:\NHAI\.venv\Scripts\python.exe -m pytest d:\NHAI\backend\tests -v
   ```

## Docker / Production & Air-Gapped Deployment

```bash
cp .env.example .env
# Set strong JWT_SECRET_KEY, POSTGRES_PASSWORD, S3_SECRET_KEY, and ENABLE_PUBLIC_DEMO_CREDENTIALS=false
docker compose up -d --build
```
