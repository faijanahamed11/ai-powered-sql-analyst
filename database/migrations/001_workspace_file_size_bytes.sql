-- Idempotent migration: store uploaded CSV size once per dataset.
--
-- Run manually on Supabase PostgreSQL before deploying the updated backend:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f database/migrations/001_workspace_file_size_bytes.sql
--
-- Safe to re-run. Does not touch Olist tables or data.

ALTER TABLE app_private.csv_datasets
    ADD COLUMN IF NOT EXISTS file_size_bytes BIGINT NOT NULL DEFAULT 0;

-- Backfill legacy rows whose earlier quota implementation duplicated
-- file_size_bytes inside every element of columns_metadata. MAX avoids
-- multiplying the file size by the number of columns.
UPDATE app_private.csv_datasets
SET file_size_bytes = COALESCE((
    SELECT MAX((elem->>'file_size_bytes')::BIGINT)
    FROM jsonb_array_elements(columns_metadata) AS elem
    WHERE elem ? 'file_size_bytes'
), 0)
WHERE file_size_bytes = 0;

-- Remove file-level metadata from column-level metadata entries.
UPDATE app_private.csv_datasets
SET columns_metadata = (
    SELECT COALESCE(jsonb_agg(elem - 'file_size_bytes'), '[]'::jsonb)
    FROM jsonb_array_elements(columns_metadata) AS elem
)
WHERE EXISTS (
    SELECT 1
    FROM jsonb_array_elements(columns_metadata) AS elem
    WHERE elem ? 'file_size_bytes'
);

-- Verify backfill (optional):
--   SELECT COUNT(*) FILTER (WHERE file_size_bytes > 0) AS with_size,
--          SUM(file_size_bytes) AS total_bytes
--   FROM app_private.csv_datasets;
