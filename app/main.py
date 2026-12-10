from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import func, select, text

from app import __version__
from app.api import deliveries, replies, stats, tickets, webhooks
from app.config import Settings, get_settings
from app.core.rate_limit import SlidingWindowLimiter
from app.db import make_engine, make_session_factory
from app.logging import configure_logging
from app.metrics import metrics
from app.middleware import BodySizeLimitMiddleware, SecurityHeadersMiddleware
from app.models import Base, OutboundDelivery, Ticket
from app.providers import build_classifier
from app.services.delivery import DeliveryService, delivery_worker
from app.services.seed import seed_reply_templates

logger = logging.getLogger(__name__)

DESCRIPTION = """
A small, safety-first customer support auto-responder.

Incoming messages are normalized, classified, and passed through a
deterministic decision layer. Only simple, high-confidence questions in
allowlisted categories receive a canned reply. Everything else is stored and
escalated to a human with the reasons attached.
"""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    engine = make_engine(settings.database_url)
    session_factory = make_session_factory(engine)
    classifier = build_classifier(settings)
    delivery = DeliveryService(settings, session_factory)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if settings.auto_create_schema:
            Base.metadata.create_all(bind=engine)
        with session_factory() as session:
            seed_reply_templates(session)
        worker_task = None
        if settings.delivery_worker_enabled:
            worker_task = asyncio.create_task(
                delivery_worker(delivery, settings.delivery_poll_seconds)
            )
        logger.info(
            "Support Autopilot started provider=%s database=%s",
            classifier.name,
            settings.database_url.split("?")[0],
        )
        try:
            yield
        finally:
            if worker_task is not None:
                worker_task.cancel()
                with suppress(asyncio.CancelledError):
                    await worker_task
            closer = getattr(classifier, "aclose", None)
            if closer is not None:
                await closer()
            await delivery.aclose()
            engine.dispose()

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description=DESCRIPTION,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.classifier = classifier
    app.state.delivery = delivery
    app.state.rate_limiter = SlidingWindowLimiter(settings.rate_limit_per_minute)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(SecurityHeadersMiddleware)

    app.include_router(webhooks.router)
    app.include_router(tickets.router)
    app.include_router(replies.router)
    app.include_router(deliveries.router)
    app.include_router(stats.router)

    @app.get("/", tags=["meta"])
    def root() -> dict:
        return {
            "name": settings.app_name,
            "version": __version__,
            "provider": classifier.name,
            "docs": "/docs",
        }

    @app.get("/health", tags=["meta"])
    def health() -> JSONResponse:
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except Exception:
            logger.exception("Health check database failure")
            return JSONResponse(
                status_code=503,
                content={
                    "status": "degraded",
                    "database": "unavailable",
                    "provider": classifier.name,
                    "version": __version__,
                },
            )
        return JSONResponse(
            content={
                "status": "ok",
                "database": "ok",
                "provider": classifier.name,
                "version": __version__,
            }
        )

    @app.get("/metrics", include_in_schema=False)
    def prometheus_metrics() -> PlainTextResponse:
        lines: list[str] = []
        rendered = metrics.render()
        if rendered:
            lines.append(rendered)

        try:
            with session_factory() as session:
                ticket_rows = session.execute(
                    select(Ticket.status, func.count(Ticket.id)).group_by(Ticket.status)
                ).all()
                delivery_rows = session.execute(
                    select(OutboundDelivery.status, func.count(OutboundDelivery.id)).group_by(
                        OutboundDelivery.status
                    )
                ).all()

            lines.append("# TYPE support_tickets_total gauge")
            for ticket_status, count in ticket_rows:
                lines.append(f'support_tickets_total{{status="{ticket_status}"}} {count}')
            lines.append("# TYPE support_deliveries_total gauge")
            for delivery_status, count in delivery_rows:
                lines.append(f'support_deliveries_total{{status="{delivery_status}"}} {count}')
        except Exception:
            logger.exception("Metrics gauge query failed")

        return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")

    return app


app = create_app()


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
