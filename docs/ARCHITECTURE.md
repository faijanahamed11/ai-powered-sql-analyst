# Architecture

## High-Level Flow

```mermaid
flowchart TB
    subgraph Client
        UI["React + Vite SPA<br/>Olist Dashboard | CSV Workspace"]
    end
    subgraph Edge
        V["Vercel<br/>/api/* rewrite"]
    end
    subgraph API["Render: FastAPI (Python 3.11)"]
        Olist["Olist pipeline<br/>schema_inspector → sql_generator → sql_validator → query_executor → result_explainer"]
        WS["Workspace routes<br/>session → quotas → storage → schema_inspector → sql_generator → validator → query_executor"]
        Cleanup["cleanup.py CLI<br/>Render Cron Job"]
    end
    subgraph DB["Supabase PostgreSQL"]
        Public["public: Olist tables"]
        Private["app_private:<br/>csv_workspaces, csv_datasets"]
        WSchemas["ws_&lt;32hex&gt;:<br/>registered CSV tables"]
        Roles["analyst_reader<br/>ws_query_runner<br/>ws_ro_&lt;32hex&gt;"]
    end
    Gemini["Gemini API"]

    UI -->|"same-origin /api/* + HttpOnly cookie"| V
    V -->|"rewrite preserves Set-Cookie"| API
    Olist -->|"READONLY_DATABASE_URL"| Roles
    Olist --> Public
    Olist --> Gemini
    WS -->|"DATABASE_URL (owner)"| Private
    WS -->|"DATABASE_URL (owner)"| WSchemas
    WS -->|"WORKSPACE_QUERY_DATABASE_URL"| Roles
    WS --> Gemini
    Cleanup -->|"DATABASE_URL (owner)"| Private
    Cleanup --> WSchemas
    Cleanup --> Roles
```

## Query Paths

### Olist (`POST /ask`)
1. `services/schema_inspector.py` reads `public` metadata.
2. `services/sql_generator.py` asks Gemini for a PostgreSQL `SELECT`.
3. `services/sql_validator.py` parses with SQLGlot (`read="postgres"`), enforces a single `exp.Query`, rejects `SELECT INTO` and tables outside `public`.
4. `services/query_executor.py` connects with `READONLY_DATABASE_URL` (`analyst_reader`), starts `SET TRANSACTION READ ONLY`, applies a 10 s statement timeout and fetches at most 1,000 rows + 1 truncation probe.
5. `services/result_explainer.py` asks Gemini to explain the result.

### CSV Workspace (`POST /workspace/ask`)
1. `workspace/session.py` resolves the active workspace solely from the `csv_workspace_session` cookie (SHA-256 hash lookup) and refreshes the 24 h expiry.
2. `workspace/schema_inspector.py` builds a `WorkspaceAllowlist` from `app_private.csv_datasets` for that `workspace_id` only; schema name is verified against the deterministic `ws_<uuid.hex>` name.
3. `workspace/sql_generator.py` generates SQL using only registered dataset tables/columns.
4. `workspace/sql_validator.py` parses with SQLGlot, rejects multiple statements, DML/DDL/admin constructs, disallowed functions, catalog/cross-schema references, unqualified tables, unknown qualifiers/columns, and CTE shadowing of registered names.
5. `workspace/query_connection.py` opens the dedicated `ws_query_runner` engine, verifies role membership/unprivileged status, asserts the workspace is active, and inside one transaction sets `statement_timeout=10000`, `SET TRANSACTION READ ONLY`, and `SET LOCAL ROLE "ws_ro_<uuid.hex>"`.
6. Results are capped at 1,000 rows and explained by Gemini. The validated executed SQL is rewritten with `format_validated_sql_for_display` into friendly `csv_workspace.<clean_filename>` aliases and returned as `generated_sql`; raw Gemini output and internal identifiers are never returned.

## Workspace Lifecycle

- **Creation/Restoration** (`POST /workspace` or first upload): generates a 32-byte cryptographically random token, stores only its SHA-256 hash with `expires_at = NOW() + 24 hours`, sets an HttpOnly cookie.
- **Sliding expiry**: every valid cookie use refreshes `expires_at` by 24 hours.
- **Upload** (`POST /workspace/upload`): validates CSV (10 MB, 100k rows, 100 columns), then inside one transaction acquires workspace+role advisory locks, locks the workspace row `FOR UPDATE`, checks 10-file / 50 MB quotas, creates the `ws_<hex>` schema and table, grants role access, and registers the dataset with `file_size_bytes`. Any error rolls back the entire transaction.
- **Manual clear** (`DELETE /workspace`): marks the workspace inactive, drops its deterministic schema `CASCADE`, revokes/drops its NOLOGIN role, deletes metadata, expires the cookie.
- **Automatic expiry cleanup** (`python -m app.workspace.cleanup`): scans expired/inactive workspace rows in bounded batches and uses the same guarded cleanup function; skips active workspaces and protected schemas (`public`, `app_private`).

## Lock Order

All workspace-mutating operations acquire advisory locks in one canonical order to avoid deadlocks:

1. `pg_advisory_xact_lock(hashtext(<workspace_uuid>))`
2. `pg_advisory_xact_lock(hashtext(<workspace_role_name>))`
3. `SELECT ... FROM app_private.csv_workspaces WHERE workspace_id = ... FOR UPDATE`

Implemented by `workspace/roles.acquire_workspace_locks()` and `workspace/manager.lock_active_workspace()`.

## Cookie / Networking Model

Production requests go through a same-origin Vercel rewrite:

`Browser (https://<vercel-domain>/api/workspace/*)` → `Vercel rewrite` → `https://<render-service>.onrender.com/workspace/*`

The browser sees only the Vercel origin, so the `HttpOnly` cookie set by Render (with `Secure`, `SameSite=Lax`) is persisted reliably without relying on cross-site cookies. Locally, Vite's `/api` proxy provides the same same-origin behavior. Explicit CORS origins remain configured for direct API access if needed.
