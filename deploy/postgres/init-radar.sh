#!/bin/sh
set -eu
RADAR_DB_PASSWORD="$(cat /run/secrets/postgres_password)"
export RADAR_DB_PASSWORD
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv app_password RADAR_DB_PASSWORD
CREATE ROLE radar LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'app_password';
ALTER DATABASE molecule_radar OWNER TO radar;
SQL
unset RADAR_DB_PASSWORD
