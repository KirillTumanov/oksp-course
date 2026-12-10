import json
import os

import redis

CACHE_ENABLED = os.getenv("CACHE_ENABLED", "1") == "1"
CACHE_TTL = 60

redis_client = redis.Redis(
    host="localhost",
    port=6379,
    db=0,
    decode_responses=True,
)


def slots_cache_key(
    service_id,
    specialist_id=None,
    date_from=None,
    date_to=None,
):
    return (
        f"slots:service:{service_id}:"
        f"specialist:{specialist_id if specialist_id is not None else 'all'}:"
        f"from:{date_from or 'all'}:"
        f"to:{date_to or 'all'}"
    )


def get_cached_slots(key):
    if not CACHE_ENABLED:
        return None

    try:
        cached = redis_client.get(key)
        return json.loads(cached) if cached is not None else None
    except (redis.RedisError, json.JSONDecodeError):
        return None


def set_cached_slots(key, slots):
    if not CACHE_ENABLED:
        return

    try:
        redis_client.set(key, json.dumps(slots), ex=CACHE_TTL)
    except redis.RedisError:
        return


def invalidate_slots_cache():
    if not CACHE_ENABLED:
        return

    try:
        for key in redis_client.scan_iter(match="slots:service:*"):
            redis_client.delete(key)
    except redis.RedisError:
        return
