#!/usr/bin/env bash
# Runs once, when the platform-db volume is first created (postgres image
# convention: /docker-entrypoint-initdb.d). One database and one owner per
# platform service, so they never share tables or credentials.
#
# To add a service later (e.g. Airflow), either add it here and recreate the
# volume, or run the same three statements by hand with `make platform-psql`.
set -euo pipefail

create_db() {
    local db="$1" user="$2" password="$3"
    echo "platform-db: creating database $db owned by $user"
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
        -v db="$db" -v usr="$user" -v pwd="$password" <<'SQL'
CREATE USER :"usr" WITH PASSWORD :'pwd';
CREATE DATABASE :"db" OWNER :"usr";
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
SQL
}

create_db polaris      polaris      "${POLARIS_DB_PASSWORD:?}"
create_db marquez      marquez      "${MARQUEZ_DB_PASSWORD:?}"
create_db openmetadata openmetadata "${OPENMETADATA_DB_PASSWORD:?}"

# Polaris creates its tables but expects the schema to exist (set via currentSchema).
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname polaris     -c 'CREATE SCHEMA IF NOT EXISTS polaris AUTHORIZATION polaris;'
