from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.api.deps import get_session, require_admin
from app.schemas import CorrectionOut
from app.services.corrections import (
    correction_stats,
    export_correction_cases,
    list_corrections,
)

router = APIRouter(
    prefix="/corrections", tags=["corrections"], dependencies=[Depends(require_admin)]
)


@router.get("", response_model=list[CorrectionOut])
def corrections(
    limit: int = Query(default=200, ge=1, le=1000),
    session: Session = Depends(get_session),
) -> list[dict]:
    return [
        {
            "id": correction.id,
            "ticket_public_id": correction.ticket.public_id,
            "original_category": correction.original_category,
            "corrected_category": correction.corrected_category,
            "corrected_auto_reply": correction.corrected_auto_reply,
            "note": correction.note,
            "corrected_by": correction.corrected_by,
            "created_at": correction.created_at,
        }
        for correction in list_corrections(session, limit)
    ]


@router.get("/export")
def export_corrections(session: Session = Depends(get_session)) -> PlainTextResponse:
    cases = export_correction_cases(session)
    body = "\n".join(json.dumps(case, ensure_ascii=False) for case in cases)
    if body:
        body += "\n"
    return PlainTextResponse(
        body,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": 'attachment; filename="corrections.jsonl"'},
    )


@router.get("/stats")
def stats(session: Session = Depends(get_session)) -> dict:
    return correction_stats(session)
