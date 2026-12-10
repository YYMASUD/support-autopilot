from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import constants as c
from app.models import KnowledgeArticle

_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS = {
    "the",
    "and",
    "for",
    "are",
    "you",
    "your",
    "what",
    "when",
    "where",
    "how",
    "does",
    "did",
    "can",
    "could",
    "would",
    "with",
    "have",
    "has",
    "had",
    "this",
    "that",
    "from",
    "about",
    "please",
    "hello",
    "thanks",
    "thank",
    "there",
    "they",
    "them",
    "will",
    "just",
    "get",
    "got",
    "any",
    "our",
}

KNOWLEDGE_AUTO_CATEGORIES = frozenset({c.SHIPPING_INFO, c.PRODUCT_QUESTION})


@dataclass(frozen=True)
class KnowledgeMatch:
    article: KnowledgeArticle
    score: float


def _tokens(text: str) -> set[str]:
    return {token for token in _TOKEN_RE.findall((text or "").lower()) if token not in _STOPWORDS}


def _hits(query: set[str], vocabulary: set[str]) -> int:
    count = 0
    for token in query:
        if token in vocabulary:
            count += 1
            continue
        if len(token) > 3 and any(
            candidate.startswith(token) or token.startswith(candidate) for candidate in vocabulary
        ):
            count += 1
    return count


def score_article(article: KnowledgeArticle, query_tokens: set[str]) -> float:
    if not query_tokens:
        return 0.0
    title_hits = _hits(query_tokens, _tokens(article.title))
    tag_hits = _hits(query_tokens, _tokens(article.tags))
    body_hits = _hits(query_tokens, _tokens(article.body))
    weighted = title_hits + 0.6 * tag_hits + 0.3 * body_hits
    return min(1.0, round(weighted / len(query_tokens), 3))


def find_knowledge_match(session: Session, text: str, min_score: float) -> KnowledgeMatch | None:
    query_tokens = _tokens(text)
    if not query_tokens:
        return None

    articles = list(
        session.scalars(select(KnowledgeArticle).where(KnowledgeArticle.active.is_(True))).all()
    )
    best: KnowledgeMatch | None = None
    for article in articles:
        score = score_article(article, query_tokens)
        if best is None or score > best.score:
            best = KnowledgeMatch(article=article, score=score)

    if best is None or best.score < min_score:
        return None
    return best


def build_knowledge_reply(article: KnowledgeArticle, customer_name: str, business_name: str) -> str:
    name = (customer_name or "").strip() or "there"
    return f"Hi {name},\n\n{article.body.strip()}\n\nBest,\n{business_name} Support"
