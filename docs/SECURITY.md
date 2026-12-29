# Security Architecture

## Identity and Sessions

- Workspace identity is derived exclusively from the server-side `csv_workspace_session` HttpOnly cookie. Client-supplied `workspace_id`, `schema_name`, `table_name`, or role names are never accepted.
- Session tokens are `secrets.token_urlsafe(32)`; only their SHA-256 hashes are stored in `app_private.csv_workspaces.token_hash`.
- 24-hour sliding expiry on every valid request. `Secure` is enabled with `COOKIE_SECURE=true` in HTTPS production; `SameSite=Lax` works with the same-origin Vercel proxy.
- Never combine `allow_credentials=True` with wildcard CORS origins; `CORS_ORIGINS` is an explicit comma-separated origin list.

## Database Role Separation

| Role | Type | Purpose | Privileges |
|---|---|---|---|
| `analyst_reader` | LOGIN | Olist generated SQL | `SELECT` on Olist `public` tables only; no `app_private`, no `ws_*` |
| `ws_query_runner` | LOGIN | Workspace generated SQL | Non-privileged; no metadata access; member of per-workspace `ws_ro_*` NOLOGIN roles |
| `ws_ro_<uuid.hex>` | NOLOGIN | Per-workspace read boundary | `USAGE` on its own `ws_<uuid.hex>` schema and `SELECT` on registered tables only |
| `app_workspace_owner` *(recommended)* | LOGIN | Upload/cleanup/admin | Owns `app_private` metadata and `ws_*` schemas; `CREATEROLE` if dynamic role creation is needed; no `SUPERUSER`, `CREATEDB`, `BYPASSRLS` |

Generated user SQL is **never** executed with `DATABASE_URL` or the `postgres` role.

## SQL Validation

**Olist (`services/sql_validator.py`)**: single SQLGlot-parsed `exp.Query`, `SELECT INTO` rejected, only tables present in `public` allowed.

**Workspace (`workspace/sql_validator.py`)**:
- Single statement; only `exp.Select` / `exp.SetOperation`.
- AST-wide rejection of `DML`, `DDL`, `Alter`, `Create`, `Drop`, `TruncateTable`, `Transaction`, `Set`, `Grant`, `Revoke`, `Command`, `Into`, `Lock`, `LockingStatement`.
- Explicit allowlist of side-effect-free PostgreSQL functions; unknown/anonymous functions rejected.
- Only the deterministic workspace schema may be referenced; cross-database, catalog, and unqualified table references are rejected.
- All qualified columns checked against registered columns; CTE names may not shadow registered tables or columns, and CTEs may not be schema-qualified.

**Execution guards**:
- `SET TRANSACTION READ ONLY` (and `default_transaction_read_only=on` on dedicated engines).
- `statement_timeout` enforced both on connection and transaction-locally (`10000` ms).
- `SET LOCAL ROLE` for workspace queries; reverted when the transaction ends, with `pool_reset_on_return="rollback"`.
- Maximum 1,000 returned rows plus one extra row to flag truncation.

## Upload and Storage Guards

- Server-side limits: 10 files/workspace, 10 MB/file, 50 MB total/workspace, 100,000 rows/file, 100 columns/file.
- File size stored once in `app_private.csv_datasets.file_size_bytes` (not inside column metadata).
- Workspace-scoped advisory locks and `FOR UPDATE` row locks serialize quota checks, DDL, registration, and cleanup; all in one transaction so failures roll back completely.
- `process_csv` enforces UTF-8 decoding, cleans column names into safe identifiers, rejects duplicate cleaned column names, and infers a conservative type allowlist (`TEXT`, `BIGINT`, `DOUBLE PRECISION`, `BOOLEAN`).
- Identifiers are validated with strict regexes before quoting; schemas and roles are deterministically derived from UUIDs, never from user input.

## Error Handling and Logging

- User-facing errors avoid stack traces, connection strings, credentials, and raw PostgreSQL errors.
- `SQLAlchemyError` produces `503 {"detail": "Database connection unavailable"}`; unexpected upload/ask exceptions are logged server-side with exception details and reduced to generic messages.
- `/workspace/ask` returns a `generated_sql` field derived strictly from the validated query that was executed, with internal workspace schema/table identifiers rewritten to friendly CSV-filename aliases (`csv_workspace.<clean_filename>`); raw Gemini output is never returned. Internal `workspace_id`, `schema_name`, and `table_name` are also omitted from `/workspace/upload` and `/workspace/datasets` responses so workspace infrastructure is not exposed to clients.

## Deployment Security Checklist

1. Set `COOKIE_SECURE=true` and `COOKIE_SAMESITE=lax` on Render.
2. Set `CORS_ORIGINS` to the exact Vercel origin(s); never `*`.
3. Replace the Supabase `postgres` connection with `app_workspace_owner` after reviewing `database/least_privilege_roles.sql`.
4. Enforce SSL on all Supabase connections (`sslmode=require`); `ws_query_runner` requires an allowed SSL mode (`require`, `verify-ca`, or `verify-full`).
5. Rotate any previously disclosed `READONLY_DATABASE_URL` password.
6. Schedule `python -m app.workspace.cleanup` via Render Cron Job with **both** `DATABASE_URL` and `READONLY_DATABASE_URL` (the latter is validated at import by `app.database.Settings`).
7. Keep `/api/*` on the same-origin Vercel rewrite with `CDN-Cache-Control: no-store` so authenticated API responses are never cached at the edge.
8. Keep `.env` files out of Git; run the secret scan before pushing.

## Known Gaps

- No per-IP rate limiting on `/ask`, `/workspace/ask`, or `/workspace/upload` (consider a reverse-proxy rate limit or middleware before public launch).
- Expired workspaces persist until the cleanup cron runs.
- `CREATEROLE` on the application owner is required for dynamic per-workspace NOLOGIN role creation; a pre-provisioned role pool would remove this privilege.
