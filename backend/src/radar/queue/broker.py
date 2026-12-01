from taskiq_redis import RedisStreamBroker

from radar.core.config import settings
from radar.core.redis import redis_url

# Start at 0, not '$': jobs submitted before the first worker are not skipped.
# Retention is intentionally not MAXLEN: that could trim unprocessed entries.
broker = RedisStreamBroker(
    redis_url(),
    queue_name=settings.queue_name,
    consumer_group_name=settings.queue_group,
    consumer_id="0",
    xread_block=1000,
    xread_count=1,
    unacknowledged_batch_size=1,
    idle_timeout=max(1200000, (settings.job_timeout + 120) * 1000),
    unacknowledged_lock_timeout=30,
    socket_connect_timeout=settings.redis_connect_timeout,
    socket_timeout=settings.redis_command_timeout,
)
