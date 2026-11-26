#!/bin/sh
set -eu
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set=ON_ERROR_STOP=1 \
  --set=app_pw="$APP_DB_PASSWORD" --set=ro_pw="$RO_DB_PASSWORD" --set=etl_pw="$ETL_DB_PASSWORD" <<'SQL'
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE ROLE screener_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_pw';
CREATE ROLE screener_ro LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'ro_pw';
CREATE ROLE screener_etl LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'etl_pw';
ALTER ROLE screener_ro SET default_transaction_read_only = on;
ALTER ROLE screener_ro SET statement_timeout = '2s';
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SQL
