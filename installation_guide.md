# Installation Guide — Complain Solver

Step-by-step instructions to set up and run **Complain Solver** locally on Windows, macOS, or Linux.

---

## 1. Prerequisites
- **Python 3.11+**
- **Node.js 20+** and **npm**
- **Git**

---

## 2. Clone the Repository
```powershell
git clone https://github.com/Sampada-06/complain-solver.git
cd complain-solver
```

---

## 3. Configure Environment Variables
Copy `.env.example` to `.env` and fill in your keys (see [environment_configuration.md](environment_configuration.md) for details):

```powershell
Copy-Item .env.example .env
```

*(Optional)* For **Firebase Phone OTP**, create `frontend/.env` with your 6 `VITE_FIREBASE_*` keys.

---

## 4. Backend Setup (Python + FastAPI)

### Windows (PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### macOS / Linux
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

*(Tip: For slim cloud deployments using Gemini API embeddings instead of local HuggingFace/PyTorch, use `backend/requirements.render.txt`.)*

---

## 5. Initialize Data & Vector Store (Idempotent)
Run these once on a fresh database:

```powershell
python scripts\import_data.py
python scripts\build_vector_store.py
```

*(Optional)* Seed the synthetic demo scenarios:
```powershell
python scripts\seed_demo.py
```

---

## 6. Start Backend & Frontend

### Terminal 1 — Backend API (`http://localhost:8000`)
```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --port 8000
```
Health check: `http://localhost:8000/health`

### Terminal 2 — Frontend UI (`http://localhost:5173`)
```powershell
cd frontend
npm install
npm run dev
```
Open **http://localhost:5173** in Chrome or Edge (recommended for voice dictation and read-aloud).

---

## 7. Demo Login Credentials *(local password: `123456`)*

| Role | Mobile Number(s) | Department |
|---|---|---|
| **Citizen** | `9000000001` | — |
| **Admin (Supervisor)** | `9000000003` | All Departments |
| **Officer — Public Works** | `9000000002` | `D001` |
| **Officer — Water Supply** | `9000000007` | `D002` |
| **Officer — Sanitation** | `9000000005` | `D003` |
| **Officer — Electricity** | `9000000008` | `D005` |
| **Officer — Women Support** | `9000000006` | `D017` |
| **Field Workers** | `8100000101–103`, `8100000201–203`, `8100000301–303`, `8100000501–503`, `8100001701–703` | `D001`, `D002`, `D003`, `D005`, `D017` |

---

## 8. Verify Everything Works
```powershell
# Backend tests
.\.venv\Scripts\pytest.exe -v

# 25-case multilingual evaluation suite
.\.venv\Scripts\python.exe scripts\run_eval.py

# Frontend TypeScript & production build
npm --prefix frontend run build
```

---

## 9. Common Troubleshooting
- **Windows PowerShell `&&` error**: Use `;` instead of `&&` when chaining commands in PowerShell 5.1.
- **`EPERM` on `npm install`**: Re-run `npm install` once or twice; this is transient on Windows.
- **Email not sending on Render Free Tier**: Render Free Tier blocks outbound SMTP ports (`25/465/587`). Gmail SMTP works locally; production needs an HTTPS email API (e.g. Resend).
- **Firebase Phone OTP `auth/billing-not-enabled`**: On the free Spark plan, use pre-configured test phone numbers in Firebase Console.
