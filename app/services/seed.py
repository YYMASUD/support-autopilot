from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import constants as c
from app.models import KnowledgeArticle, ReplyTemplate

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

TEMPLATE_TRANSLATIONS: dict[str, dict[str, str]] = {
    c.ORDER_STATUS: {
        "es": """Hola {{customer_name}},

Gracias por escribir sobre el pedido {{order_id}}. Los pedidos suelen llegar dentro del plazo indicado en tu confirmación de envío.

Si ese plazo ya ha pasado, responde a este mensaje y lo revisaremos con la empresa de transporte.

Un saludo,
{{business_name}} Support""",
        "de": """Hallo {{customer_name}},

vielen Dank für deine Nachricht zu Bestellung {{order_id}}. Bestellungen kommen normalerweise innerhalb des in der Versandbestätigung genannten Zeitraums an.

Wenn dieser Zeitraum verstrichen ist, antworte einfach auf diese Nachricht und wir prüfen den Versand.

Viele Grüße,
{{business_name}} Support""",
    },
    c.SHIPPING_INFO: {
        "es": """Hola {{customer_name}},

Gracias por tu pregunta sobre el envío. Preparamos los pedidos en 1-2 días laborables. La entrega estándar suele tardar 3-5 días laborables y recibirás un enlace de seguimiento cuando el paquete salga.

Para destinos internacionales puede tardar un poco más. Si necesitas una estimación exacta, responde con tu país y código postal.

Un saludo,
{{business_name}} Support""",
        "de": """Hallo {{customer_name}},

vielen Dank für deine Frage zum Versand. Wir versenden Bestellungen normalerweise innerhalb von 1-2 Werktagen. Die Standardlieferung dauert danach meist 3-5 Werktage, und du erhältst einen Tracking-Link, sobald das Paket unterwegs ist.

Bei internationalen Zielen kann es etwas länger dauern. Für eine genaue Schätzung antworte bitte mit Land und Postleitzahl.

Viele Grüße,
{{business_name}} Support""",
    },
    c.PRODUCT_QUESTION: {
        "es": """Hola {{customer_name}},

Gracias por tu interés. En cada página de producto encontrarás tallas, materiales y disponibilidad. Si nos dices el artículo exacto, confirmaremos la disponibilidad durante nuestro horario de atención ({{business_hours}}).

Si tu pregunta es sobre un pedido existente, responde con tu número de pedido.

Un saludo,
{{business_name}} Support""",
        "de": """Hallo {{customer_name}},

vielen Dank für dein Interesse. Auf jeder Produktseite findest du Größen, Materialien und Verfügbarkeit. Wenn du uns den genauen Artikel nennst, bestätigen wir die Verfügbarkeit während unserer Geschäftszeiten ({{business_hours}}).

Wenn es um eine bestehende Bestellung geht, antworte bitte mit deiner Bestellnummer.

Viele Grüße,
{{business_name}} Support""",
    },
}

# Small, safe knowledge base seeded on first start. Admins can edit or deactivate
# articles through /articles without redeploying.
KNOWLEDGE_ARTICLES: list[dict[str, str]] = [
    {
        "slug": "shipping-times",
        "title": "Shipping times and delivery estimates",
        "tags": "shipping delivery times international",
        "body": (
            "Standard delivery usually takes 3-5 business days after dispatch. "
            "International orders can take 7-14 business days. You will receive a "
            "tracking link as soon as your parcel ships."
        ),
    },
    {
        "slug": "tracking-your-parcel",
        "title": "Tracking your parcel",
        "tags": "tracking parcel carrier",
        "body": (
            "When your order ships we email a tracking link. It can take up to 24 "
            "hours for the carrier to show the first scan. If tracking has not "
            "updated after 48 hours, reply and we will investigate."
        ),
    },
    {
        "slug": "sizing-and-fit",
        "title": "Sizing and fit",
        "tags": "size sizing fit measurements",
        "body": (
            "Our sizes run true to standard measurements. Each product page has a "
            "size chart with chest, waist, and length measurements. If you are "
            "between sizes, we recommend sizing up."
        ),
    },
    {
        "slug": "materials-and-care",
        "title": "Materials and care",
        "tags": "material materials care washing fabric",
        "body": (
            "Product pages list the materials for each item. Most apparel is machine "
            "washable at 30 degrees; check the care label inside the item before washing."
        ),
    },
    {
        "slug": "stock-and-restocks",
        "title": "Stock and restocks",
        "tags": "stock restock availability waitlist",
        "body": (
            "If an item is out of stock, join the waitlist on the product page. We "
            "restock popular sizes every 2-3 weeks and email the waitlist first."
        ),
    },
]


def seed_reply_templates(session: Session) -> None:
    """Insert missing templates without overwriting edits made by the shop owner."""

    existing = set(session.scalars(select(ReplyTemplate.category)))
    for category, (auto_send, body) in TEMPLATES.items():
        if category in existing:
            if category in TEMPLATE_TRANSLATIONS:
                template = session.scalar(
                    select(ReplyTemplate).where(ReplyTemplate.category == category)
                )
                if template is not None and not template.translations:
                    template.translations = TEMPLATE_TRANSLATIONS[category]
            continue
        session.add(
            ReplyTemplate(
                category=category,
                body_template=body,
                translations=TEMPLATE_TRANSLATIONS.get(category, {}),
                auto_send=auto_send,
                active=True,
            )
        )
    session.commit()


def seed_knowledge_articles(session: Session) -> None:
    existing = set(session.scalars(select(KnowledgeArticle.slug)))
    for item in KNOWLEDGE_ARTICLES:
        if item["slug"] in existing:
            continue
        session.add(
            KnowledgeArticle(
                slug=item["slug"],
                title=item["title"],
                body=item["body"],
                tags=item["tags"],
                active=True,
            )
        )
    session.commit()
