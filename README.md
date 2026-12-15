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

Demo seeded accounts (synthetic, non-operational mobiles; passwords come from `.env` via `SEED_CITIZEN_PASSWORD`, `SEED_OFFICER_PASSWORD`, `SEED_ADMIN_PASSWORD` — never hardcoded in source control; if unset, ephemeral random passwords are generated on seed):
- **Citizen**: mobile `9000000001` (`SEED_CITIZEN_PASSWORD`)
- **Officer**: mobile `9000000002` (`SEED_OFFICER_PASSWORD`)
- **Admin**: mobile `9000000003` (`SEED_ADMIN_PASSWORD`)

### Offline Mode & HuggingFace Embedding Cache
`scripts/build_vector_store.py` uses the local multilingual model `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (no paid embedding API calls). After the first download, HuggingFace caches the weights locally at:
- **Windows**: `%USERPROFILE%\.cache\huggingface\hub\models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2`
- **Linux / macOS**: `~/.cache/huggingface/hub/models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2`

You can override the cache root with the `HF_HOME` environment variable. Once cached, embeddings work completely offline by setting `HF_HUB_OFFLINE=1` (and `TRANSFORMERS_OFFLINE=1`).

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
