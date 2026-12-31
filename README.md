# Complain Solver

**Agentic AI Grievance Redressal Ecosystem** for district and municipal grievance management — built for **HackFusion 4.0**. Supports multilingual chat and voice intake (**English, हिंदी, मराठी**), a **7-agent LangGraph pipeline**, deterministic safety guardrails, **Uber-style Field Worker Dispatch**, before/after photo verification, live policy updates, email notifications, and full **Langfuse Cloud** observability.

### Live Deployment
- **Frontend (Vercel)**: https://complain-solver.vercel.app
- **Backend API Health (Render)**: https://complain-solver-api.onrender.com/health
- **Database**: Neon PostgreSQL (prod) / SQLite (local)

---

## Architecture

```mermaid
flowchart LR
    C["Citizen Portal<br/>(Chat, Voice, Photos, Offline Queue)"]
    O["Department Officer Portal<br/>(Dispatch Workers, Deadlines, Proof Review)"]
    W["Field Worker Portal<br/>(45s Timed Offers, Before/After Proof)"]
    A["Admin Supervisor Portal<br/>(Live Policies, Hotspots, Hold/Reject)"]
    API["FastAPI Backend + SQLAlchemy"]
    LG["LangGraph 7-Agent Pipeline"]
    LLM["Central LLM Manager<br/>(Gemini -> Groq -> OpenRouter -> Ollama)"]
    VDB["ChromaDB Vector Store<br/>(Multilingual Embeddings)"]
    LF["Langfuse Cloud v3<br/>(Traces + PII Redaction)"]
    MAIL["Gmail SMTP<br/>(Milestone Emails)"]
    AUTH["JWT + Firebase Phone OTP"]

    C <--> API
    O <--> API
    W <--> API
    A <--> API
    API <--> AUTH
    API --> LG
    LG --> LLM
    LG <--> VDB
    LG --> LF
    API --> MAIL
```

---

## End-to-End Role Workflow

1. **Citizen** submits a complaint in English, Hindi, or Marathi (text or mic, optional **Before** photo, works offline with auto-retry). Receives a `GRV-...` reference number and email confirmation.
2. **7-Agent AI Pipeline** runs security guardrails, extracts structured details, checks past cases (RAG), groups duplicates under one Incident ID (`INC-...`), applies deterministic policy rules, assigns the responsible department, and estimates SLA delay risk.
3. **Department Officer** reviews complaints scoped to their department, sets a **Work deadline**, and clicks **Auto-Assign Worker** to offer the job to an available field worker with a 45-second timer (auto-rotates if timed out).
4. **Field Worker** logs into their dedicated **Worker Portal**, sees the **Deadline** and citizen photo, accepts the job, completes the repair, and uploads **Before/After** photos + work description. AI checks the photos immediately (`Matched` / `Uncertain` / `Suspicious`).
5. **Officer Proof Review**: If proof is `Matched`, it proceeds to `RESOLUTION_SUBMITTED`. If `Suspicious` or `Uncertain`, the officer has **both** options: **Verified Manually — Pass to Citizen & Admin** or **Send Back to Worker**.
6. **Citizen** checks the update and either **Confirms** (`CLOSED`) or **Disputes** (`DISPUTED` -> auto `REOPENED` & escalated).
7. **Admin (Main Supervisor)** oversees all departments from one dashboard, manages live policy updates, monitors recurring hotspots & SLA escalations, **Holds / Rejects** suspicious applications (with mandatory reason logged & emailed), and can **Reject Proof & Send Back to Worker** without unfairly closing a citizen's case.

---

## 7-Agent Pipeline (`backend/app/agents/`)

