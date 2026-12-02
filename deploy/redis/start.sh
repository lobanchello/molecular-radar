#!/bin/sh
set -eu
umask 077
password="$(cat /run/secrets/redis_password)"
case "$password" in
  ''|*[!0-9a-f]*) echo "Invalid Redis credential format." >&2; exit 1 ;;
esac
[ "${#password}" -eq 64 ] || exit 1
config=/tmp/radar-redis.conf
{
  printf '%s\n' 'bind 0.0.0.0' 'protected-mode yes' 'port 6379' 'dir /data' 'appendonly yes' 'appendfsync everysec' 'maxmemory-policy noeviction'
  printf 'requirepass %s\n' "$password"
} > "$config"
chown redis:redis "$config"
unset password
exec /usr/local/bin/docker-entrypoint.sh redis-server "$config"
