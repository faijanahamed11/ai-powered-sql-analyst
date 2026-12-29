# Nexus SQL Analyst — AI-Powered SQL Data Analyst Assistant

Ask natural-language questions about the Olist analytics database or upload your own CSV files into an isolated, temporary workspace and query them with Gemini-generated, validated, read-only PostgreSQL SQL.

## Features

### Olist Analytics
- Natural-language to PostgreSQL SQL generation (Gemini)
- Dynamic schema inspection and SQLGlot validation
- Restricted read-only query execution with statement timeout and 1,000-row cap
- Gemini-generated result explanations
- Results table, pagination, auto-generated charts, and CSV export

### CSV Workspace
- Cookie-based temporary workspaces with 24-hour sliding inactivity expiry
- Multi-file picker (`multiple`) and multi-file drag-and-drop
- Per-file upload progress and isolated error handling
- Server-enforced upload quotas: 10 files, 10 MB/file, 50 MB/workspace, 100,000 rows/file, 100 columns/file
- Workspace-specific PostgreSQL schema and NOLOGIN read-only role
- Workspace-specific SQL generation, validation, and execution
- Dataset list with storage usage and remaining slots, manual clear with confirmation
- Results table, pagination, auto-generated charts, and CSV export

### Security Foundation
- HttpOnly, SHA-256-hashed session tokens; workspace identity always derived from the server-side cookie
- Separate `analyst_reader` role for Olist queries
- Dedicated `ws_query_runner` login role + per-workspace `ws_ro_<32hex>` NOLOGIN roles
- `SET TRANSACTION READ ONLY`, `SET LOCAL ROLE`, 10 s statement timeout, 1,000-row cap
- SQLGlot allowlists, blocked DML/DDL/administrative functions, CTE shadowing checks
- Workspace-scoped advisory locks for atomic uploads and cleanup
- Automated expired-workspace cleanup CLI for scheduled jobs
- Workspace UUIDs, schema names, and table names are omitted from client responses; `/workspace/ask` returns only the sanitized, validated SQL that was executed

## Architecture

```mermaid
flowchart LR
    Browser -->|"/api/* (same origin)"| Vercel
    Vercel -->|"rewrite + cookies"| Render["Render: FastAPI"]
    Render -->|"DATABASE_URL (owner)"| Supabase[("Supabase PostgreSQL")]
    Render -->|"READONLY_DATABASE_URL (analyst_reader)"| Supabase
    Render -->|"WORKSPACE_QUERY_DATABASE_URL (ws_query_runner)"| Supabase
    Render --> Gemini["Gemini API"]
    Cron["Render Cron Job: python -m app.workspace.cleanup"] --> Supabase
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for details.

## Technology Stack

| Layer | Technologies |
|---|---|
| Backend | Python 3.11, FastAPI, SQLAlchemy, Pydantic Settings, SQLGlot, google-genai, pandas, psycopg |
| Frontend | React 19, Vite, Tailwind CSS, Recharts, lucide-react, react-markdown |
| Database | Supabase PostgreSQL |
| Hosting | Vercel (frontend), Render (backend + cleanup cron) |

## Project Structure

```
.
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI app, Olist /ask, CORS, error handling
│   │   ├── database.py             # Settings and SQLAlchemy engines
│   │   ├── services/               # Olist SQL generator, validator, executor, Gemini
│   │   └── workspace/              # Workspace routes, session, roles, storage, cleanup
│   ├── tests/                      # Pytest suite (Olist, isolation, quotas, cleanup)
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── App.jsx                 # Mode toggle + Olist dashboard
│   │   ├── CsvWorkspace.jsx        # CSV Workspace UI
│   │   └── apiConfig.js            # Environment-based API base (/api by default)
│   ├── vite.config.js              # Local /api proxy
│   ├── vercel.json                 # Production /api rewrite
│   └── .env.example
├── database/
│   ├── schema.sql, olist_schema.sql, seed.sql, import_olist.sql
│   ├── workspace_metadata.sql      # app_private tables and restricted grants
│   ├── workspace_roles.sql         # ws_query_runner setup template
│   ├── least_privilege_roles.sql   # Least-privilege app owner migration template
│   └── migrations/
│       └── 001_workspace_file_size_bytes.sql
├── docs/
│   ├── ARCHITECTURE.md
│   ├── SECURITY.md
│   ├── DATABASE_SETUP.md
│   └── DEPLOYMENT.md
└── render.yaml                     # Render Blueprint (web service + cleanup cron)
```

## Local Setup

### Prerequisites
- Python 3.11+
- Node.js 20+
- Supabase PostgreSQL database with Olist tables loaded

### Backend

```bash
cd backend
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in real credentials; never commit .env
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### Frontend

