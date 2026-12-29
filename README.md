# Complain Solver

**Agentic AI Grievance Redressal Ecosystem** for district/college grievance management — supporting conversational text and voice intake in **English, Hindi (हिंदी), and Marathi (मराठी)**, deterministic policy guardrails, multilingual Case Memory (RAG), duplicate incident grouping, pre-breach SLA escalation, and full **Langfuse Cloud** observability.

See [SPEC.md](SPEC.md) for the single source of truth, [docs/data_profile.md](docs/data_profile.md) for the raw dataset profile, and [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) for the 2–5 minute hackathon demo script.

### Live Deployment
- **Frontend (Vercel)**: https://complain-solver.vercel.app
- **Backend API Health (Render)**: https://complain-solver-api.onrender.com/health
- **Database**: Neon PostgreSQL (Singapore region)
- **Public Langfuse Trace**: `TODO: paste your public Langfuse trace link here (test it in an Incognito window before submission!)`

---

## Architecture

```mermaid
flowchart LR
    UI["React + Vite + Tailwind + shadcn/ui<br/>(Citizen Portal & Officer Dashboard)"]
    API["FastAPI Backend + SQLAlchemy<br/>(SQLite / PostgreSQL)"]
    LG["LangGraph Multi-Agent Pipeline"]
    LLM["Central LLM Manager<br/>(Gemini -> Groq -> OpenRouter -> Ollama)"]
    VDB["ChromaDB Persistent Vector Store<br/>(Gemini / Local Multilingual Embeddings)"]
    LF["Langfuse Cloud v3<br/>(Public Traces + PII Redaction)"]
    WH["Mock / n8n-Compatible Webhook"]
    SLA["Pre-Breach SLA Scheduler<br/>(Background Loop)"]

    UI <-->|"JWT + REST + SSE"| API
    API --> LG
    LG -->|"Intake (thinking=0)"| LLM
    LG <-->|"Category-Filtered RAG & Duplicate"| VDB
    LG -->|"Audit, Status, Escalations"| API
    LG -->|"Spans + Generations"| LF
    LG --> WH
    SLA -->|"Near-Deadline / High-Risk"| API
    SLA --> WH
```

### 7-Agent Pipeline (`backend/app/agents/`)
1. **Intake (`intake.py` — LLM)**: 1 structured-output call per chat turn (`thinking_budget=0` on Gemini) extracting language, category, description, taluka/locality, urgency, sentiment, affected population, and missing details. Replies in the citizen's language. **Never invents a location; never submits without explicit citizen confirmation.**
2. **RAG / Case Memory (`rag.py`)**: Queries ChromaDB filtered by `category_id` (falling back to `department_id` or explicitly noted unfiltered search when category is unknown). Retrieved cases are supporting evidence only, never the final decision.
3. **Duplicate Detection (`duplicate.py`)**: Uses the single shared query embedding + same `category_id` + same `broad_location_taluka` + 14-day window to group related complaints under one Root Incident ID (`INC-...`). **Never deletes, discards, or merges grievances** — every reporter keeps their own `GRV-...` reference number and independent status updates. Skips grouping if taluka is missing.
4. **Policy (`policy.py` — Deterministic Python, NO LLM)**: Reads `grievance_category_master` from the database as source of truth:
   - `sensitive=True` or `identity_hiding=True` -> **`HUMAN_REVIEW`** (`POLICY_SENSITIVE_MANDATORY_HUMAN_REVIEW` / `POLICY_IDENTITY_HIDING_MANDATORY_HUMAN_REVIEW`). **Sensitive cases are NEVER auto-resolved or auto-closed.**
   - Unknown category -> **`HUMAN_REVIEW`** (`POLICY_UNKNOWN_CATEGORY`).
   - Missing taluka -> **`HUMAN_REVIEW`** (`POLICY_MISSING_LOCATION`).
   - Embedding service failure -> **`HUMAN_REVIEW`** (`POLICY_EMBEDDING_FAILED_HUMAN_REVIEW`).
   - `confidence < 0.75` -> **`HUMAN_REVIEW`** (`POLICY_LOW_CONFIDENCE`).
   - Otherwise -> **`AUTO_RESOLVE_ELIGIBLE`** (`POLICY_ROUTINE_AUTO_RESOLVE_ELIGIBLE`): drafts a resolution update (`request logged and routed, field inspection pending`) from resolved RAG precedents and moves status to `RESOLUTION_SUBMITTED`. Citizen confirms (`CLOSED`) or disputes (`DISPUTED` -> auto `REOPENED`). **AI never closes on its own authority.**
   - Priority reflects severity, urgency, and affected population — never raw submission count.
5. **Routing (`routing.py` — Deterministic Python, NO LLM)**: Maps category -> department via master sheet and verifies taluka jurisdiction against the 16 talukas in `department_directory.csv`. Never invents a department.
6. **Predictive Intelligence (`predictive.py`)**: Estimates SLA breach risk (`0.0`–`1.0`) from historical resolution-time distributions vs `sla_days` + live department open queue load. Raises pre-breach escalations and surfaces supervisor bottleneck insights.
7. **Action (`action.py`)**: Validates every status transition against the state machine, records `status_history`, writes mandatory `AI_SYSTEM` audit logs (`{actor:"AI_SYSTEM", model, confidence, timestamp, reasoning}`), creates assignments/escalations/simulated notifications, and dispatches n8n-compatible mock webhooks.

