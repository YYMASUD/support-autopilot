from __future__ import annotations

import secrets

from redis import asyncio as aioredis


class RedisLock:
    """Tiny distributed lock so multiple delivery workers do not double-send."""

    def __init__(
        self,
        url: str,
        key: str,
        ttl_seconds: int = 30,
        client=None,
    ):
        self.key = key
        self.ttl_seconds = ttl_seconds
        self.token = secrets.token_urlsafe(24)
        self._client = client or aioredis.from_url(url, decode_responses=True)

    async def acquire(self) -> bool:
        return bool(await self._client.set(self.key, self.token, nx=True, ex=self.ttl_seconds))

    async def release(self) -> None:
        await self._client.eval(
            "if redis.call('get', KEYS[1]) == ARGV[1] "
            "then return redis.call('del', KEYS[1]) else return 0 end",
            1,
            self.key,
            self.token,
        )

    async def aclose(self) -> None:
        closer = getattr(self._client, "aclose", None) or getattr(self._client, "close", None)
        if closer is not None:
            await closer()
