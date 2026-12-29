-- Least-privilege application owner / runtime roles for Supabase PostgreSQL.
--
-- IMPORTANT: This script is a migration template, NOT an automatic startup
-- migration. Review with your database administrator before executing, and
-- use placeholders only (never commit real passwords).
--
-- Current runtime model:
--   * DATABASE_URL uses a Supabase connection role with CREATEROLE/CREATEDB/
--     BYPASSRLS so it can create workspace schemas and NOLOGIN roles.
--   * Generated user SQL is NEVER run with DATABASE_URL. Olist queries use
--     analyst_reader; workspace queries use ws_query_runner + per-workspace
--     NOLOGIN ws_ro_<hex> roles inside read-only transactions.
--
-- Recommended target model:
--   * app_workspace_owner: owns only app_private.csv_workspaces,
--     app_private.csv_datasets and dynamic ws_* schemas; has CREATEROLE
--     (needed to CREATE ROLE ws_ro_<hex>), but NOT SUPERUSER, CREATEDB,
--     BYPASSRLS, and is NOT a member of postgres/service_role/
--     pg_read_all_data/pg_write_all_data.
--   * ws_query_runner and analyst_reader remain separate LOGIN roles with
--     no metadata access.
--
-- Run as Supabase `postgres` AFTER backing up the database:

-- 1. Create the least-privileged application owner.
CREATE ROLE app_workspace_owner NOLOGIN;
ALTER ROLE app_workspace_owner LOGIN PASSWORD '<generated_strong_password>';
ALTER ROLE app_workspace_owner NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION;
-- CREATEROLE is required only for dynamic per-workspace NOLOGIN role creation.
-- If you pre-provision ws_ro_* roles externally, leave CREATEROLE disabled.
ALTER ROLE app_workspace_owner CREATEROLE;

-- 2. Move ownership of the workspace metadata tables to the owner role.
--    Inspect current ownership first:
--      SELECT schemaname, tablename, tableowner
--      FROM pg_tables WHERE schemaname = 'app_private';
ALTER TABLE app_private.csv_workspaces OWNER TO app_workspace_owner;
ALTER TABLE app_private.csv_datasets OWNER TO app_workspace_owner;

-- 3. Ensure the Olist read-only role has no workspace metadata access.
REVOKE ALL ON SCHEMA app_private FROM analyst_reader, ws_query_runner, PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA app_private FROM analyst_reader, ws_query_runner, PUBLIC;

-- 4. Grant app_workspace_owner only what it needs on Olist (if the owner
--    must read schema metadata for Olist SQL generation):
GRANT USAGE ON SCHEMA public TO app_workspace_owner;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO app_workspace_owner;

-- 5. Verification queries (run as postgres):
--    SELECT rolname, rolsuper, rolcreaterole, rolcreatedb, rolbypassrls
--    FROM pg_roles
--    WHERE rolname IN ('app_workspace_owner', 'analyst_reader', 'ws_query_runner');
--
--    SELECT has_table_privilege('analyst_reader', 'app_private.csv_datasets', 'SELECT')
--         , has_table_privilege('ws_query_runner', 'app_private.csv_datasets', 'SELECT');
--    -- Both must be false.
--
-- 6. After verifying, set DATABASE_URL in Render to use app_workspace_owner
--    and restart the web service and cleanup cron job.