1. **Intake (`intake.py` — LLM)**: Structured extraction of language, category, taluka/locality, urgency, sentiment, and missing fields. Never invents a location; never submits without citizen confirmation.
2. **RAG / Case Memory (`rag.py`)**: Queries ChromaDB filtered by category to retrieve supporting historical precedents.
3. **Duplicate Detection (`duplicate.py`)**: Groups similar issues in the same taluka within 14 days under one Root Incident ID (`INC-...`). Every citizen keeps their own `GRV-...` ID and status updates.
4. **Policy (`policy.py` — Deterministic Python, no LLM)**: Sensitive or identity-hiding cases, unknown category, missing location, embedding failure, or low confidence always go to **`HUMAN_REVIEW`**. Routine high-confidence cases draft updates to `RESOLUTION_SUBMITTED` (AI never closes a case on its own).
5. **Routing (`routing.py` — Deterministic Python, no LLM)**: Maps category -> department and verifies taluka jurisdiction.
6. **Predictive Intelligence (`predictive.py`)**: Estimates SLA breach risk (`0.0`–`1.0`) from historical data + live queue load.
7. **Action (`action.py`)**: Validates state-machine transitions, writes `AI_SYSTEM` audit logs, sends notifications/emails, and dispatches webhooks.

---

## All 7 HackFusion 4.0 Extensions (Implemented)

| # | Extension | Key Capability |
|---|---|---|
| **01** | **Live Policy & Schema Changes** | Apply ordered updates (`V2 -> V3 -> V4`) with zero restart, validation/rollback on invalid rules, SLA recount from original submission, and inline missing-field prompts. |
| **02** | **Adversarial Inputs & Prompt Injection** | EN/HI/MR guardrails (`guardrails.py`), indirect RAG injection scanning, PII masking, and `security_prompt_injection_blocked` audit alerts while allowing the real complaint to proceed. |
| **03** | **Department Dependencies & Hand-off Loops** | Linked multi-department tasks (`burst_pipe` preset), `BLOCKED` prerequisites, closure guard while tasks remain open, and `A -> B -> A` loop detection escalating to Senior Officer. |
| **04** | **Field Verification & Anti-Spoofing** | Pillow-based forensics (SHA-256 exact reuse, `dhash` & center-crop check, clarity/blur, EXIF/timestamp, Haversine GPS distance) returning `Matched` / `Suspicious` / `Uncertain` with human review override. |
| **05** | **Silent Citizens & Poor Connectivity** | Server-saved drafts, offline pending queue with auto-retry, `client_request_id` idempotency (one `GRV-...` per report), and silent-citizen reminders (silence never auto-closes). |
| **06** | **Recurring Hotspots & Root Causes** | Separates `SINGLE_INCIDENT_DUPLICATES` from `RECURRING_HOTSPOT` (repeat episodes over time) citing case IDs, dates, locations, uncertainty note, and preventive action. |
| **07** | **Reopening & Escalating Missed Deadlines** | Deterministic ladder (`Duty Officer -> Supervisor -> Senior Officer -> Human Intervention`) on dispute or missed SLA, with `Simulate +3d Clock` demo control. |

---

## Key Usability & Governance Features
- **Voice Input & Read-Aloud**: Speech-to-text mic + **Listen / Stop** button with Devanagari auto-detection (English, Hindi, Marathi).
- **2-Way Before Photo Upload**: Attach photos in chat or directly on the draft card; auto-synced to Worker and Officer views.
- **Role-Clean Dashboards**: 6-step **Case Progress** checklist (`X / 6 completed`) + collapsible **View Form & Full AI Check Steps** drawer.
- **Worker Work Deadlines**: Officers assign a deadline when dispatching; visible to Worker, Officer, and Admin.
- **Admin Hold / Reject Controls**: Stop suspicious applications (`ON_HOLD`) or reject with mandatory reason (`REJECTED`), emailed to the citizen and permanently logged.
- **Auth & Notifications**: Mobile + password JWT auth, optional **Firebase Phone OTP**, and **Gmail SMTP** milestone emails (Submitted, Assigned, Worker Accepted, Status Update, Disputed/Reopened, Closed, Held/Rejected).

---

## Demo Credentials *(Local password: `123456`)*

