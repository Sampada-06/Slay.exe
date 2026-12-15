# Complain Solver — Hackathon Problem Statement

Build an Agentic AI System that turns a traditional submit-and-wait grievance portal (college or district) into an intelligent redressal ecosystem. It should behave like an expert grievance officer: understand voice/text complaints in multiple languages, consult similar past cases, detect duplicates, enforce sensitivity and policy rules, predict delays, and autonomously execute backend tasks (routing, status updates, notifications), with human review wherever risk or uncertainty is high.

## Six Capabilities Judged

1. **Conversational Intake**: text and voice, Marathi/Hindi/English, informal colloquial complaints -> structured draft (category, description, location, urgency, missing details). Citizen must confirm before final submission.
2. **Safety & Policy Enforcement**: Grievance Category Master is the source of truth. Decide autonomously whether a case can be auto-resolved or stays in human review based on "Sensitive" and "Identity-Hiding" flags and a confidence threshold. Sensitive cases must NEVER be auto-closed.
3. **Case Memory (RAG)**: embed grievances in a vector store; retrieve top-k similar cases from Mock Grievance History. Retrieved cases are supporting evidence, not the final decision. Provide explainable evidence rationale.
4. **Duplicate Detection & Grouping**: use semantic similarity, location and time windows to group related complaints into one incident. Every grievance keeps its own reference number and updates; never silently merge or discard.
5. **Predictive Intelligence**: using history and configured SLAs, identify cases likely to breach deadline or recur, and raise an escalation alert BEFORE the delay occurs. Surface bottleneck insights to supervisors.
6. **Real-world Action (Tool Use)**: update the mock database, assign the responsible department/assignee, trigger webhooks (mock or n8n/Zapier), send status updates via channels like email/WhatsApp (simulated is fine).

## Data & Mock Backend

- Three synthetic CSVs: category master, 800-case history, department directory with 16 talukas.
- They are for development only; final judging uses fresh unseen scenarios.
- All emails/phones/webhook IDs in the directory are non-operational placeholders; never contact them.
- No CMS is provided: we must build a mock backend/API that hosts the data and lets agents read categories, check history, write new grievances, and update status/assignment.

## Mandatory Audit & Observability

- **Mandatory audit**: every AI action is logged under reserved actor `AI_SYSTEM`: `{ actor: "AI_SYSTEM", model, confidence, timestamp, reasoning }`.
- **Mandatory observability (Langfuse or LangSmith)**: judges must see how Intake talked to Policy, which cases were retrieved, and why auto-resolution was approved or rejected. A **PUBLIC live trace link** is required for submission.
- Expected trace pipeline: `Intake (audio/text) -> Vector RAG retrieval -> Policy Agent (master gate) -> Decision (auto-resolve or human queue) -> Webhook/notification action`.

## UI & Workflow

- **UI**: simple is enough but clear.
  - Citizen chat portal to submit and track complaints (voice and Marathi/Hindi are high-value).
  - Officer/Admin view: queue showing AI summary, sentiment, confidence, policy-gate reason, duplicate groups, SLA breach/escalation alerts.
- **Workflow**: on route/resolve/escalate, trigger a work-order or escalation via mock webhook/API. Citizen can confirm or dispute a resolution; a dispute reopens the case automatically.
- **Optional bonus**: confirmation emails/WhatsApp, GIS hotspot map, image-based before/after verification.

## Responsible AI

- No automated rejection of grievances.
- No legal liability determination.
- No closing sensitive cases.
- Priority reflects severity, urgency and affected population, not raw submission count.
- Every decision explainable (confidence, retrieved cases, exact policy rule).
- Do not present AI summaries/risk scores/image assessments as verified facts.

## Scoring & Submission

- **Scoring**: problem understanding 20%, technical quality & working agentic implementation 20%, innovation & appropriate AI use 15%, feasibility & integration 15%, security/privacy/responsible AI 10%, accessibility (language, voice) 10%, observability/traceability/demo quality 10%.
- **Submission**: GitHub repo with README, public observability link, 2-5 min demo video showing:
  1. An auto-resolved routine case,
  2. A sensitive case kept in human review,
  3. A duplicate grouping or escalation scenario.
