# Deployment Guide — Vercel + Render + Supabase

This guide walks through a manual production deployment. **Nothing has been deployed, committed, or pushed.** Configuration files are prepared; every cloud/database action below is yours to perform.

## What Is Already Prepared vs. What You Must Do

| Prepared in this repository (done) | Actions you must perform manually |
|---|---|
| `render.yaml`: Python web service + hourly cleanup Cron Job | Create the Render Blueprint (or set up both services manually) and enter secret env vars |
| `frontend/vercel.json`: Vite build settings, `/api/:path*` rewrite, SPA fallback, no-store API headers | Replace `<your-render-service>.onrender.com` with your real Render URL after Render is deployed, then redeploy frontend |
| `backend/.env.example`, `frontend/.env.example`: all real variable names | Enter real values in Render/Vercel dashboards; never commit `.env` |
| SQL templates in `database/` | Run only the applicable scripts listed in section 2 on Supabase |
| `docs/ARCHITECTURE.md`, `docs/SECURITY.md`, `docs/DATABASE_SETUP.md` | Verify roles, cookies, cleanup, and both features after deploying |

> **Already completed on your Supabase database:** `database/migrations/001_workspace_file_size_bytes.sql` was executed successfully. **Do not run it again.**

---

## 1. Supabase Preparation

1. Open your Supabase project dashboard and note:
   - **Project Reference** (used in pooler usernames like `<role>.<project_ref>`).
   - **Connect** → connection strings. Render's outbound network is IPv4, so use the **shared pooler in session mode (port 5432)**: `aws-<index>-<region>.pooler.supabase.com:5432`, username `<role>.<project_ref>`, with `?sslmode=require` appended.
   - Avoid the **transaction pooler (port 6543)** for this app: it limits session state and prepared statements. Direct connections (port 5432, `db.<project_ref>.supabase.co`) require IPv6 or Supabase's IPv4 add-on.
2. Verify Olist tables are loaded in `public` and that `analyst_reader` has `SELECT` on them only (see `docs/DATABASE_SETUP.md` section 1). Load `database/schema.sql`, `database/olist_schema.sql`, `database/seed.sql`, `database/import_olist.sql` **only if they are not already loaded**.
3. Use the Supabase SQL Editor or `psql` with the `postgres` connection to run the required scripts below. Do not run any SQL against production data without reviewing it first.

## 2. Required Manual SQL Scripts on Supabase

| Script | Status for your database | What it does |
|---|---|---|
| `database/migrations/001_workspace_file_size_bytes.sql` | **Already executed by you — do NOT rerun** | Added `file_size_bytes` and cleaned legacy metadata |
| `database/workspace_metadata.sql` | Run only if `app_private.csv_workspaces` / `app_private.csv_datasets` are missing; safe/idempotent | Creates `app_private` metadata tables, index, and revokes metadata access from `PUBLIC`, `analyst_reader`, `ws_query_runner` |
| `database/workspace_roles.sql` | **Required if `ws_query_runner` does not exist yet** | Creates the dedicated LOGIN role with `default_transaction_read_only=on` and `statement_timeout=10000` |
| `database/least_privilege_roles.sql` | **Optional — requires DBA review** | Migration template to move ownership from `postgres` to `app_workspace_owner` (with `CREATEROLE` only) |

For `database/workspace_roles.sql`: replace `<generated_strong_password>` with a newly generated secret (for example `openssl rand -base64 32`), save it only in your password manager, and use it in `WORKSPACE_QUERY_DATABASE_URL`. Confirm `ws_query_runner` is **not** a member of `pg_read_all_data`, `pg_write_all_data`, `supabase_admin`, `postgres`, or `service_role`.

Since migration 001 succeeded, `app_private.csv_datasets` already exists. To confirm the metadata schema is ready, run the verification queries in `docs/DATABASE_SETUP.md` section 7 (read-only `SELECT`s; no changes).

**Privilege requirement:** the `DATABASE_URL` account must be able to `CREATE SCHEMA`, `CREATE ROLE` (for dynamic `ws_ro_<32hex>` NOLOGIN roles), and `GRANT` on its own schemas. Supabase's `postgres` role already has `CREATEROLE`; if you later adopt `app_workspace_owner`, keep `CREATEROLE` enabled unless you pre-provision workspace roles externally. If `CREATE ROLE` is unavailable on your account, CSV uploads will fail — see Troubleshooting.