---

## Setup From a Fresh Clone

### Prerequisites
- Python 3.11+
- Node.js 20+
- Git

### 1. Clone & Configure Environment
```powershell
git clone <your-repo-url>
cd complain-solver
Copy-Item .env.example .env
```
Edit `.env` and fill in your API keys and local demo passwords (never commit `.env`):

| Variable | Purpose | Default / Example |
| --- | --- | --- |
| `APP_ENV` | `development` enables `/debug/llm-test` | `development` |
| `DATABASE_URL` | SQLite default or PostgreSQL URL | `sqlite:///./complain_solver.db` |
| `JWT_SECRET` | Secret for signing JWT tokens | *(set random string)* |
| `SEED_CITIZEN_PASSWORD` / `SEED_OFFICER_PASSWORD` / `SEED_ADMIN_PASSWORD` | Local login passwords for seeded demo accounts | *(set your own; random if blank)* |
| `LLM_PRIMARY` / `LLM_SECONDARY` / `LLM_TERTIARY` | Provider fallback chain (`gemini`, `groq`, `openrouter`, `ollama`) | `gemini:gemini-2.5-flash`, `groq:openai/gpt-oss-20b` |
| `GEMINI_API_KEY` / `GROQ_API_KEY` / `OPENROUTER_API_KEY` | LLM provider API keys | *(fill in `.env`)* |
| `EMBEDDING_MODEL` | `gemini:gemini-embedding-001`, HF model name, or local folder path | `gemini:gemini-embedding-001` |
| `LLM_CACHE` / `LLM_CACHE_DIR` | Disk cache for LLM & embedding calls in dev | `1` / `.llm_cache` |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_HOST` | Langfuse Cloud observability | `https://cloud.langfuse.com` |
| `WEBHOOK_URL` | Mock receiver or n8n/Zapier webhook target | `http://localhost:8000/api/webhooks/mock-receiver` |

### 2. Backend Setup
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
```

### 3. Import Master Data & Build Vector Store (Idempotent)
```powershell
python scripts\import_data.py
python scripts\build_vector_store.py
```
Optional: seed the 3 synthetic hackathon demo scenarios on a clean DB:
```powershell
python scripts\seed_demo.py
```

### 4. Run Backend & Frontend
- **Backend** (Terminal 1):
  ```powershell
  .\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --port 8000
  ```
- **Frontend** (Terminal 2):
  ```powershell
  cd frontend
  npm install
  npm run dev
  ```
Open `http://localhost:5173`. Synthetic demo mobiles:
- **Citizen**: `9000000001` (`SEED_CITIZEN_PASSWORD`)
- **Officer**: `9000000002` (`SEED_OFFICER_PASSWORD`)
- **Admin**: `9000000003` (`SEED_ADMIN_PASSWORD`)

---

## Mock Backend API Reference

| Method & Path | Role | Description |
| --- | --- | --- |
| `GET /health` | Public | Health check (DB, Langfuse config, LLM chain) |
| `POST /api/auth/register` | Public | Self-service citizen account registration (returns JWT) |
| `POST /api/auth/login` / `GET /api/auth/me` | Public / Auth | JWT login (mobile + bcrypt password, no OTP) |
| `GET/PUT/DELETE /api/drafts/current` | Citizen+ | Save, resume, and discard partial intake drafts |
| `POST /api/policies/apply` / `GET /api/policies/versions` | Admin | Live policy & schema updates (`V2 -> V3 -> V4`) with validation & rollback |
| `POST /api/grievances/{code}/fields` | Citizen+ | Submit newly required schema fields after live policy changes |
| `GET/POST /api/grievances/{code}/tasks` | Officer/Admin | Linked multi-department tasks, prerequisites & `A->B->A` hand-off loop detector |
| `GET/POST /api/grievances/{code}/verify-repair` | Officer/Admin | Before/after field photo forensics & anti-spoofing (human review required) |
| `GET /api/admin/hotspots` | Admin | Recurring hotspot & possible root-cause analyzer vs single-incident duplicates |
| `POST /api/admin/run-silence-scan` | Admin | Silent-citizen reminders (never auto-closes; flags urgent cases) |
| `POST /api/intake/turn` | Public | Single conversational Intake turn (never writes to DB) |
| `POST /api/grievances` | Citizen+ | Requires `confirmed=true`; saves grievance first, runs LangGraph pipeline |
| `GET /api/grievances` | Auth | Citizen sees own grievances only; Officer/Admin sees full filterable queue |
| `GET /api/grievances/{code}` | Auth | Full grievance detail, status history, `AI_SYSTEM` + human audit logs, escalations, disputes |
| `GET /api/grievances/{code}/events` | Public | SSE stream emitting real `agent_started` / `agent_finished` events |
| `POST /api/grievances/{code}/confirm` | Citizen | Confirms resolution (`RESOLUTION_SUBMITTED` -> `RESOLVED` -> `CLOSED`) |
| `POST /api/grievances/{code}/dispute` | Citizen | Disputes resolution (`DISPUTED` -> automatically `REOPENED` + webhook) |
| `PATCH /api/grievances/{code}/status` | Officer/Admin | Validated state-machine transition (logs human user ID) |
| `POST /api/grievances/{code}/retry-ai` | Officer/Admin | Retries AI pipeline on grievances with `ai_status` `PENDING`/`FAILED` |
| `GET /api/dashboard/stats` | Officer/Admin | Real DB metrics + department bottleneck insights |
| `GET /api/incidents` | Officer/Admin | Duplicate incident groups with every linked grievance's own ID and status |
| `POST /api/admin/run-sla-scan` | Officer/Admin | Triggers pre-breach SLA escalation scan on demand |
| `POST /api/webhooks/mock-receiver` | Internal | Built-in mock webhook receiver (n8n/Zapier-compatible) |

