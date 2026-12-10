from __future__ import annotations

import argparse
import asyncio

from app.config import get_settings
from app.db import make_engine, make_session_factory
from app.email.sender import EmailSender
from app.services.delivery import DeliveryService
from app.services.redis_lock import RedisLock


async def drain_once(delivery: DeliveryService, lock: RedisLock | None = None) -> int:
    if lock is not None and not await lock.acquire():
        return 0
    try:
        return await delivery.dispatch_due(limit=100)
    finally:
        if lock is not None:
            await lock.release()


async def run(once: bool) -> int:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    if settings.auto_create_schema:
        from app.models import Base

        Base.metadata.create_all(bind=engine)
    session_factory = make_session_factory(engine)
    sender = EmailSender(settings) if settings.email_enabled else None
    delivery = DeliveryService(settings, session_factory, email_sender=sender)

    lock = None
    if settings.redis_url:
        lock = RedisLock(
            settings.redis_url,
            settings.delivery_worker_lock_key,
            ttl_seconds=settings.delivery_worker_lock_seconds,
        )

    try:
        if once:
            processed = await drain_once(delivery, lock)
            print(f"attempted {processed} deliveries")
            return 0

        print(
            f"delivery worker polling every {settings.delivery_poll_seconds:.0f}s"
            + (f" with redis lock {settings.delivery_worker_lock_key}" if lock else ""),
            flush=True,
        )
        while True:
            try:
                await drain_once(delivery, lock)
            except asyncio.CancelledError:
                raise
            except Exception:
                import logging

                logging.getLogger(__name__).exception("Delivery worker iteration failed")
            await asyncio.sleep(settings.delivery_poll_seconds)
    finally:
        if lock is not None:
            await lock.aclose()
        await delivery.aclose()
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.workers.delivery",
        description="Drain the durable outbound delivery outbox.",
    )
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)
    try:
        return asyncio.run(run(args.once))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
