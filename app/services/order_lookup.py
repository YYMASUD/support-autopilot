from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Protocol

import httpx

from app.config import Settings


class OrderLookupError(RuntimeError):
    """The upstream order system could not be reached or returned bad data."""


@dataclass(frozen=True)
class OrderInfo:
    order_id: str
    status: str
    carrier: str | None = None
    tracking_number: str | None = None
    tracking_url: str | None = None
    estimated_delivery: str | None = None

    def summary(self) -> str:
        lines = [f"Order {self.order_id} status: {self.status}."]
        if self.carrier:
            lines.append(f"Carrier: {self.carrier}.")
        if self.tracking_number:
            lines.append(f"Tracking: {self.tracking_number}.")
        if self.tracking_url:
            lines.append(f"Track here: {self.tracking_url}")
        if self.estimated_delivery:
            lines.append(f"Estimated delivery: {self.estimated_delivery}.")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return asdict(self)


class OrderLookup(Protocol):
    async def lookup(self, order_id: str, email: str | None = None) -> OrderInfo | None: ...


class HttpOrderLookup:
    """Calls a small JSON endpoint that fronts Shopify/WooCommerce/ERP data.

    Request:  POST ORDER_LOOKUP_URL {"order_id": "...", "email": "..."}
    Response: {"found": true, "order": {...}} or a bare order object.
    A 404, {"found": false}, or an object without a status means "not found".
    """

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=settings.order_lookup_timeout_seconds)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def lookup(self, order_id: str, email: str | None = None) -> OrderInfo | None:
        url = self.settings.order_lookup_url
        if not url:
            return None

        headers = {"Content-Type": "application/json"}
        if self.settings.order_lookup_token:
            headers["Authorization"] = f"Bearer {self.settings.order_lookup_token}"

        try:
            response = await self._client.post(
                url,
                json={"order_id": order_id, "email": email},
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise OrderLookupError("order lookup request failed") from exc

        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            raise OrderLookupError(f"order lookup returned HTTP {response.status_code}")

        try:
            payload = response.json()
        except ValueError as exc:
            raise OrderLookupError("order lookup returned invalid JSON") from exc

        if not isinstance(payload, dict):
            raise OrderLookupError("order lookup returned an unexpected payload")
        if payload.get("found") is False:
            return None

        order = payload.get("order", payload)
        if not isinstance(order, dict):
            raise OrderLookupError("order lookup returned an unexpected order")

        status = str(order.get("status") or "").strip()
        if not status:
            return None

        return OrderInfo(
            order_id=str(order.get("order_id") or order_id),
            status=status,
            carrier=_optional(order.get("carrier")),
            tracking_number=_optional(order.get("tracking_number") or order.get("tracking")),
            tracking_url=_optional(order.get("tracking_url")),
            estimated_delivery=_optional(order.get("estimated_delivery") or order.get("eta")),
        )


def _optional(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def build_order_lookup(settings: Settings) -> OrderLookup | None:
    if not settings.order_lookup_url:
        return None
    return HttpOrderLookup(settings)
