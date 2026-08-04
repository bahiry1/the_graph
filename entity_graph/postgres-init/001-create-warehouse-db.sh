#!/bin/bash
# Runs once, on first init of the postgres_data volume (the official postgres
# image sources every *.sh file in /docker-entrypoint-initdb.d with the
# container's env vars already in scope). Creates a second database + role
# for the resolved graph, kept separate from Airflow's own metadata database
# so application data never mixes with Airflow internals.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    DO \$\$
    BEGIN
       IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = '${WAREHOUSE_USER}') THEN
          CREATE ROLE "${WAREHOUSE_USER}" LOGIN PASSWORD '${WAREHOUSE_PASSWORD}';
       END IF;
    END
    \$\$;
EOSQL

# CREATE DATABASE can't run inside a transaction/DO block, so check-then-create separately.
exists=$(psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -tAc \
    "SELECT 1 FROM pg_database WHERE datname = '${WAREHOUSE_DB}'")
if [ "$exists" != "1" ]; then
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
    -c "CREATE DATABASE \"${WAREHOUSE_DB}\" OWNER \"${WAREHOUSE_USER}\";"
fi
