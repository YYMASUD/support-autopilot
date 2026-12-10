from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Response, status

from app.api.deps import get_pipeline, rate_limit_webhook, verify_webhook
from app.schemas import InboundMessage, InboundResponse
from app.services.pipeline import SupportPipeline
from app.services.serializers import ticket_to_detail

router = APIRouter(tags=["webhooks"])


@router.post(
    "/webhooks/inbound",
    response_model=InboundResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_webhook), Depends(rate_limit_webhook)],
)
async def inbound(
    payload: InboundMessage,
    response: Response,
    pipeline: SupportPipeline = Depends(get_pipeline),
    x_idempotency_key: str | None = Header(default=None),
) -> InboundResponse:
    result = await pipeline.handle_inbound(payload, idempotency_key=x_idempotency_key)
    if result.duplicate:
        response.status_code = status.HTTP_200_OK
    return InboundResponse(
        ticket=ticket_to_detail(pipeline.session, result.ticket),
        duplicate=result.duplicate,
    )
