from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import constants as c
from app.api.deps import get_session, require_admin
from app.models import ReplyTemplate
from app.schemas import ReplyTemplateOut, ReplyTemplateUpdate

router = APIRouter(prefix="/replies", tags=["replies"], dependencies=[Depends(require_admin)])


@router.get("", response_model=list[ReplyTemplateOut])
def list_replies(session: Session = Depends(get_session)) -> list[ReplyTemplate]:
    return list(session.scalars(select(ReplyTemplate).order_by(ReplyTemplate.category)))


@router.put("/{category}", response_model=ReplyTemplateOut)
def upsert_reply(
    category: str,
    payload: ReplyTemplateUpdate,
    session: Session = Depends(get_session),
) -> ReplyTemplate:
    if category not in c.CATEGORIES:
        raise HTTPException(status_code=422, detail=f"unknown category: {category}")

    template = session.scalar(select(ReplyTemplate).where(ReplyTemplate.category == category))
    if template is None:
        template = ReplyTemplate(
            category=category,
            body_template=payload.body_template,
            translations=payload.translations or {},
            auto_send=bool(payload.auto_send),
            active=True if payload.active is None else payload.active,
        )
        session.add(template)
    else:
        template.body_template = payload.body_template
        if payload.translations is not None:
            template.translations = payload.translations
        if payload.auto_send is not None:
            template.auto_send = payload.auto_send
        if payload.active is not None:
            template.active = payload.active

    session.commit()
    session.refresh(template)
    return template
