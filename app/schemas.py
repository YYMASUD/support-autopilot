from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app import constants as c


def _check_category(value: str | None) -> str | None:
    if value is not None and value not in c.CATEGORIES:
        raise ValueError(f"unknown category: {value}")
    return value


def _check_status(value: str | None) -> str | None:
    if value is not None and value not in c.TICKET_STATUSES:
        raise ValueError(f"unknown status: {value}")
    return value


class InboundMessage(BaseModel):
    channel: str = Field(default="webhook", max_length=32)
    external_id: str | None = Field(default=None, max_length=200)
    customer_email: str | None = Field(default=None, max_length=320)
    customer_name: str | None = Field(default=None, max_length=200)
    subject: str | None = Field(default=None, max_length=300)
    body: str = Field(min_length=1, max_length=20000)
    in_reply_to: str | None = Field(default=None, max_length=512)
    references: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    direction: str
    author: str
    body: str
    created_at: datetime


class ClassificationOut(BaseModel):
    category: str
    intent: str
    confidence: float
    urgency: str
    sentiment: float
    needs_human: bool
    reasons: list[str]
    order_id: str | None
    language: str
    model: str
    latency_ms: float
    created_at: datetime


class TicketSummary(BaseModel):
    public_id: str
    channel: str
    status: str
    category: str
    priority: str
    subject: str | None
    customer_email: str | None
    created_at: datetime
    escalation_reasons: list[str]
    reply_preview: str | None = None


class TicketDetail(TicketSummary):
    customer_name: str | None
    messages: list[MessageOut]
    classification: ClassificationOut | None = None


class InboundResponse(BaseModel):
    ticket: TicketDetail
    duplicate: bool = False


class TicketList(BaseModel):
    items: list[TicketSummary]
    total: int
    limit: int
    offset: int


class TicketPatch(BaseModel):
    status: str | None = None
    category: str | None = None
    priority: Literal["low", "normal", "high"] | None = None

    _category = field_validator("category")(_check_category)
    _status = field_validator("status")(_check_status)


class AgentReply(BaseModel):
    body: str = Field(min_length=1, max_length=20000)


class ReplyTemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    category: str
    body_template: str
    translations: dict[str, str] = Field(default_factory=dict)
    auto_send: bool
    active: bool
    updated_at: datetime


class ReplyTemplateUpdate(BaseModel):
    body_template: str = Field(min_length=1, max_length=10000)
    translations: dict[str, str] | None = None
    auto_send: bool | None = None
    active: bool | None = None


class DeliveryOut(BaseModel):
    id: int
    ticket_public_id: str
    kind: str
    transport: str
    status: str
    attempts: int
    max_attempts: int
    next_attempt_at: datetime
    last_error: str | None
    response_status: int | None
    created_at: datetime
    delivered_at: datetime | None


class DeliveryList(BaseModel):
    items: list[DeliveryOut]
    total: int
    limit: int
    offset: int


class ArticleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    slug: str
    title: str
    body: str
    tags: str
    active: bool
    updated_at: datetime


class ArticleUpsert(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)
    tags: str = Field(default="", max_length=255)
    active: bool = True


class CorrectionOut(BaseModel):
    id: int
    ticket_public_id: str
    original_category: str
    corrected_category: str
    corrected_auto_reply: bool | None
    note: str | None
    corrected_by: str
    created_at: datetime
