-- Phase 1 security foundation: dedicated backend role for workspace queries.
-- Run as a role with CREATEROLE (Supabase `postgres` role).
-- Replace <generated_strong_password> with a newly generated secret and store
-- the resulting connection string only in backend/.env (never in git).
--
-- Supabase Session Pooler username format: <role_name>.<project_ref>

CREATE ROLE ws_query_runner NOLOGIN;

ALTER ROLE ws_query_runner LOGIN PASSWORD '<generated_strong_password>';

-- Restrict the login role itself; per-workspace NOLOGIN roles are created
-- dynamically by app/workspace/roles.py and granted to ws_query_runner.
ALTER ROLE ws_query_runner SET default_transaction_read_only = on;
ALTER ROLE ws_query_runner SET statement_timeout = 10000;

-- The login role must never be a member of broad-read/privileged roles:
--   pg_read_all_data, pg_write_all_data, supabase_admin, postgres,
--   service_role, etc.
-- The shared analyst_reader role must NOT receive grants on ws_* schemas.

-- Example verification (replace <workspace_uuid_hex>):
--   CREATE ROLE ws_ro_<workspace_uuid_hex> NOLOGIN;
--   GRANT ws_ro_<workspace_uuid_hex> TO ws_query_runner;
--   GRANT USAGE ON SCHEMA ws_<workspace_uuid_hex>
--       TO ws_ro_<workspace_uuid_hex>;
--   GRANT SELECT ON TABLE ws_<workspace_uuid_hex>.<registered_table>
--       TO ws_ro_<workspace_uuid_hex>;
