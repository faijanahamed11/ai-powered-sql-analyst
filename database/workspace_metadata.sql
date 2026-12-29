-- Workspace metadata schema and indexes.
-- Safe and idempotent: run on Supabase PostgreSQL before using the workspace
-- features. Does not touch Olist tables or data.

CREATE SCHEMA IF NOT EXISTS app_private;

REVOKE ALL ON SCHEMA app_private FROM PUBLIC, analyst_reader, ws_query_runner;

CREATE TABLE IF NOT EXISTS app_private.csv_workspaces (
    workspace_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    token_hash TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_activity_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE INDEX IF NOT EXISTS idx_csv_workspaces_expiry
    ON app_private.csv_workspaces (expires_at)
    WHERE is_active = TRUE;

CREATE TABLE IF NOT EXISTS app_private.csv_datasets (
    dataset_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL
        REFERENCES app_private.csv_workspaces (workspace_id) ON DELETE CASCADE,
    original_filename TEXT NOT NULL,
    schema_name TEXT NOT NULL,
    table_name TEXT NOT NULL,
    columns_metadata JSONB NOT NULL DEFAULT '[]'::jsonb,
    row_count BIGINT NOT NULL DEFAULT 0,
    file_size_bytes BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_csv_datasets_workspace
    ON app_private.csv_datasets (workspace_id);

-- Generated SQL is never executed as the owner role; keep metadata private.
REVOKE ALL ON ALL TABLES IN SCHEMA app_private FROM PUBLIC, analyst_reader, ws_query_runner;