| Role | Mobile Number(s) | Department |
|---|---|---|
| **Citizen** | `9000000001` | — |
| **Admin (Main Supervisor)** | `9000000003` | All Departments |
| **Officer — Public Works** | `9000000002` | `D001` |
| **Officer — Water Supply** | `9000000007` | `D002` |
| **Officer — Sanitation** | `9000000005` | `D003` |
| **Officer — Electricity** | `9000000008` | `D005` |
| **Officer — Women Support** | `9000000006` | `D017` |
| **Field Workers** | `8100000101–103`, `8100000201–203`, `8100000301–303`, `8100000501–503`, `8100001701–703` | `D001`, `D002`, `D003`, `D005`, `D017` |

---

## Local Setup

### Prerequisites
- Python 3.11+
- Node.js 20+

### 1. Environment
```powershell
Copy-Item .env.example .env
# Fill in API keys, JWT_SECRET, demo passwords, and optional SMTP_USER / SMTP_PASSWORD
```
For Firebase Phone OTP, add the 6 `VITE_FIREBASE_*` keys to `frontend/.env` (gitignored).

### 2. Backend
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
python scripts\import_data.py
python scripts\build_vector_store.py
python scripts\seed_demo.py   # optional demo scenarios
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --port 8000
```

### 3. Frontend
```powershell
cd frontend
npm install
npm run dev
```
Open **http://localhost:5173**.

---

## Verification & Tests
```powershell
# Backend unit & integration tests
.\.venv\Scripts\pytest.exe -v

# 25-case multilingual evaluation suite
.\.venv\Scripts\python.exe scripts\run_eval.py

# Frontend TypeScript & Vite production build
npm --prefix frontend run build
```

---

## Key API Endpoints

| Method & Path | Role | Purpose |
|---|---|---|
| `GET /health` | Public | Health check (DB, Langfuse, LLM chain) |
| `POST /api/auth/register` / `login` / `firebase-login` | Public | Citizen/Officer/Worker/Admin auth |
| `POST /api/intake/turn` | Public | Conversational EN/HI/MR intake turn |
| `POST /api/grievances` | Citizen+ | Submit confirmed grievance (`client_request_id` idempotent) |
| `POST /api/grievances/{code}/confirm` / `dispute` | Citizen | Close or dispute & reopen same ID |
| `POST /api/grievances/{code}/dispatch` | Officer/Admin | Auto-offer to available worker with timer & `work_deadline` |
| `GET /api/worker/me` | Worker | Worker's timed offers, active jobs, deadlines & AI verdicts |
| `POST /api/dispatches/{id}/accept` / `timeout` / `complete` | Worker/Officer | Accept, pass to next worker, or complete job |
| `POST /api/grievances/{code}/verify-repair` | Worker/Officer/Admin | Before/after photo anti-spoofing check |
| `POST /api/grievances/{code}/manual-approve` | Officer/Admin | Manually verify flagged proof & move to `RESOLUTION_SUBMITTED` |
| `POST /api/grievances/{code}/send-back-to-worker` | Officer/Admin | Reject proof & return job to worker queue |
| `POST /api/grievances/{code}/admin-decision` | Admin | Hold (`ON_HOLD`) or reject (`REJECTED`) with mandatory reason |
| `POST /api/policies/apply` | Admin | Live policy/schema update (`V2 -> V3 -> V4`) |
| `GET/POST /api/grievances/{code}/tasks` | Officer/Admin | Linked tasks, dependencies & loop detection |
| `GET /api/admin/hotspots` | Admin | Recurring hotspots vs single-incident clusters |
| `POST /api/admin/run-silence-scan` | Admin | Silent-citizen reminders (never auto-closes) |
| `POST /api/admin/run-sla-scan` | Admin | SLA scan with optional simulated clock advance |

---

## Honest Limitations
- **Email on Render Free Tier**: Gmail SMTP works locally; Render's free tier blocks outbound SMTP ports (`25/465/587`), so production email delivery requires an HTTPS email API (e.g. Resend).
- **Firebase Spark Plan**: Free tier blocks live carrier SMS OTP; configured test phone numbers work for demos.
- **LLM confidence is uncalibrated**: Sensitive and identity-hiding categories bypass confidence entirely and always require human review.
- **Voice input**: Uses the browser's Web Speech API (works best in Chrome/Edge).
