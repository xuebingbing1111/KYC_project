# LangGraph-Powered Financial KYC Onboarding & Compliance Review System

[![Python 3.13](https://img.shields.io/badge/Python-3.13-blue)](https://www.python.org/) [![FastAPI](https://img.shields.io/badge/FastAPI-0.162-green)](https://fastapi.tiangolo.com/) [![Vue 3](https://img.shields.io/badge/Vue-3-brightgreen)](https://vuejs.org/) [![LangGraph](https://img.shields.io/badge/LangGraph-1.2-purple)](https://github.com/langchain-ai/langgraph) [![License: MIT](https://img.shields.io/badge/License-MIT-yellow)](LICENSE)

> **Language / 语言**：[中文](README.md) · [English](README.en.md)

A teaching/training project: customers submit onboarding applications and documents; the system runs identity verification, sanction-list screening, profiling anomaly checks and risk assessment. Applications that need human judgment enter a **two-level approval** flow (KYC reviewer → compliance officer, implemented with LangGraph `interrupt` / `Command(resume)`). Once approved, a simulated account-opening API is called and the case is archived. Frontend and backend are fully connected, with a complete business data loop.

> **⚠️ Teaching Simulation Notice**: This project uses only fictitious customers, mock documents, fictitious lists, and simulated verification / onboarding services. Risk thresholds and lists are for teaching demonstrations only and do not represent the actual rules of any financial institution. **It must not be used for real customer onboarding decisions**, nor connected to any real ID, verification, or account-opening service.

---

## 🎬 Screenshots

All screenshots below come from a **local real run** (fictitious demo data, no real personal information), generated automatically by [`frontend/scripts/capture_screenshots.mjs`](frontend/scripts/capture_screenshots.mjs). Data is returned by the real backend API, not mock data. Grouped by role and business flow:

### Public Portal & Login

| Product Portal (logged out) | Login |
|:---:|:---:|
| <img src="docs/screenshots/00-portal.png" alt="Product portal" width="420"> | <img src="docs/screenshots/01-login.png" alt="Login" width="420"> |

### Customer: Apply → Documents → Progress → Result

| Application List | New Application |
|:---:|:---:|
| <img src="docs/screenshots/02-customer-list.png" alt="Application list" width="420"> | <img src="docs/screenshots/03-customer-form.png" alt="New application" width="420"> |

| Document Upload | Progress | Review Result |
|:---:|:---:|:---:|
| <img src="docs/screenshots/04-customer-documents.png" alt="Document upload" width="300"> | <img src="docs/screenshots/05-customer-progress.png" alt="Progress" width="300"> | <img src="docs/screenshots/06-customer-result.png" alt="Result" width="300"> |

### Reviewer: Queue → Workbench → History

| Review Queue | Review Workbench | Review History |
|:---:|:---:|:---:|
| <img src="docs/screenshots/07-review-queue.png" alt="Review queue" width="300"> | <img src="docs/screenshots/08-review-workbench.png" alt="Review workbench" width="300"> | <img src="docs/screenshots/09-review-history.png" alt="Review history" width="300"> |

### Admin: Statistics → Audit → Users → Baseline

| Statistics Dashboard | Audit Log |
|:---:|:---:|
| <img src="docs/screenshots/10-admin-statistics.png" alt="Statistics" width="420"> | <img src="docs/screenshots/11-admin-audit.png" alt="Audit log" width="420"> |

| Users & Roles | State Model & Baseline |
|:---:|:---:|
| <img src="docs/screenshots/12-admin-users.png" alt="Users and roles" width="420"> | <img src="docs/screenshots/13-baseline.png" alt="Baseline" width="420"> |

### Profile (new in M12)

| Profile / Avatar |
|:---:|
| <img src="docs/screenshots/14-profile.png" alt="Profile" width="680"> |

---

## Directory Structure

```
kyc_project_github/
├── backend/                    # FastAPI + LangGraph backend
│   ├── main.py                 # App assembly (routes / middleware / unified exceptions)
│   ├── config.py               # Config (from env vars, reads backend/.env)
│   ├── api/                    # 24 HTTP endpoints
│   ├── schemas/  models/       # Pydantic models / 14 ORM tables
│   ├── services/               # Application, document, review, account, report, reconciliation, registration
│   │   └── rules/risk_rules.py # Independent deterministic risk rule module
│   ├── workflow/               # Parent graph + identity/sanction/profile subgraphs + SQLite checkpointer
│   ├── integrations/           # Teaching mock services: identity / list / onboarding / document sample validation
│   │   └── data/               # 5 fictitious document sample PNGs + registry (teaching mock)
│   ├── database/               # init_db (idempotent) / seed (fictitious demo data)
│   ├── scripts/                # CLI: workflow / checkpoint / reconciliation / sample regeneration
│   ├── tests/                  # pytest, 252 cases
│   └── utils/                  # JWT + bcrypt / resilient retry / log masking
├── frontend/                   # Vue 3 + TypeScript frontend (flattened, no intermediate layer)
│   ├── src/{api,views,components,router,stores,constants,styles}
│   │   # New in M12: Portal.vue / Profile.vue / UserAvatar.vue / api/me.ts
│   ├── public/teaching-samples/  # 5 teaching sample documents downloadable on upload page
│   ├── package.json / package-lock.json
│   └── scripts/                # Optional: 13-page screenshot script
├── database/
│   ├── schema.sql              # MySQL 8.x: DDL for 14 tables (no business data)
│   └── README.md               # Dual-storage explanation and initialization
├── docs/DESIGN.md              # Development design doc (V1.0.9, spec baseline)
├── storage/{documents,reports}/# Runtime upload directory (.gitkeep only, not committed)
├── .env.example                # Env template (placeholders, no secrets)
├── .gitignore                  # Excludes data / secrets / runtime artifacts
├── LICENSE                     # MIT
└── README.md / README.en.md    # This documentation (Chinese / English)
```

---

## Quick Start

### Requirements

| Dependency | Version |
|---|---|
| Python | 3.13 (use `venv` or conda) |
| Node.js | 22+ |
| MySQL | 8.x |
| DeepSeek API Key | Optional; only for document extraction and report generation, degrades gracefully if missing |

### 1. Create the database

There is no single-file business database. Use the provided DDL or script:

```bash
mysql -u root -p < database/schema.sql     # Option A: create DB + 14 tables directly
# or
python -m backend.database.init_db         # Option B: idempotent ORM tables + column patching (recommended)
```

The database name is **`kyc_project`** (consistent with `config.py` defaults and `.env.example`).

### 2. Configure environment variables

```bash
# Linux / macOS
cp .env.example backend/.env
# Windows (CMD)
copy .env.example backend\.env
```

`config.py` always reads from `backend/.env`. **`.env` is gitignored — never commit real passwords or API keys.**

| Variable | Description |
|---|---|
| `DATABASE_URL` | `mysql+pymysql://<user>:<password>@<host>:3306/kyc_project` |
| `SECRET_KEY` | JWT signing key; must be replaced with a random value in production |
| `DEEPSEEK_API_KEY` | Optional; read from env vars only |
| `CHECKPOINT_DB` | SQLite checkpoint path, default `./workflow_checkpoint.db` (auto-created at runtime) |
| `STORAGE_DIR` | Upload directory, default `./storage` |
| `MOCK_FAIL_MODE` | Teaching fault injection: `NONE / TIMEOUT / UNAVAILABLE / OPEN_FAIL / AI_FAIL` |

### 3. Install dependencies and generate demo data

```bash
python -m pip install -r backend/requirements.txt
python -m backend.database.seed        # 4 fictitious demo accounts + applications + teaching mock list (idempotent)

cd frontend
npm install
cd ..
```

### 4. Start (two terminals)

```bash
# Terminal 1: backend (run from project root)
python -m uvicorn backend.main:app --reload --port 8000
curl http://127.0.0.1:8000/health        # should return {"code":0, ...}
```

```bash
# Terminal 2: frontend
cd frontend
npm run dev
```

Open **http://localhost:5173** in a browser (Vite proxies `/api` to backend port 8000).

When **logged out**, you first see the public product portal `/portal` (capability intro + static console preview, no business data); login entries are at the top right and mid-page. After login, the root path redirects by role to each workspace, and the top right becomes a hover-expandable user dropdown.

---

## Usage Guide

### Demo accounts (password `123456` for all)

| Account | Role | Purpose |
|---|---|---|
| `cust_demo` | CUSTOMER | Create/submit applications, upload documents, supplement |
| `reviewer_demo` | KYC_REVIEWER | Level-1 review (APPROVE / REJECT / RETURN / ESCALATE) |
| `officer_demo` | COMPLIANCE_OFFICER | Level-2 compliance review |
| `admin_demo` | ADMIN | Statistics, audit log, user management |

Click **"Register"** on the login page to create your own demo account: only the `CUSTOMER` role is created, no real identity info is collected, and you are logged in automatically. Use the demo accounts above for reviewer/admin roles.

**Top-right user center**: hover to expand "Profile / My Workspace / Baseline / Logout". The profile page `/me` shows an overview of your applications; the avatar supports 8 teaching-mock presets or **uploading a custom image** (JPG/PNG only, ≤1MB; no image content review is performed — do not upload real face photos or images with sensitive personal info). A custom avatar takes priority and can be removed to fall back.

### ⚠️ Documents must use teaching sample images

Uploading an arbitrary image will **not** be recognized as an ID. The system ships 5 fictitious document samples generated by a script, downloadable on the document upload page. Upload them by the corresponding type:

| Sample | Effect |
|---|---|
| ID front / back / address proof (normal) | Goes through the automated flow |
| ID front (expired document) | Routed to manual review (KYC-003) |
| ID front (name mismatch) | Routed to manual review (KYC-004) |

Uploads are identified deterministically by SHA-256 and checked for matching document type; only a match injects the sample's fictitious fields into verification input. Anything unrecognized becomes `NEEDS_REVIEW` → returned for supplement / manual review, **never defaulted to PASS**. This is deterministic sample recognition, **not OCR, not document authenticity verification, and no real verification service is connected**. Samples ship with the repo; to regenerate: `python -m backend.scripts.gen_teaching_samples` (zero new dependencies).

### Typical scenarios

| Scenario | Action | Expected |
|---|---|---|
| Low-risk normal onboarding | Use normal samples, sufficient purpose, consistent info | Auto score LOW → simulated onboarding → `COMPLETED` |
| High-risk escalation | Short purpose / missing age or occupation | Level-1 ESCALATE → level-2 interrupt → compliance review |
| Service degradation | Set `MOCK_FAIL_MODE=TIMEOUT` in `.env` | Retry exhausted → `UNAVAILABLE` → manual review, no pass-through |
| Upload a random non-document image | Upload any valid JPG/PNG as an ID | `NEEDS_REVIEW` → incomplete documents → returned for supplement |
| Switch branch with another sample | Upload "expired" or "name mismatch" sample | Fields injected by sample → manual review |

### Tests

```bash
python -m pytest backend/tests -q        # 252 backend tests
cd frontend && npm run test:run          # 26 frontend tests
cd frontend && npm run build             # Type check + production build
```

---

## Architecture & How It Works

- **Vue 3 + TypeScript + Element Plus + Pinia + Axios** / **FastAPI + Pydantic + SQLAlchemy**
- **MySQL 8.x** stores business facts (14 tables); **SQLite checkpointer** stores workflow interrupts and snapshots. Physically separated, no shared transactions.
- **LangGraph 1.x**: parent graph + 3 subgraphs, `Send` dispatches 3 parallel tasks; `thread_id = application_id`.
- **DeepSeek** (OpenAI-compatible) only assists extraction and reports; it **does not decide risk scores or onboarding outcomes**. Scores are computed deterministically by an independent rule module and versioned.

```
Submit application + documents
  → Teaching sample validation (unrecognized → supplement / manual review)
  → Extraction (fictitious sample fields + form snapshot, no OCR)
  → Completeness check → parallel: identity subgraph / sanction subgraph / profile subgraph
  → Deterministic rule scoring (LOW 0-29 / MEDIUM 30-69 / HIGH 70-100)
  → LOW auto-onboard; others interrupt for level-1 review → may escalate to level-2
  → Idempotent simulated onboarding → record decision → archive COMPLETED, full events and audit trail
```

For the full spec, status codes, API contracts, test cases and key design decisions, see [`docs/DESIGN.md`](docs/DESIGN.md).

---

## What This Repo Does Not Include (Security & Size)

To keep it GitHub-friendly, the following are **by design not committed**; recreate them after cloning using the steps above:

| Not committed | Reason / Recreation |
|---|---|
| `backend/.env` | Contains DB password and API key; copy from `.env.example` |
| MySQL business data, demo account data | `python -m backend.database.seed` (all fictitious) |
| `workflow_checkpoint.db*` (incl. WAL/SHM) | Runtime workflow snapshots, auto-created on startup |
| Uploads and reports under `storage/` | Runtime artifacts, only `.gitkeep` kept |
| `node_modules/`, `dist/`, `__pycache__/`, `.pytest_cache/` | Dependencies and build caches, recreated by `npm install` / `pip install` |
| Original course docx, `PLAN_M0~M11` dev docs, runtime screenshots | Simplified repo keeps only `DESIGN.md` and `workflow_design.md` required by tests |

Also: the low-fidelity prototype `prototype/index.html` mentioned in `docs/DESIGN.md` is not distributed in this simplified repo.

---

## Notes

- All data is fictitious; lists and thresholds are labeled "teaching mock"; **never connect to real verification / onboarding services**
- Secrets only in `.env`; demo tokens are for classroom use only, not for production
- Remember to set `MOCK_FAIL_MODE` back to `NONE` after demos
- Troubleshooting: stuck approvals → `python -m backend.scripts.inspect_checkpoint <app_id>`; data/graph mismatch → `python -m backend.scripts.reconcile`

## Documentation Index

| Document | Content |
|---|---|
| [`README.md`](README.md) | Chinese version: install, start, usage, security notes |
| [`README.en.md`](README.en.md) | English version (this file) |
| [`docs/DESIGN.md`](docs/DESIGN.md) | Frozen spec V1.0.9: status codes, 29 endpoints, 14 tables, 23 cases, design decisions |
| [`docs/workflow_design.md`](docs/workflow_design.md) | Workflow nodes and fault-tolerance design (read by 3 test cases for node-name consistency) |
| [`database/README.md`](database/README.md) | Dual-storage boundary, DB creation, why there is no single-file DB |
| [`frontend/README.md`](frontend/README.md) | Frontend layout and common commands |

## License

[MIT](LICENSE) © 2026 KYC Teaching Project Contributors (replace the copyright holder if attribution is needed)
