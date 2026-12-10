from __future__ import annotations

import argparse
import asyncio
import sys

from app.config import get_settings
from app.core.classification import Classifier
from app.db import make_engine, make_session_factory
from app.email.sender import EmailSender
from app.email.worker import poll_forever, poll_once
from app.providers import build_classifier
from app.services.delivery import DeliveryService
from app.services.order_lookup import build_order_lookup
from app.services.seed import seed_knowledge_articles, seed_reply_templates


async def run(once: bool) -> int:
    settings = get_settings()
    if not settings.email_enabled or not settings.imap_host:
        print(
            "email channel is disabled; set EMAIL_ENABLED=true and IMAP_HOST",
            file=sys.stderr,
        )
        return 1

    engine = make_engine(settings.database_url)
    if settings.auto_create_schema:
        from app.models import Base

        Base.metadata.create_all(bind=engine)

    session_factory = make_session_factory(engine)
    with session_factory() as session:
        seed_reply_templates(session)
        seed_knowledge_articles(session)

    classifier: Classifier = build_classifier(settings)
    sender = EmailSender(settings)
    delivery = DeliveryService(settings, session_factory, email_sender=sender)
    order_lookup = build_order_lookup(settings)

    try:
        if once:
            stats = await poll_once(
                settings, session_factory, classifier, delivery, order_lookup=order_lookup
            )
            print(stats)
        else:
            print(
                f"polling {settings.imap_username}@{settings.imap_host} "
                f"every {settings.email_poll_seconds:.0f}s",
                flush=True,
            )
            await poll_forever(
                settings,
                session_factory,
                classifier,
                delivery,
                order_lookup=order_lookup,
            )
    finally:
        closer = getattr(classifier, "aclose", None)
        if closer is not None:
            await closer()
        lookup_closer = getattr(order_lookup, "aclose", None)
        if lookup_closer is not None:
            await lookup_closer()
        await delivery.aclose()
        engine.dispose()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.workers.email_poll",
        description="Poll an IMAP mailbox and feed messages through Support Autopilot.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Fetch one batch and exit (useful for cron)",
    )
    args = parser.parse_args(argv)

    try:
        return asyncio.run(run(args.once))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
