# Complain Solver — Engineering Specification (SPEC.md)

> **Single Source of Truth.** Re-read this file at the start of every task.
> Deadline: 19 Dec 2026 | Solo Developer | Brand-new build.

## 1. Product Overview

Citizens submit grievances via text or voice in **English, Hindi, or Marathi** through a chat UI. A **LangGraph** multi-agent pipeline processes each grievance, persists state in a mock backend/API, triggers mock/n8n-compatible webhooks, and surfaces an **Officer/Admin** review queue. Every agent run is traced in **Langfuse Cloud** (public trace link required for submission).

## 2. Fixed Tech Stack (Ask Before Changing)

| Layer | Choice | Notes |
| --- | --- | --- |
| Backend | Python 3.11+, FastAPI, SQLAlchemy | `DATABASE_URL` env-configurable (SQLite default, PostgreSQL-compatible). No Redis/Celery; use FastAPI `BackgroundTasks`. |
| Vector DB | ChromaDB (embedded persistent) | Stored under `data/chroma/` (gitignored). |
| Embeddings | Local `sentence-transformers` | Multilingual (e.g., `paraphrase-multilingual-MiniLM-L12-v2`). Never use paid APIs for embeddings. |
| Orchestration | LangGraph | Stateful agent pipeline. |
| Observability | Langfuse Cloud | Use current official Python SDK (check installed version/docs; do not guess). |
| Frontend | React + TypeScript + Vite + Tailwind + shadcn/ui + Framer Motion + Lucide | Citizen chat/tracking portal + Officer/Admin queue. |
| Infrastructure | No Docker | Local dev processes only. |

## 3. Agent Architecture (`backend/app/agents/`)

1. **Intake (LLM)**: 1 structured-output call per chat turn extracting category, description, location, urgency, missing details, sentiment; replies in citizen's language. Never invents a location. Never submits without explicit citizen confirmation.
2. **Policy (Deterministic Python — NO LLM)**: Reads `grievance_category_master` data. Evaluates `Sensitive` flag, `Identity-Hiding` flag, auto-resolution eligibility, and confidence threshold. Outputs `AUTO_RESOLVE_ELIGIBLE` or `HUMAN_REVIEW` with the exact policy rule applied.
3. **RAG / Case Memory**: Top-k retrieval from `mock_grievance_history` via ChromaDB. Supporting evidence only, never the final decision; provides explainable rationale.
4. **Duplicate Detection**: Embedding similarity + location + time window -> assigns `Root Incident ID`. Never deletes, discards, or silently merges grievances; each keeps its own reference number and updates.
5. **Predictive Intelligence**: Computes SLA breach risk from historical resolution-time distribution per category/department vs SLA days + current queue load. Returns risk score + concise explanation (no accuracy claims).
6. **Routing (Deterministic)**: Maps category -> department via category master, and taluka jurisdiction via department directory. Never invents a department; routes unclear cases to human review.
7. **Action**: DB writes, status/assignment updates, webhook dispatch (configurable URL, mock by default, n8n-compatible), simulated notifications, and audit logging.

**Expected Langfuse Trace Pipeline**:
`Intake (audio/text) -> Vector RAG retrieval -> Policy Agent (master gate) -> Decision (auto-resolve or human queue) -> Webhook/notification action`.

## 4. Central LLM Manager (`backend/app/llm/manager.py`)

Single abstraction used by all LLM-calling agents:
- Env config: `LLM_PRIMARY`, `LLM_SECONDARY`, `LLM_TERTIARY` supporting providers `gemini`, `groq`, `openrouter`, `ollama`.
- Reliability: timeouts, retry with exponential backoff, rate-limit/quota error classification, automatic provider fallback.
- Structured output: Pydantic-validated JSON with 1 automatic repair retry.
- Telemetry & caching: per-call logging (provider, model, tokens, latency), daily call/token counter, disk cache for identical prompts (`LLM_CACHE=1` in dev, gitignored).
- Secrets: read exclusively from `.env`; maintain `.env.example`; never commit keys.

## 5. Status Machine & Audit Contract

- **Valid Statuses**: `SUBMITTED`, `VALIDATION_PENDING`, `ASSIGNED`, `IN_PROGRESS`, `RESOLUTION_SUBMITTED`, `RESOLVED`, `ESCALATED`, `DISPUTED`, `REOPENED`, `CLOSED`.
- Backend must validate all status transitions and record every change in a status history table.
- **Mandatory AI Audit Format** (reserved actor `AI_SYSTEM`):
  `{ "actor": "AI_SYSTEM", "model": "...", "confidence": 0.0, "timestamp": "...", "reasoning": "..." }`
- Human actions log the acting user ID.

## 6. Non-Negotiable Rules

1. **Sensitive Cases Never Auto-Close**: Sensitive or Identity-Hiding cases must NEVER be auto-resolved or auto-closed (dedicated automated test required).
2. **No Auto-Rejection / No Legal Liability**: Never auto-reject any grievance or determine legal liability.
3. **Auto-Resolve Semantics**: For non-sensitive, eligible, high-confidence cases only, AI drafts a resolution from precedents and moves status to `RESOLUTION_SUBMITTED`. Citizen confirms (`RESOLVED`/`CLOSED`) or disputes (`DISPUTED` -> auto `REOPENED`). AI never closes on its own authority.
4. **Priority Fairness**: Priority reflects severity, urgency, and affected population — never raw submission count.
5. **No Fake Data or Hardcoded AI**: All dashboard stats come from the DB. Never contact placeholder emails/phones/webhooks in `department_directory.csv`. Must work on fresh unseen complaints.
6. **Raw Data Immutability**: Never modify `data/raw/*.csv`. Always inspect real CSV columns before writing import code; never invent columns.
7. **Graceful LLM Failure**: Always save the grievance to DB first. On LLM failure, set `ai_status` to `PENDING`/`FAILED`, allow retry and human review; never fabricate AI output.
8. **Explainability & Privacy**: Label AI summaries/risk scores as estimates. Never expose chain-of-thought (store concise reasoning only). Redact PII (OTPs, passwords, raw phone numbers) before sending traces to Langfuse.

## 7. Working Rules

- Build **one phase at a time**. At the end of each phase: list what was built, run acceptance checks, show real results, and stop.
- Write tests alongside code and run them; never claim something works unless verified.
- Commit after each working step.
- Ask before adding dependencies or changing the stack.
