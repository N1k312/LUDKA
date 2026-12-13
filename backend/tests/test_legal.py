"""Шаблон правил акции и публичная политика обработки персональных данных (services/legal.py)."""

import pytest

from app.config import get_settings
from app.models import Club
from app.platform_bot.handlers import RULES_MAX_LENGTH
from app.services.legal import rules_template


@pytest.mark.parametrize("kind,must", [
    ("pc", "раз в 7 дней"),
    ("barber", "после каждого визита: мастер отмечает визит"),
    ("coffee", "после каждой покупки: бариста отмечает покупку"),
])
def test_rules_template_fits_type(kind, must):
    text = rules_template(Club(name="Тест <b>", business_type=kind, cooldown_seconds=7 * 86400))
    assert must in text and len(text) <= RULES_MAX_LENGTH
    for words in ("Организатор акции — Тест <b>", "бесплатное", "автоматически и случайно",
                  "не обменивается на деньги", "/forget"):
        assert words in text
    assert "клуб" not in text.lower() or kind == "pc"


async def test_policy_page_is_public_html(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "operator_name", "ИП <Тест>")
    monkeypatch.setattr(get_settings(), "operator_contact", "@support")
    r = await client.get("/api/legal/privacy")  # без initData: страница публичная
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    for words in ("Политика обработки персональных данных", "ИП &lt;Тест&gt;", "@support",
                  "Республике Казахстан", "24 месяца", "/forget", "Cloudflare"):
        assert words in r.text
    assert "<Тест>" not in r.text


async def test_policy_without_operator_name(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "operator_name", "")
    monkeypatch.setattr(get_settings(), "operator_contact", "")
    r = await client.get("/api/legal/privacy")
    assert "оператор платформы игр" in r.text and "через администратора заведения" in r.text