```bash
cd frontend
npm install
cp .env.example .env   # leave VITE_API_BASE_URL empty to use the Vite /api proxy
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api/*` to `http://127.0.0.1:8000`, so cookies stay same-origin.

### Environment Variables

Backend (`backend/.env`):

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Storage/owner connection (schemas, roles, metadata) |
| `READONLY_DATABASE_URL` | `analyst_reader` connection for Olist queries |
| `WORKSPACE_QUERY_DATABASE_URL` | `ws_query_runner` connection, SSL required |
| `GEMINI_API_KEY` | Gemini API key |
| `GEMINI_MODEL` | Model name (default `gemini-3.5-flash-lite`) |
| `CORS_ORIGINS` | Comma-separated explicit frontend origins |
| `COOKIE_SECURE` | `true` in HTTPS production |
| `COOKIE_SAMESITE` | `lax` recommended with same-origin proxy |
| `LOG_LEVEL` | Logging level (default `INFO`) |

Frontend (`frontend/.env`):

| Variable | Purpose |
|---|---|
| `VITE_API_BASE_URL` | Leave empty for same-origin `/api` proxy; optional explicit backend URL |
| `VITE_DEV_API_TARGET` | Optional local Vite `/api` proxy target (default `http://127.0.0.1:8000`); not used in production |

## Database Setup

See [docs/DATABASE_SETUP.md](docs/DATABASE_SETUP.md). Summary:

1. Load Olist schema/data (`database/schema.sql`, `database/olist_schema.sql`, `database/seed.sql` as needed).
2. Run `database/workspace_metadata.sql` to create `app_private` metadata tables.
3. `database/migrations/001_workspace_file_size_bytes.sql` was already applied on the target Supabase database — do **not** rerun it; keep it only for upgrading other environments.
4. Run `database/workspace_roles.sql` to create `ws_query_runner` with a generated password.
5. Optionally apply `database/least_privilege_roles.sql` to replace the powerful `postgres` connection with `app_workspace_owner`.

Required roles:
- `analyst_reader`: read-only access to Olist `public` tables only; **no** `app_private` or `ws_*` access.
- `ws_query_runner`: LOGIN, non-privileged, no metadata access; assumes per-workspace `ws_ro_<hex>` NOLOGIN roles.
- `app_workspace_owner` (recommended): owns `app_private.csv_workspaces`, `app_private.csv_datasets`, and dynamic `ws_*` schemas; has `CREATEROLE` only if dynamic role creation is required.

## API Endpoints

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/` | none | Service status |
| GET | `/health/db` | none | Database health check |
| GET | `/schema` | none | Olist schema inspection |
| POST | `/ask` | none | Olist natural-language query (`{"question": "..."}`) |
| POST | `/workspace` | cookie | Create or restore active workspace, refresh 24 h expiry |
| DELETE | `/workspace` | cookie | Clear current workspace (schema, role, metadata, cookie) |
| POST | `/workspace/upload` | cookie | Upload one CSV (`multipart/form-data`, field `file`) |
| GET | `/workspace/datasets` | cookie | List datasets and quota usage (`file_count`, `used_bytes`, limits) |
| POST | `/workspace/ask` | cookie | Ask a question about workspace CSV datasets |

Workspace identity is derived only from the `csv_workspace_session` HttpOnly cookie; client-supplied workspace IDs, schema names, table names, and role names are never trusted.

## Testing

```bash
cd backend
./venv/bin/python -m pytest tests -q --tb=short

cd ../frontend
npm test
npm run lint
npm run build
```

Most tests mock Gemini (`_mock_gemini` in `backend/tests/test_workspace_ask.py`) to avoid external API calls. Real Gemini integration and browser deployment verification remain manual checks.

## Deployment

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). No deployment is performed automatically.

## Screenshots

_Screenshots can be added here later:_
- `docs/screenshots/olist-dashboard.png` — Olist Analytics dashboard with chart and results table
- `docs/screenshots/csv-workspace.png` — CSV Workspace upload activity, dataset list, and quota display

## Known Limitations

- Expired workspaces are removed only when the Render Cron Job runs (hourly by default) or when `python -m app.workspace.cleanup` is executed manually.
- Uploads are processed sequentially in the frontend; concurrent backend uploads are serialized per workspace via PostgreSQL advisory locks.
- `/ask` and `/workspace/ask` rely on Gemini; API outages are reported as `503` with a user-friendly message.
- Query results are capped at 1,000 rows; charts and pagination operate on the returned rows only.
- `DATABASE_URL` still requires `CREATEROLE` unless per-workspace roles are pre-provisioned externally.
- CSV column types are inferred conservatively (`TEXT`, `BIGINT`, `DOUBLE PRECISION`, `BOOLEAN`).
- The Vite production bundle is ~842 kB minified (~242 kB gzip); Vite emits a chunk-size warning, but code splitting was intentionally deferred to avoid unnecessary complexity.
