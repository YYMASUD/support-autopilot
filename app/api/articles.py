from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_session, require_admin
from app.models import KnowledgeArticle
from app.schemas import ArticleOut, ArticleUpsert

router = APIRouter(prefix="/articles", tags=["articles"], dependencies=[Depends(require_admin)])

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")


@router.get("", response_model=list[ArticleOut])
def list_articles(session: Session = Depends(get_session)) -> list[KnowledgeArticle]:
    return list(session.scalars(select(KnowledgeArticle).order_by(KnowledgeArticle.slug)))


@router.put("/{slug}", response_model=ArticleOut)
def upsert_article(
    slug: str,
    payload: ArticleUpsert,
    session: Session = Depends(get_session),
) -> KnowledgeArticle:
    if not SLUG_RE.match(slug):
        raise HTTPException(status_code=422, detail="invalid slug")

    article = session.scalar(select(KnowledgeArticle).where(KnowledgeArticle.slug == slug))
    if article is None:
        article = KnowledgeArticle(slug=slug)
        session.add(article)

    article.title = payload.title
    article.body = payload.body
    article.tags = payload.tags
    article.active = payload.active
    session.commit()
    session.refresh(article)
    return article
