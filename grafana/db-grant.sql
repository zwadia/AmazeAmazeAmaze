-- Logins for the dashboards, on the telemetry server. Run as the server admin with
--   psql -v ro_pw=... -v market_pw=...
-- Idempotent. grafana_ro reads; market_rw owns schema `market`, where the public market feeds are recorded.
\set ON_ERROR_STOP on
SELECT tableowner AS owner FROM pg_tables
 WHERE schemaname = 'public' AND tablename = 'ground_stream_packets' \gset
SELECT format('CREATE ROLE %I LOGIN', r) FROM unnest(ARRAY['grafana_ro', 'market_rw']) r
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = r) \gexec
ALTER ROLE grafana_ro WITH LOGIN PASSWORD :'ro_pw';
ALTER ROLE grafana_ro SET default_transaction_read_only = on;
ALTER ROLE market_rw WITH LOGIN PASSWORD :'market_pw';
-- The server allows 25 connections and keeps 15 in reserve, which other workloads on it already fill.
-- Both logins hold very few connections, so let them use the reserved slots.
GRANT pg_use_reserved_connections TO grafana_ro, market_rw;
GRANT CONNECT ON DATABASE spacerace TO grafana_ro, market_rw;

GRANT :"owner", market_rw TO CURRENT_USER;
CREATE SCHEMA IF NOT EXISTS market AUTHORIZATION market_rw;
GRANT USAGE ON SCHEMA market TO grafana_ro;
SET ROLE market_rw;
GRANT SELECT ON ALL TABLES IN SCHEMA market TO grafana_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA market GRANT SELECT ON TABLES TO grafana_ro;
SET ROLE :"owner";
GRANT SELECT ON ALL TABLES IN SCHEMA public TO grafana_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO grafana_ro;
RESET ROLE;
SELECT grantee || ' can read ' || count(*) || ' tables' FROM information_schema.role_table_grants
 WHERE grantee = 'grafana_ro' AND privilege_type = 'SELECT' GROUP BY grantee;
