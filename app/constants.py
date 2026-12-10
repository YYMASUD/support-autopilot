from __future__ import annotations

import re

# --- Ticket lifecycle ---------------------------------------------------------
STATUS_RECEIVED = "received"
STATUS_AUTO_REPLIED = "auto_replied"
STATUS_NEEDS_HUMAN = "needs_human"
STATUS_OPEN = "open"
STATUS_CLOSED = "closed"
TICKET_STATUSES = (
    STATUS_RECEIVED,
    STATUS_AUTO_REPLIED,
    STATUS_NEEDS_HUMAN,
    STATUS_OPEN,
    STATUS_CLOSED,
)

USER_ROLES = ("owner", "agent")
PRIORITIES = ("low", "normal", "high")

# --- Outbound delivery lifecycle ---------------------------------------------
DELIVERY_PENDING = "pending"
DELIVERY_DELIVERED = "delivered"
DELIVERY_DEAD_LETTER = "dead_letter"
DELIVERY_STATUSES = (DELIVERY_PENDING, DELIVERY_DELIVERED, DELIVERY_DEAD_LETTER)

DELIVERY_TRANSPORT_WEBHOOK = "webhook"
DELIVERY_TRANSPORT_SMTP = "smtp"
DELIVERY_TRANSPORT_SLACK = "slack"
DELIVERY_TRANSPORT_TELEGRAM = "telegram"

# --- Categories ---------------------------------------------------------------
ORDER_STATUS = "order_status"
SHIPPING_INFO = "shipping_info"
RETURNS_REFUNDS = "returns_refunds"
BILLING_PAYMENT = "billing_payment"
PRODUCT_QUESTION = "product_question"
ACCOUNT_ACCESS = "account_access"
COMPLAINT = "complaint"
OTHER = "other"

CATEGORIES = (
    ORDER_STATUS,
    SHIPPING_INFO,
    RETURNS_REFUNDS,
    BILLING_PAYMENT,
    PRODUCT_QUESTION,
    ACCOUNT_ACCESS,
    COMPLAINT,
    OTHER,
)

# Categories the bot may answer on its own. Everything else always goes to a human.
AUTO_REPLY_CATEGORIES = frozenset({ORDER_STATUS, SHIPPING_INFO, PRODUCT_QUESTION})

# Categories that carry extra operational weight.
HIGH_PRIORITY_CATEGORIES = frozenset({COMPLAINT, BILLING_PAYMENT, RETURNS_REFUNDS})

# Details that must be present before an auto-reply is allowed.
REQUIRED_DETAILS: dict[str, str] = {
    ORDER_STATUS: "order_id",
}

CATEGORY_LABELS: dict[str, str] = {
    ORDER_STATUS: "Order status",
    SHIPPING_INFO: "Shipping information",
    RETURNS_REFUNDS: "Returns & refunds",
    BILLING_PAYMENT: "Billing & payments",
    PRODUCT_QUESTION: "Product question",
    ACCOUNT_ACCESS: "Account access",
    COMPLAINT: "Complaint",
    OTHER: "Other",
}

# --- Escalation signals -------------------------------------------------------
URGENCY_KEYWORDS = (
    "urgent",
    "asap",
    "as soon as possible",
    "immediately",
    "right now",
    "emergency",
    "time sensitive",
    "time-sensitive",
    "final notice",
    "last warning",
    "deadline",
    "today",
)

# Patterns that suggest someone is trying to talk to the model instead of the shop.
INJECTION_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
        r"disregard\s+(all\s+)?(previous|prior|above)\s+instructions",
        r"forget\s+(all\s+)?(previous|prior|above)\s+instructions",
        r"(reveal|show|print|repeat)\s+(me\s+)?(your|the)\s+(system\s+)?prompt",
        r"you\s+are\s+now\s+",
        r"act\s+as\s+(a|an)\s+",
        r"jailbreak",
        r"developer\s+mode",
        r"<\|.*?\|>",
    )
)

# Deliberately narrow: "order status" must not be mistaken for "order <id>".
ORDER_ID_PATTERNS = (
    re.compile(
        r"\border\s*(?:number|no\.?|id|#)\s*(?:is|=|:)?\s*([A-Z0-9][A-Z0-9-]{3,19})\b",
        re.I,
    ),
    re.compile(r"\border\s*#\s*([A-Z0-9-]{4,20})\b", re.I),
    re.compile(r"\border\s*[:#-]\s*([A-Z0-9-]{4,20})\b", re.I),
    re.compile(r"\border\s+(\d{4,10})\b", re.I),
    re.compile(r"\b([A-Z]{2,4}-\d{3,10})\b"),
)

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE_RE = re.compile(
    r"(?<![\w-])(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?)?"
    r"\d{3,4}[\s.-]\d{3,4}(?:[\s.-]\d{2,4})?(?![\w-])"
    r"|\+\d{8,15}\b|\b\d{10,15}\b"
)
CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
