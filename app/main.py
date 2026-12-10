from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import __version__
from app.api import replies, stats, tickets, webhooks
from app.config import Settings, get_settings
from app.db import make_engine, make_session_factory
from app.logging import configure_logging
from app.models import Base
from app.providers import build_classifier
from app.services.notifier import Notifier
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
    notifier = Notifier(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        Base.metadata.create_all(bind=engine)
        with session_factory() as session:
            seed_reply_templates(session)
        logger.info(
            "Support Autopilot started provider=%s database=%s",
            classifier.name,
            settings.database_url.split("?")[0],
        )
        try:
            yield
        finally:
            closer = getattr(classifier, "aclose", None)
            if closer is not None:
                await closer()
            await notifier.aclose()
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
    app.state.notifier = notifier

    app.include_router(webhooks.router)
    app.include_router(tickets.router)
    app.include_router(replies.router)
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

    return app


app = create_app()


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
