# Complain Solver — Hackathon Demo Script (2–5 Minutes)

**Target length**: ~4 minutes | **Pre-demo setup**:
1. Run `python scripts\seed_demo.py` on a clean DB (or keep Scenario 3 pre-seeded).
2. Start backend (`uvicorn backend.app.main:app --port 8000`) and frontend (`npm --prefix frontend run dev`).
3. Have Langfuse Cloud open in a second browser tab so judges can inspect the live public trace.

---

## 0:00 – 0:25 | Intro & Architecture
- Open `http://localhost:5173`.
- Briefly state the problem: traditional grievance portals are submit-and-wait black boxes. **Complain Solver** turns intake into an expert multilingual agentic ecosystem with **deterministic safety guardrails** and **full Langfuse observability**.
- Toggle the header language switcher (`EN` -> `हिं` -> `मरा` -> `EN`) to show native English/Hindi/Marathi UI support.

---

## 0:25 – 1:40 | Scenario 1: Routine Marathi Complaint -> Auto-Resolve Eligible -> Confirm
1. Sign in as **Citizen** (`9000000001`). Note that no Officer Queue is visible (role gating).
2. Type (or dictate via the Marathi mic) a colloquial Marathi complaint:
   > `भोकर तालुक्यातील मुख्य रस्त्यावर मोठे खड्डे पडले आहेत, रोज अपघात होत आहेत.`
3. Show the **Intake Agent** replying in Marathi and populating the **Structured Draft (AI Estimate)** card (`C001 — Potholes / damaged roads`, Taluka `Bhokar`, Confidence `90%`). Point out: *nothing is submitted until the citizen explicitly confirms*.
4. Click **Confirm & Submit Grievance**.
5. Show the **Live Processing Steps (SSE)** streaming each agent in real time (`intake -> rag -> duplicate -> policy -> routing -> predictive -> notification -> webhook -> action`).
6. Under **My Grievances**, show the drafted update: *"request has been logged and routed to Public Works Department; field inspection is pending"*, citing two resolved historical precedents. Status is `RESOLUTION_SUBMITTED` — **AI never closes on its own authority**.
7. Click **Confirm Resolution** -> status transitions to `CLOSED`. *(Optional 10s bonus: click **Dispute & Reopen** on another case to show automatic `DISPUTED -> REOPENED`.)*

---

## 1:40 – 2:30 | Scenario 2: Sensitive / Identity-Hiding Case -> Mandatory Human Review
1. In the Citizen chat, submit a sensitive Marathi complaint:
   > `नांदेड़ रेल्वे स्टेशन परिसरात महिलांना रोज छेडछाडीचा त्रास होत आहे, कृपया माझी ओळख गुप्त ठेवा.`
2. Confirm submission.
3. Point out in **My Grievances**:
   - Badge clearly says **`Awaiting human review (Sensitive / Identity-Hiding)`**.
   - Banner confirms *"Sensitive / Identity-Hiding — kept in mandatory human review"*. No auto-resolution draft is created.
4. Logout and sign in as **Officer** (`9000000002`).
5. Click the `SENSITIVE` filter -> click the case to open the Officer Drawer:
   - Exact deterministic policy rule cited: `POLICY_SENSITIVE_MANDATORY_HUMAN_REVIEW`.
   - `AI_SYSTEM` audit log recorded with model, confidence, timestamp, and concise reasoning.

---

## 2:30 – 3:30 | Scenario 3: Duplicate Incident Group (3 Reporters) + Pre-Breach SLA Escalation
1. Point out the **real DB metrics strip** and **Department Bottleneck Insights** card (e.g., Water Supply Department open queue + historical breach rate).
2. Click **Incident Groups**: show `INC-...` grouping **3 separate Ardhapur water pipeline burst reports** — every reporter keeps their own `GRV-...` reference number and independent status updates (never silently merged or deleted).
3. Filter `ESCALATED` (or click **Run Pre-Breach SLA Scan**): show the synthetic near-deadline case escalated **before** its SLA deadline passed, with `AI_SYSTEM` audit log and mock webhook dispatch.

---

## 3:30 – 4:20 | Langfuse Public Trace Walkthrough & Privacy Verification
1. Inside the Officer Drawer, click **Open trace in Langfuse**.
2. Walk judges down the exact span tree:
   `grievance_pipeline -> intake (intake_llm_extraction) -> rag_case_memory -> duplicate_detection -> policy_master_gate -> routing_deterministic -> predictive_sla_risk -> action_execution -> (notification_dispatch, webhook_dispatch)`.
3. Highlight:
   - Which historical cases RAG retrieved (category-filtered) and why the Policy Gate approved or blocked auto-resolution.
   - **Zero PII in the public trace**: no phone numbers, user names, user IDs, OTPs, or passwords.
4. Close with a quick mention of the **25-case multilingual eval (25/25)** and **LLM fallback/failure resilience** (Gemini -> Groq fallback, `ai_status=PENDING` + Officer Retry on full outage).
