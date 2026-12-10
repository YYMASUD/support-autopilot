from __future__ import annotations

import pytest

from app.core.renderer import MissingTemplateData, placeholders_in, render


def test_extracts_placeholders():
    assert placeholders_in("Hi {{ name }}, order {{order_id}}") == {"name", "order_id"}


def test_render_substitutes_and_trims():
    result = render(
        "Hi {{ customer_name }},\n\nOrder {{ order_id }} is on its way.",
        {"customer_name": " Sam ", "order_id": "A-100"},
    )
    assert result == "Hi Sam,\n\nOrder A-100 is on its way."


def test_missing_value_raises():
    with pytest.raises(MissingTemplateData) as excinfo:
        render("Hi {{customer_name}}, order {{order_id}}", {"customer_name": "Sam"})
    assert excinfo.value.missing == {"order_id"}


def test_empty_value_counts_as_missing():
    with pytest.raises(MissingTemplateData):
        render("Order {{order_id}}", {"order_id": "   "})


def test_no_placeholders_is_untouched():
    body = "Thanks for reaching out. We will reply soon."
    assert render(body, {}) == body
