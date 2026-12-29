# Deployment Guide (Neon + Render + Vercel)

Every `git push` to your GitHub `main` branch automatically redeploys both backend and frontend.

---

## Step 1 — Push Your Code to GitHub
Make sure `.env`, `*.db`, `data/chroma/`, and `.llm_cache/` stay ignored (they already are in `.gitignore`):
```powershell
git push origin main
```

---

## Step 2 — Create Free PostgreSQL Database (Neon)
1. Go to https://neon.tech → create a free project (`complain-solver`).
2. Copy the **Connection String** (looks like `postgresql://user:pass@ep-xxx.neon.tech/neondb?sslmode=require`).

*(Why PostgreSQL? Free hosting disks reset on redeploy, so PostgreSQL keeps all registered users, grievances, escalations, and audit logs permanently.)*

---

## Step 3 — Deploy Backend on Render
1. Go to https://render.com → **New** → **Blueprint** → select your GitHub repo (`render.yaml` is already included).
   - *(Or **New Web Service** with Build: `pip install -r backend/requirements.render.txt`, Start: `python scripts/import_data.py && python scripts/build_vector_store.py && uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT`)*
2. Fill in the prompted Environment Variables:
   - `DATABASE_URL` → your Neon PostgreSQL connection string
   - `GEMINI_API_KEY`, `GROQ_API_KEY`
   - `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`
   - `SEED_OFFICER_PASSWORD`, `SEED_ADMIN_PASSWORD`, `SEED_CITIZEN_PASSWORD` → strong passwords for your staff accounts
   - `CORS_ORIGINS` → leave temporarily as `http://localhost:5173`, then update after Step 4 with your Vercel URL (`https://your-app.vercel.app`)
3. Deploy and copy your live backend URL (e.g. `https://complain-solver-api.onrender.com`).
4. Verify `https://complain-solver-api.onrender.com/health` returns `{"status": "ok", ...}`.

> **Tip:** Render's free tier sleeps after ~15 min idle (~30–50s wake-up on the first request). Open the site 1 minute before presenting to judges.

> **Vector Store note:** `scripts/build_vector_store.py` embeds the 800 historical rows with `gemini:gemini-embedding-001` (batched in 8 API calls) on startup if ChromaDB is empty. If you later attach a Render persistent disk mounted at `/opt/render/project/src/data/chroma`, it runs only once.

---

## Step 4 — Deploy Frontend on Vercel
1. Go to https://vercel.com → **Add New Project** → import your GitHub repo.
2. Set **Root Directory** to `frontend`.
3. Add one **Environment Variable**:
   - `VITE_API_BASE_URL` = `https://complain-solver-api.onrender.com` *(no trailing slash)*
4. Click **Deploy** and copy your live frontend URL (e.g. `https://complain-solver.vercel.app`).

---

## Step 5 — Connect CORS (Final 30 Seconds)
1. Go back to **Render → complain-solver-api → Environment**.
2. Set `CORS_ORIGINS` = `https://complain-solver.vercel.app` *(comma-separated if you add custom domains)*.
3. Save (Render auto-restarts).

---

## Making Changes After Deploying
Edit locally → test → push:
```powershell
git add .
git commit -m "your change"
git push origin main
```
Both Vercel and Render automatically rebuild and update your live site in ~1–2 minutes!
