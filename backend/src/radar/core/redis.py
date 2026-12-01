"""One independent Redis pool per process; no connections at import time."""

from urllib.parse import quote

from redis.asyncio import Redis

from radar.core.config import settings


def redis_url() -> str:
    if settings.redis_url is not None:
        return settings.redis_url.get_secret_value()
    password = settings.redis_password
    auth = f":{quote(password.get_secret_value(), safe='')}@" if password else ""
    host = settings.redis_host
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"redis://{auth}{host}:{settings.redis_port}/{settings.redis_db}"


def create_redis() -> Redis:
    return Redis.from_url(
        redis_url(),
        socket_connect_timeout=settings.redis_connect_timeout,
        socket_timeout=settings.redis_command_timeout,
        decode_responses=True,
        health_check_interval=30,
    )
