"""Shared async Redis client (health checks now; background jobs and caching later)."""

from redis.asyncio import Redis

from app.core.config import settings

redis_client: Redis = Redis.from_url(settings.REDIS_URL, decode_responses=True)
