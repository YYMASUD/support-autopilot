from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import constants as c
from app.api.deps import get_session, require_admin
from app.models import OutboundDelivery, utcnow
from app.schemas import DeliveryList, DeliveryOut
from app.services.serializers import delivery_to_dict

router = APIRouter(prefix="/deliveries", tags=["deliveries"], dependencies=[Depends(require_admin)])


@router.get("", response_model=DeliveryList)
def list_deliveries(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
) -> DeliveryList:
    if status_filter is not None and status_filter not in c.DELIVERY_STATUSES:
        raise HTTPException(status_code=422, detail=f"unknown delivery status: {status_filter}")

    filters = []
    if status_filter:
        filters.append(OutboundDelivery.status == status_filter)

    total = session.scalar(select(func.count()).select_from(OutboundDelivery).where(*filters)) or 0
    deliveries = session.scalars(
        select(OutboundDelivery)
        .where(*filters)
        .order_by(OutboundDelivery.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    return DeliveryList(
        items=[delivery_to_dict(delivery) for delivery in deliveries],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/{delivery_id}/retry", response_model=DeliveryOut)
async def retry_delivery(
    delivery_id: int,
    request: Request,
    session: Session = Depends(get_session),
) -> DeliveryOut:
    delivery = session.get(OutboundDelivery, delivery_id)
    if delivery is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="delivery not found")
    if delivery.status == c.DELIVERY_DELIVERED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="delivery already succeeded",
        )

    delivery.status = c.DELIVERY_PENDING
    delivery.attempts = 0
    delivery.last_error = None
    delivery.next_attempt_at = utcnow()
    session.commit()

    await request.app.state.delivery.dispatch_due(limit=10)
    session.refresh(delivery)
    return DeliveryOut(**delivery_to_dict(delivery))