---

## 3. Render Account and Web Service Setup

**Option A — Blueprint (recommended):** `render.yaml` is at the repository root.

1. Push your repository to GitHub first (see section 14).
2. Render Dashboard → **New** → **Blueprint** → connect your GitHub repository.
3. Before deploying, edit `render.yaml` and replace `https://<your-vercel-domain>.vercel.app` in `CORS_ORIGINS` with your real Vercel origin (you may deploy Vercel first to get it, or update and redeploy Render later).
4. Fill in the `sync: false` secrets when Render prompts you (section 4). Render only prompts for `sync: false` values during **initial Blueprint creation**; add any later secrets manually in the dashboard.
5. Render creates both the web service and the hourly cleanup Cron Job (both are entries under `services` in `render.yaml`, with `PYTHON_VERSION=3.11.9` set as an env var).

**Option B — Manual Web Service:** Render Dashboard → **New** → **Web Service** → connect GitHub:

| Setting | Value |
|---|---|
| Root Directory | `backend` |
| Runtime | Python 3.11 |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Health Check Path | `/health/db` |

## 4. Render Web Service Environment Variables

Enter these in Render → your web service → **Environment**:

| Variable | Required | Value / Where to get it |
|---|---|---|
| `DATABASE_URL` | Yes | Supabase session-pooler URL for the owner/`postgres` role, e.g. `postgresql+psycopg://postgres.<project_ref>:<password>@<pooler-host>:5432/postgres?sslmode=require` |
| `READONLY_DATABASE_URL` | Yes | Same host/port/DB with `analyst_reader.<project_ref>` and its password |
| `WORKSPACE_QUERY_DATABASE_URL` | Yes | Same host/port/DB with `ws_query_runner.<project_ref>` and its password; `sslmode=require` is mandatory |
| `GEMINI_API_KEY` | Yes | Google AI Studio API key (server-side only) |
| `CORS_ORIGINS` | Yes | Your exact Vercel origin, e.g. `https://ai-sql-analyst.vercel.app` (comma-separated if multiple; never `*`) |
| `COOKIE_SECURE` | Yes | `true` |
| `COOKIE_SAMESITE` | Yes | `lax` |
| `GEMINI_MODEL` | No | Default `gemini-3.5-flash-lite` |
| `LOG_LEVEL` | No | Default `INFO` |
| `PYTHON_VERSION` | No | `3.11.9` (set in `render.yaml`; selects the Render Python runtime) |

Percent-encode special characters in passwords inside connection strings (for example `@` → `%40`, `#` → `%23`).

## 5. Render Cron Job Setup

**If using the Blueprint**, this job is already configured: hourly (`0 * * * *`), root `backend`, `pip install -r requirements.txt`, `python -m app.workspace.cleanup`.

**Manual setup:** Render Dashboard → **New** → **Cron Job** → connect GitHub:

| Setting | Value |
|---|---|
| Root Directory | `backend` |
| Schedule | `0 * * * *` (hourly) |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `python -m app.workspace.cleanup` |

Cron Job environment variables:

| Variable | Required | Why |
|---|---|---|
| `DATABASE_URL` | Yes | Used by cleanup to drop expired schemas, roles, and metadata |
| `READONLY_DATABASE_URL` | Yes | `app.database.Settings` validates both DB URLs at import time, even though cleanup does not open the read-only engine |
| `LOG_LEVEL` | No | Default `INFO`; cleanup logs `Workspace cleanup summary: {...}` |

If `READONLY_DATABASE_URL` is omitted, the Cron Job crashes on startup with a settings validation error (`failed: 1`). Add it and redeploy the Cron Job.

## 6. Vercel Project Setup

1. Vercel Dashboard → **Add New** → **Project** → import your GitHub repository.
2. **Root Directory**: `frontend`.
3. **Framework Preset**: Vite (auto-detected).
4. **Build Command**: `npm run build`.
5. **Output Directory**: `dist`.
6. `frontend/vercel.json` already declares the build command, output directory, `/api/:path*` rewrite, SPA fallback (`/:path*` → `/index.html`), and `CDN-Cache-Control: no-store` on `/api/*`.

