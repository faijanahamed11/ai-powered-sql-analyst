# Database Setup (Supabase PostgreSQL)

All scripts are templates with placeholders only. Never commit real passwords or print `.env` contents. Do not run destructive SQL against production without review and explicit approval.

## 1. Olist Schema and Data

Use the existing Olist scripts in `database/`:
- `database/schema.sql`
- `database/olist_schema.sql`
- `database/seed.sql`
- `database/import_olist.sql` / `database/import_reviews_staging.sql` (as needed)

Ensure Olist tables live in `public` and `analyst_reader` has `SELECT` on them only.

## 2. Workspace Metadata

Run on Supabase PostgreSQL:

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f database/workspace_metadata.sql
```

Creates `app_private.csv_workspaces` and `app_private.csv_datasets`, an expiry index, and revokes `app_private` access from `PUBLIC`, `analyst_reader`, and `ws_query_runner`. Idempotent.

## 3. Migration: Dedicated File-Size Accounting

**Status for the target Supabase database: already executed successfully. Do not run this migration again.** Fresh databases get `file_size_bytes` directly from `database/workspace_metadata.sql`; keep this script only as a record for upgrading other environments:

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f database/migrations/001_workspace_file_size_bytes.sql
```

This idempotent migration:
1. Adds `file_size_bytes BIGINT NOT NULL DEFAULT 0` if absent.
2. Backfills legacy rows using `MAX()` of any duplicated `columns_metadata[].file_size_bytes` (avoids multiplying by column count).
3. Strips the file-level `file_size_bytes` key from column metadata entries.
4. Legacy rows created before file-size tracking existed (no `file_size_bytes` anywhere in `columns_metadata`) backfill as `0`; their historical upload byte totals cannot be recovered. New uploads are tracked exactly once per dataset.

Fresh databases get the column directly from `database/workspace_metadata.sql`.

## 4. Dedicated Workspace Query Role

Run `database/workspace_roles.sql` as a role with `CREATEROLE` (Supabase `postgres`), replacing `<generated_strong_password>` with a newly generated secret stored only in `backend/.env`:

```sql
CREATE ROLE ws_query_runner NOLOGIN;
ALTER ROLE ws_query_runner LOGIN PASSWORD '<generated_strong_password>';
ALTER ROLE ws_query_runner SET default_transaction_read_only = on;
ALTER ROLE ws_query_runner SET statement_timeout = 10000;
```

Verify `ws_query_runner` is **not** a member of `pg_read_all_data`, `pg_write_all_data`, `supabase_admin`, `postgres`, or `service_role`.

Supabase shared pooler username format: `ws_query_runner.<project_ref>` on port **5432 (session mode)** — recommended for Render's IPv4 outbound network. Direct connections (port 5432 on `db.<project_ref>.supabase.co`) use `ws_query_runner` but require IPv6 or the Supabase IPv4 add-on. Avoid transaction mode (port 6543), which limits session state and prepared statements. `WORKSPACE_QUERY_DATABASE_URL` requires `sslmode=require` (or stricter).

## 5. Least-Privilege Application Owner (Recommended)

`database/least_privilege_roles.sql` prepares a migration template to replace the powerful `postgres` role used by `DATABASE_URL`:

- Creates `app_workspace_owner` (LOGIN, `CREATEROLE` only if dynamic NOLOGIN role creation is required; no `SUPERUSER`, `CREATEDB`, `BYPASSRLS`).
- Transfers ownership of `app_private.csv_workspaces` and `app_private.csv_datasets`.
- Revokes `app_private` from `analyst_reader`, `ws_query_runner`, and `PUBLIC`.
- Grants minimal `SELECT` on `public` for Olist schema inspection.

Review and execute manually with your DBA; then update `DATABASE_URL` in Render and restart the web service and cron job. This is **not** executed automatically by the application.

## 6. Connection Strings

Use `postgresql+psycopg://...` with `sslmode=require`:

| Setting | Role | Used for |
|---|---|---|
| `DATABASE_URL` | owner / `app_workspace_owner` | Workspace schemas, NOLOGIN roles, metadata, cleanup |
| `READONLY_DATABASE_URL` | `analyst_reader` | Olist generated SQL |
| `WORKSPACE_QUERY_DATABASE_URL` | `ws_query_runner` | Workspace generated SQL |

For Supabase's shared session pooler (port 5432, username `<role>.<project_ref>`), append `?sslmode=require`; for direct connections (port 5432, username `<role>`), use `sslmode=require` or `verify-full`. Remember to percent-encode reserved characters in passwords inside connection strings.

## 7. Verification Queries

```sql
-- Roles and attributes
SELECT rolname, rolcanlogin, rolsuper, rolcreaterole, rolcreatedb, rolbypassrls
FROM pg_roles
WHERE rolname IN ('analyst_reader', 'ws_query_runner', 'app_workspace_owner');

-- Metadata must not be readable by query roles (both false)
SELECT
  has_table_privilege('analyst_reader', 'app_private.csv_datasets', 'SELECT'),
  has_table_privilege('ws_query_runner', 'app_private.csv_datasets', 'SELECT');

-- Workspace metadata column
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema = 'app_private'
  AND table_name = 'csv_datasets'
  AND column_name = 'file_size_bytes';
```
