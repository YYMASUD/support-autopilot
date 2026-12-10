from __future__ import annotations

import secrets
from collections.abc import Iterator

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.services.pipeline import SupportPipeline


def get_session(request: Request) -> Iterator[Session]:
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def get_pipeline(request: Request, session: Session = Depends(get_session)) -> SupportPipeline:
    return SupportPipeline(
        session=session,
        classifier=request.app.state.classifier,
        settings=request.app.state.settings,
        notifier=request.app.state.notifier,
    )


def require_admin(request: Request, x_api_key: str | None = Header(default=None)) -> None:
    expected = request.app.state.settings.admin_api_key
    if not expected:
        return
    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or missing API key",
            headers={"WWW-Authenticate": "ApiKey"},
        )


def verify_webhook(request: Request, x_webhook_secret: str | None = Header(default=None)) -> None:
    expected = request.app.state.settings.webhook_secret
    if not expected:
        return
    if not x_webhook_secret or not secrets.compare_digest(x_webhook_secret, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or missing webhook secret",
        )