## 7. Vercel Environment Variables

| Variable | Value | Notes |
|---|---|---|
| `VITE_API_BASE_URL` | *(leave empty)* | Empty means same-origin `/api` proxy |
| `VITE_DEV_API_TARGET` | *(not needed in production)* | Local Vite dev proxy target only; default `http://127.0.0.1:8000` |

**Never** put `GEMINI_API_KEY`, `DATABASE_URL`, or any PostgreSQL password in Vercel: every `VITE_*` variable is embedded in the public browser bundle.

## 8. Connecting Vercel to Render

Vercel `vercel.json` **does not support environment variables in rewrite destinations**, so the Render URL must be written literally:

1. Deploy the Render web service first and copy its URL, e.g. `https://ai-sql-analyst-api.onrender.com`.
2. In `frontend/vercel.json`, replace `https://<your-render-service>.onrender.com/:path*` with `https://ai-sql-analyst-api.onrender.com/:path*` (no trailing slash).
3. Commit that change and redeploy Vercel (or edit the rewrite and redeploy).

Traffic flow:

```text
Browser (https://<your-vercel-domain>/api/workspace/ask)
  → Vercel rewrite → https://<your-render-service>.onrender.com/workspace/ask
  → Set-Cookie: csv_workspace_session=...; HttpOnly; Secure; SameSite=Lax
  → browser stores it on <your-vercel-domain> (same origin)
```

Because `/api/*` is a **rewrite** (not a redirect), the browser URL stays on Vercel, cookies stay same-origin, and there is no redirect loop. The `/:path*` SPA fallback comes **after** the `/api/:path*` rule, so API calls are never sent to `index.html`. Local Vite dev uses the equivalent `/api` → `http://127.0.0.1:8000` proxy with `/api` stripped, so local and production behavior match.

---

## 9. Testing Olist Analytics (Manual)

1. `curl https://<your-render-service>.onrender.com/health/db` → `{"database": "connected", "test_result": 1}`.
2. Open `https://<your-vercel-domain>` → **Olist Dashboard**.
3. Ask e.g. `How many products are there?`. Verify: AI explanation, Query Results table with rows, Generated SQL code block, Copy SQL button, pagination, chart when applicable, and Download CSV.
4. Open DevTools → Network → confirm `/api/ask` returns `200` and no request goes to `http://127.0.0.1:8000`.

## 10. Testing CSV Workspace (Manual)

1. Switch to **CSV Workspace**. Verify quota text: 10 file slots, `0 B / 50.0 MB`, and the 24-hour expiry notice.
2. Select or drag-drop 2–3 small CSVs at once (e.g. `region,sales\nNorth,120\nEast,210\n`). Verify:
   - Each file uploads sequentially with its own progress bar and success message.
   - Dataset list shows each file, row count, and columns; storage usage matches total bytes; remaining slots decrease.
3. Ask e.g. `Total sales by region`. Verify: AI Analysis, Data Visualization, Query Results table/pagination/Download CSV, and the **Generated SQL** section showing friendly `csv_workspace.<clean_filename>` aliases (no `ws_<hex>` schema, table hash, role name, or workspace UUID) plus the Copy SQL button.
4. Use **Clear Workspace** → confirm the dialog → verify success notice and fresh 10 slots / `0 B`; upload again to confirm a new workspace works.
5. Confirm `/api/workspace/upload`, `/api/workspace/datasets`, `/api/workspace/ask`, and `DELETE /api/workspace` all return `200` in DevTools.

## 11. Testing Cookies and Session Persistence (Manual)

1. In DevTools → Application → Cookies → `https://<your-vercel-domain>`, check `csv_workspace_session`:
   - `HttpOnly: ✓`, `Secure: ✓`, `SameSite: Lax`, `Path: /`, `Max-Age: 86400`.
   - No cookie should be set on the Render domain directly (the browser only talks to Vercel).
