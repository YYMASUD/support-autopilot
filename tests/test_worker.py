from __future__ import annotations

import asyncio

from app.services.redis_lock import RedisLock
from app.workers.delivery import drain_once


class FakeDelivery:
    def __init__(self):
        self.calls = 0

    async def dispatch_due(self, limit: int = 20) -> int:
        self.calls += 1
        return 3


class FakeLock:
    def __init__(self, acquired: bool):
        self.acquired = acquired
        self.released = False
        self.acquire_calls = 0

    async def acquire(self) -> bool:
        self.acquire_calls += 1
        return self.acquired

    async def release(self) -> None:
        self.released = True


def test_drain_once_runs_and_releases_lock():
    delivery = FakeDelivery()
    lock = FakeLock(True)
    count = asyncio.run(drain_once(delivery, lock))

    assert count == 3
    assert delivery.calls == 1
    assert lock.released is True


def test_drain_once_skips_when_lock_held():
    delivery = FakeDelivery()
    lock = FakeLock(False)
    count = asyncio.run(drain_once(delivery, lock))

    assert count == 0
    assert delivery.calls == 0
    assert lock.released is False


class FakeRedis:
    def __init__(self):
        self.values: dict[str, str] = {}

    async def set(self, key, value, nx=False, ex=None):
        if nx and key in self.values:
            return None
        self.values[key] = value
        return True

    async def eval(self, script, count, key, token):
        if self.values.get(key) == token:
            del self.values[key]
            return 1
        return 0


def test_redis_lock_is_exclusive_and_releasable():
    client = FakeRedis()
    first = RedisLock("redis://unused", "delivery", client=client)
    second = RedisLock("redis://unused", "delivery", client=client)

    assert asyncio.run(first.acquire()) is True
    assert asyncio.run(second.acquire()) is False

    asyncio.run(first.release())
    assert asyncio.run(second.acquire()) is True