---

## Running Tests & Evaluation Suite

```powershell
# Unit & integration tests (23 tests: sensitive policy gate, fallback, SSE, role gating, failure drills)
.\.venv\Scripts\pytest.exe -v

# 25-case multilingual evaluation suite (Marathi, Hindi, English, colloquial, sensitive, missing location, duplicates, legal-blame)
.\.venv\Scripts\python.exe scripts\run_eval.py

# Frontend TypeScript & production build check
npm --prefix frontend run build
```

### Offline Embedding Cache Note
If using a local HuggingFace model (`EMBEDDING_MODEL=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`), weights are cached at `%USERPROFILE%\.cache\huggingface\hub\` (Windows) or `~/.cache/huggingface/hub/` (Linux/macOS), configurable via `HF_HOME`, and work offline with `HF_HUB_OFFLINE=1`. When using `gemini:gemini-embedding-001`, vectors are cached on disk under `.llm_cache/embeddings/`.

---

## HackFusion 4.0 Extensions (All 7 Implemented)
1. **Extension 01 — Live Policy & Schema Changes (V1→V4)**: Versioned, ordered rule & form patches (`data/policies/`) with validation, rollback, SLA recount from original `created_at`, idempotent migrations, and inline citizen missing-field prompts.
2. **Extension 02 — Adversarial Inputs & Prompt Injection**: EN/HI/MR guardrails (`guardrails.py`), indirect RAG injection scanning, Aadhaar/PAN/phone/email masking, untrusted-input wrapping, and `security_prompt_injection_blocked` audit alerts.
3. **Extension 03 — Department Dependencies & Hand-off Loops**: Linked multi-department tasks (`burst_pipe` preset with `BLOCKED` prerequisites), closure guard (`409` while required tasks remain open), and unchanged `A → B → A` loop detection escalating to `SENIOR_OFFICER`.
4. **Extension 04 — Field Verification & Anti-Spoofing**: Pillow-based before/after photo forensics (SHA-256 exact & cross-case reuse, 64-bit `dhash` & center-crop check, clarity/blur variance, EXIF/supplied timestamps, Haversine GPS distance) returning `Matched` / `Suspicious` / `Uncertain` with mandatory human review.
5. **Extension 05 — Silent Citizens & Poor Connectivity**: Server-saved drafts, `localStorage` offline pending queue with auto-retry on reconnect, `client_request_id` idempotency, and silent-citizen reminders that never auto-close.
6. **Extension 06 — Recurring Hotspots & Root Causes**: Separates `SINGLE_INCIDENT_DUPLICATES` from `RECURRING_HOTSPOT` (≥21d apart or returning after prior repair), citing exact case IDs/dates/locations with explicit uncertainty notes.
7. **Extension 07 — Reopening & 3-Level Escalation Ladder**: Deterministic ladder (`L0 DUTY_OFFICER → L1 SUPERVISOR → L2 SENIOR_OFFICER → L3 HUMAN_INTERVENTION`) with trigger-once deduplication and simulated clock scan (`Simulate +3d Clock`).

---

## Honest Limitations
- **LLM confidence is uncalibrated**: The confidence score returned by the Intake LLM is a self-reported estimate, not a statistically calibrated probability. Sensitive/identity-hiding categories bypass confidence entirely and always route to mandatory human review.
- **Browser-dependent voice input**: Voice dictation uses the browser's native Web Speech API (`SpeechRecognition` / `webkitSpeechRecognition`), which works best in Chrome/Edge and depends on OS/browser speech services.
- **Embeddings retrieve by semantic similarity, not factual correctness**: Vector search surfaces historically similar complaints as supporting evidence only; retrieved precedents are never treated as ground-truth decisions.
- **Synthetic directory & mock integrations**: All emails, phones, and webhook IDs in `data/raw/department_directory.csv` are non-operational synthetic placeholders (`is_real_contact=False`) and are never contacted.
