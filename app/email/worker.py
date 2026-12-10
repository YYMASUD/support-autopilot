from __future__ import annotations

import asyncio
import logging

from app.config import Settings
from app.core.classification import Classifier
from app.email.imap import ImapPoller
from app.email.ingest import EmailIngestor
from app.email.parser import parse_email
from app.services.delivery import DeliveryService

logger = logging.getLogger(__name__)


async def poll_once(
    settings: Settings,
    session_factory,
    classifier: Classifier,
    delivery: DeliveryService,
    poller: ImapPoller | None = None,
    order_lookup=None,
) -> dict[str, int]:
    poller = poller or ImapPoller(settings)
    batch = await asyncio.to_thread(poller.fetch, settings.email_batch_size)

    stats = {
        "fetched": len(batch),
        "processed": 0,
        "ignored": 0,
        "duplicates": 0,
        "threaded": 0,
        "errors": 0,
    }
    seen: list[str] = []

    for uid, raw in batch:
        try:
            email = parse_email(raw, settings)
            if email is None:
                stats["ignored"] += 1
                seen.append(uid)
                continue

            with session_factory() as session:
                result = await EmailIngestor(
                    session=session,
                    classifier=classifier,
                    settings=settings,
                    delivery=delivery,
                    order_lookup=order_lookup,
                ).ingest(email)

            if result.duplicate:
                stats["duplicates"] += 1
            elif result.threaded:
                stats["threaded"] += 1
            else:
                stats["processed"] += 1

            seen.append(uid)
            await delivery.dispatch_due(limit=10)
        except Exception:
            stats["errors"] += 1
            logger.exception("Failed to process IMAP message uid=%s", uid)

    if settings.email_mark_seen and seen:
        try:
            await asyncio.to_thread(poller.mark_seen, seen)
        except Exception:
            logger.exception("Could not mark %s messages as seen", len(seen))

    return stats


async def poll_forever(
    settings: Settings,
    session_factory,
    classifier: Classifier,
    delivery: DeliveryService,
    order_lookup=None,
) -> None:
    poller = ImapPoller(settings)
    while True:
        try:
            stats = await poll_once(
                settings,
                session_factory,
                classifier,
                delivery,
                poller,
                order_lookup=order_lookup,
            )
            if stats["fetched"]:
                logger.info("Email poll: %s", stats)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Email poll iteration failed")
        await asyncio.sleep(settings.email_poll_seconds)
