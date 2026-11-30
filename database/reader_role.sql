-- Read-only role used to run generated SQL. Safe to run more than once.
-- Runs automatically on a new database volume; for an existing one use scripts/create_reader_role.sh.
-- The password is a local-development default: it must match POSTGRES_READER_PASSWORD in .env.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'text2sql_reader') THEN
        CREATE ROLE text2sql_reader LOGIN PASSWORD 'readerpassword';
    END IF;
END
$$;

ALTER ROLE text2sql_reader SET default_transaction_read_only = on;

GRANT USAGE ON SCHEMA public TO text2sql_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO text2sql_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO text2sql_reader;

-- Other users' past questions are not part of the queryable data
REVOKE SELECT ON query_history FROM text2sql_reader;
-- Older databases may not have query_feedback yet; the backend creates it and revokes access itself
DO $$
BEGIN
    IF to_regclass('public.query_feedback') IS NOT NULL THEN
        REVOKE SELECT ON query_feedback FROM text2sql_reader;
    END IF;
END
$$;
