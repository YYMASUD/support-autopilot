from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_session, require_admin
from app.services.reporting import build_stats

router = APIRouter(tags=["stats"], dependencies=[Depends(require_admin)])


@router.get("/stats")
def stats(session: Session = Depends(get_session)) -> dict:
    return build_stats(session)