2. Upload a CSV, then reload the page. The dataset list and quota should be restored (24-hour sliding expiry refreshed).
3. Confirm requests to `/api/workspace/*` include the `Cookie` header and responses include `Set-Cookie` when refreshed.
4. If cookies are rejected, verify `COOKIE_SECURE=true`, `COOKIE_SAMESITE=lax`, `CORS_ORIGINS` exactly matches the Vercel origin, and the rewrite destination has no trailing slash.

## 12. Testing Workspace Cleanup (Manual)

1. Render Dashboard → Cron Job → **Logs** after the next hourly run (or trigger a manual run if available).
2. Confirm the command `python -m app.workspace.cleanup` exits cleanly and logs `Workspace cleanup summary: {'candidates': ..., 'cleaned': ..., 'failed': 0}`.
3. To test expiry end-to-end without waiting 24 hours, create a disposable workspace on a staging database, set its `expires_at` to the past, run cleanup, and verify its `ws_<hex>` schema, `ws_ro_<hex>` role, and `app_private` rows are removed. **Do not modify live user workspaces.**
4. If `failed > 0`, inspect the Cron Job logs for `CREATE ROLE` / `DROP ROLE` permission errors or missing env vars.

## 13. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Cron Job logs show `Settings` validation error / `READONLY_DATABASE_URL` missing | `app.database.Settings` requires both DB URLs at import | Add `READONLY_DATABASE_URL` to the Cron Job env vars and redeploy |
| Render web service fails `/health/db` or `503 Database connection unavailable` | Wrong Supabase host/port/username/password, missing `sslmode=require`, or pooler auth delay | Copy the **session pooler** string from Supabase Connect; use `<role>.<project_ref>`; percent-encode password; check Render logs |
| Supabase `28P01` for custom `ws_query_runner` / `app_workspace_owner` through pooler | Custom role not yet propagated to Supavisor or wrong username | Wait briefly and retry; verify role exists and has `LOGIN`; check Supabase pooler logs; as fallback use direct connection with IPv4 add-on |
| CSV upload fails with `permission denied to create role` | `DATABASE_URL` role lacks `CREATEROLE` | Use Supabase `postgres` for `DATABASE_URL`, or grant `CREATEROLE` to `app_workspace_owner` after DBA review |
| `403` / CORS error in browser when calling `/api/*` | `CORS_ORIGINS` does not include the exact Vercel origin (or has a trailing slash mismatch) | Set `CORS_ORIGINS=https://<your-vercel-domain>.vercel.app` on Render and restart |
| `/api/*` returns Vercel 404 or HTML | `<your-render-service>.onrender.com` placeholder still in `frontend/vercel.json`, or `/api/:path*` rule missing | Replace placeholder with real Render URL and redeploy Vercel |
| Workspace session lost after reload | `COOKIE_SECURE` not `true` on HTTPS, or cross-origin direct API call | Use the `/api` proxy; confirm `COOKIE_SECURE=true` and `SameSite=Lax` |
| First request after idle is slow or 502 | Render free-tier cold start | Expected; retry, or upgrade the Render plan / keep the service warm |
| `/ask` returns 503 "AI service is temporarily unavailable" | Invalid/rate-limited Gemini key or Gemini outage | Verify `GEMINI_API_KEY` on Render and check Render runtime logs |
| Workspace storage shows `0 B` for very old datasets | Pre-migration rows had no size tracked | Migration 001 was already applied; old rows without recorded bytes cannot be recovered; new uploads are exact |

## 14. Push to GitHub (Manual)

Review the diff and secret scan before staging; do not commit `.env` files:

```bash
cd ~/Projects/ai-sql-analyst
git status --short
git grep -n -I -E '(AIza[0-9A-Za-z_-]{20,}|-----BEGIN .*PRIVATE KEY-----|PASSWORD *= *[^<])' || true
git add -A
git commit -m "Prepare deployment configuration and docs"
git branch -M main
git remote add origin https://github.com/<your-username>/<your-repo>.git
git push -u origin main
```

`.DS_Store` and `backend/olist_backup.dump` are untracked from the Git index but remain on disk locally. After pushing, complete sections 3–12 above. **No deployment is performed by this repository.**
