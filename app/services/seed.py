from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import constants as c
from app.models import ReplyTemplate

# category -> (auto_send, body). Auto-send is a second switch on top of the
# category allowlist; both must agree before anything is sent automatically.
TEMPLATES: dict[str, tuple[bool, str]] = {
    c.ORDER_STATUS: (
        True,
        """Hi {{customer_name}},

Thanks for reaching out about order {{order_id}}. Orders normally arrive within the delivery window shown in your shipping confirmation, and the tracking link in that email shows the latest status.

If the expected window has passed, reply to this message and we will investigate with the carrier right away.

Best,
{{business_name}} Support""",
    ),
    c.SHIPPING_INFO: (
        True,
        """Hi {{customer_name}},

Thanks for your question about shipping. We aim to dispatch orders within 1-2 business days. Standard delivery usually takes 3-5 business days after dispatch, and you will receive a tracking link as soon as your parcel is on its way.

For destinations outside our standard area, delivery can take a little longer. If you need an exact estimate, reply with your country and postcode.

Best,
{{business_name}} Support""",
    ),
    c.PRODUCT_QUESTION: (
        True,
        """Hi {{customer_name}},

Thanks for your interest! You will find sizing, materials, and stock details on each product page. If you tell us the exact item you are looking at, we will confirm availability during our business hours ({{business_hours}}).

If your question is about an existing order, reply with your order number and we will take a look.

Best,
{{business_name}} Support""",
    ),
    c.RETURNS_REFUNDS: (
        False,
        """Hi {{customer_name}},

We are sorry to hear that something is not right. Our returns team will review your request and reply within one business day with the next steps.

If your item arrived damaged, please include a photo when you reply so we can sort it out faster.

Best,
{{business_name}} Support""",
    ),
    c.BILLING_PAYMENT: (
        False,
        """Hi {{customer_name}},

Thanks for flagging this. Our billing team will review the charge and get back to you within one business day.

For your security, please do not send full card numbers by email. You can also reach us at {{support_email}} if you need to add anything.

Best,
{{business_name}} Support""",
    ),
    c.ACCOUNT_ACCESS: (
        False,
        """Hi {{customer_name}},

We are sorry you are having trouble accessing your account. For security, our team will verify a few details and help you regain access within one business day.

Please do not send your password in a reply.

Best,
{{business_name}} Support""",
    ),
    c.COMPLAINT: (
        False,
        """Hi {{customer_name}},

Thank you for telling us what went wrong. We are sorry for the experience and want to make it right. A member of our team will review your message and reply personally within one business day.

Best,
{{business_name}} Support""",
    ),
    c.OTHER: (
        False,
        """Hi {{customer_name}},

Thanks for your message. A member of our support team will review it and reply within one business day.

Best,
{{business_name}} Support""",
    ),
}

PLACEHOLDERS = ["customer_name", "order_id", "business_name", "business_hours", "support_email"]


def seed_reply_templates(session: Session) -> None:
    """Insert missing templates without overwriting edits made by the shop owner."""

    existing = set(session.scalars(select(ReplyTemplate.category)))
    for category, (auto_send, body) in TEMPLATES.items():
        if category in existing:
            continue
        session.add(
            ReplyTemplate(
                category=category,
                body_template=body,
                auto_send=auto_send,
                active=True,
            )
        )
    session.commit()
