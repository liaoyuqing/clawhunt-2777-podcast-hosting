"""Resolved-mode cache.

The site level hosting mode is read on every public playback request. When
REDIS_URL is configured the value is cached in Redis for a short TTL;
otherwise an in-process TTL map is used so the service runs without Redis.
Both backends implement the same interface and are cleared on every switch.
"""
from __future__ import annotations

import time
from functools import lru_cache
from typing import Protocol

from app.config import get_settings

CACHE_PREFIX = "podcast:hosting:mode"


class ModeCache(Protocol):
    def get(self, site_id: str) -> str | None: ...

    def set(self, site_id: str, mode: str, ttl_seconds: int) -> None: ...

    def invalidate(self, site_id: str) -> None: ...

    def reset(self) -> None: ...


class MemoryModeCache:
    """Process local TTL cache used when Redis is not configured."""

    def __init__(self) -> None:
        self._data: dict[str, tuple[str, float]] = {}

    def get(self, site_id: str) -> str | None:
        item = self._data.get(site_id)
        if item is None:
            return None
        mode, expires_at = item
        if expires_at <= time.monotonic():
            self._data.pop(site_id, None)
            return None
        return mode

    def set(self, site_id: str, mode: str, ttl_seconds: int) -> None:
        self._data[site_id] = (mode, time.monotonic() + ttl_seconds)

    def invalidate(self, site_id: str) -> None:
        self._data.pop(site_id, None)

    def reset(self) -> None:
        self._data.clear()


class RedisModeCache:
    """Redis backed cache, enabled only when REDIS_URL is set."""

    def __init__(self, url: str) -> None:
        import redis

        self._client = redis.Redis.from_url(url, decode_responses=True)

    def _key(self, site_id: str) -> str:
        return f"{CACHE_PREFIX}:{site_id}"

    def get(self, site_id: str) -> str | None:
        return self._client.get(self._key(site_id)) or None

    def set(self, site_id: str, mode: str, ttl_seconds: int) -> None:
        self._client.set(self._key(site_id), mode, ex=ttl_seconds)

    def invalidate(self, site_id: str) -> None:
        self._client.delete(self._key(site_id))

    def reset(self) -> None:
        for key in self._client.scan_iter(match=f"{CACHE_PREFIX}:*"):
            self._client.delete(key)


@lru_cache(maxsize=1)
def get_mode_cache() -> ModeCache:
    settings = get_settings()
    if settings.redis_url:
        return RedisModeCache(settings.redis_url)
    return MemoryModeCache()

