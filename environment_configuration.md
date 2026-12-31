# Environment Configuration — Complain Solver

Never commit `.env` or `frontend/.env` to Git. Keep real API keys, passwords, and secrets strictly local or in your hosting provider's dashboard (Render / Vercel).

---

## 1. Backend Environment (`.env` in project root)

Copy `.env.example` to `.env` and configure the variables below:

### Application & Database
| Variable | Purpose | Default / Example |
|---|---|---|
| `APP_ENV` | Runtime mode (`development` enables `/debug/llm-test`) | `development` |
| `DATABASE_URL` | SQLite locally or PostgreSQL URL in production | `sqlite:///./complain_solver.db` |
| `CORS_ORIGINS` | Comma-separated allowed frontend origins | `http://localhost:5173,http://127.0.0.1:5173` |

### Authentication & Demo Passwords
| Variable | Purpose | Default / Example |
|---|---|---|
| `JWT_SECRET` | Secret used to sign JWT session tokens | *(long random string)* |
| `SEED_CITIZEN_PASSWORD` | Password for seeded citizen account (`9000000001`) | `123456` |
| `SEED_OFFICER_PASSWORD` | Password for seeded department officers & workers | `123456` |
| `SEED_ADMIN_PASSWORD` | Password for seeded admin account (`9000000003`) | `123456` |

### Central LLM Manager & Embeddings
| Variable | Purpose | Default / Example |
|---|---|---|
| `LLM_PRIMARY` | Primary provider & model (`provider:model`) | `gemini:gemini-2.5-flash` |
| `LLM_SECONDARY` | First fallback provider & model | `groq:openai/gpt-oss-20b` |
| `LLM_TERTIARY` | Second fallback provider & model | `openrouter:google/gemini-2.0-flash-001` |
| `GEMINI_API_KEY` | Google Gemini API key | *(required for Gemini LLM/embeddings)* |
| `GROQ_API_KEY` | Groq API key (optional fallback) | *(blank if unused)* |
| `OPENROUTER_API_KEY` | OpenRouter API key (optional fallback) | *(blank if unused)* |
| `OLLAMA_BASE_URL` | Local Ollama endpoint (optional offline fallback) | `http://localhost:11434` |
| `OLLAMA_MODEL` | Local Ollama model name | `llama3.2` |
| `EMBEDDING_MODEL` | `gemini:gemini-embedding-001` or HuggingFace model name | `gemini:gemini-embedding-001` |
| `LLM_CACHE` | Enable disk caching in dev (`1` = on, `0` = off) | `1` |
| `LLM_CACHE_DIR` | Directory for cached LLM & embedding responses | `.llm_cache` |

### Observability & Webhooks
| Variable | Purpose | Default / Example |
|---|---|---|
| `LANGFUSE_PUBLIC_KEY` | Langfuse Cloud public key | *(optional)* |
| `LANGFUSE_SECRET_KEY` | Langfuse Cloud secret key | *(optional)* |
| `LANGFUSE_HOST` | Langfuse Cloud endpoint | `https://cloud.langfuse.com` |
| `LANGFUSE_PROJECT_ID` | Langfuse project ID for clickable trace links | *(optional)* |
| `WEBHOOK_URL` | Mock receiver or n8n/Zapier webhook target | `http://localhost:8000/api/webhooks/mock-receiver` |

### Gmail SMTP Email Notifications *(Optional)*
Falls back to `SENT_MOCK` when `SMTP_USER` or `SMTP_PASSWORD` is blank.

| Variable | Purpose | Default / Example |
|---|---|---|
| `SMTP_HOST` | SMTP server host | `smtp.gmail.com` |
| `SMTP_PORT` | SMTP TLS port | `587` |
| `SMTP_USER` | Sender Gmail address | `your-app@gmail.com` |
| `SMTP_PASSWORD` | 16-character Google **App Password** *(not normal password)* | *(16 chars, no spaces)* |
| `SMTP_FROM_NAME` | Display name on outgoing emails | `Complain Solver` |

> **Cloud note:** Render Free Tier blocks outbound SMTP ports (`25/465/587`). Gmail SMTP works locally; for live email delivery on Render Free Tier, switch to an HTTPS email API (e.g. Resend).

---

## 2. Frontend Environment (`frontend/.env`)

Optional — required only if enabling **Firebase Phone OTP** login:

| Variable | Description |
|---|---|
| `VITE_FIREBASE_API_KEY` | Firebase Web API key |
| `VITE_FIREBASE_AUTH_DOMAIN` | `<project-id>.firebaseapp.com` |
| `VITE_FIREBASE_PROJECT_ID` | Firebase project ID |
| `VITE_FIREBASE_STORAGE_BUCKET` | `<project-id>.firebasestorage.app` |
| `VITE_FIREBASE_MESSAGING_SENDER_ID` | Firebase messaging sender ID |
| `VITE_FIREBASE_APP_ID` | Firebase Web app ID |

> **Free-tier note:** Firebase Spark plan restricts live carrier SMS OTP. Add test phone numbers under **Authentication → Sign-in method → Phone → Phone numbers for testing** in the Firebase Console.
