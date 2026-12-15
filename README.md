# Complain Solver

Agentic AI Grievance Redressal Ecosystem (English / Hindi / Marathi) built with FastAPI, SQLAlchemy, ChromaDB, local multilingual `sentence-transformers`, LangGraph, Langfuse, and React + TypeScript + Tailwind + shadcn/ui.

See [SPEC.md](SPEC.md) for the single source of truth and [docs/data_profile.md](docs/data_profile.md) for the raw dataset profile.

## Prerequisites
- Python 3.11+
- Node.js 20+
- Git

## Setup

### 1. Environment Variables
Copy `.env.example` to `.env` and fill in your API keys (never commit `.env`):

```powershell
Copy-Item .env.example .env
```

### 2. Backend Setup
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
```

### 3. Import Data & Build Vector Store
Both scripts are idempotent (safe to re-run):

```powershell
python scripts\import_data.py
python scripts\build_vector_store.py
```

Test a Marathi vector query:
```powershell
python scripts\build_vector_store.py --query "आमच्या गावात रस्त्यावर मोठे खड्डे पडले आहेत" --top-k 5
```

### 4. Run Backend API
```powershell
uvicorn backend.app.main:app --reload --port 8000
```

- Health check: `GET http://localhost:8000/health`
- Dev-only LLM + Langfuse test: `POST http://localhost:8000/debug/llm-test`
- JWT Login: `POST http://localhost:8000/api/auth/login`

Demo seeded accounts (synthetic, non-operational mobiles):
- **Citizen**: `9000000001` / `citizen123`
- **Officer**: `9000000002` / `officer123`
- **Admin**: `9000000003` / `admin123`

### 5. Run Frontend
```powershell
cd frontend
npm install
npm run dev
```

Production build check:
```powershell
cd frontend
npm run build
```

### 6. Run Tests
```powershell
.\.venv\Scripts\pytest.exe backend\tests
```
