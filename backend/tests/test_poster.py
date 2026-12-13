"""Постер для ресепшена: тексты по типу заведения, PDF A4, длинное название и битый логотип не ломают."""

from app.models import Club
from app.services import poster
from app.services.business import BusinessType

LINK = "https://t.me/test_bot?start=desk"


def club(kind: BusinessType, name: str = "Барбер Кинг", branding: dict | None = None) -> Club:
    return Club(id=424242, name=name, business_type=kind, branding=branding or {})


def test_barber_texts_are_about_visit():
    ru, kk = poster.texts(club(BusinessType.BARBER))
    assert "После визита" in ru.headline and any("мастер отметит" in s for s in ru.steps)
    assert "мастеру или администратору" in ru.steps[-1] and "Одна игра за визит" in ru.footer
    assert "шеберге" in kk.steps[-1]


def test_club_and_coffee_texts_have_no_visit():
    for kind, staff in ((BusinessType.COMPUTER_CLUB, "администратору"), (BusinessType.COFFEE, "бариста")):
        ru, kk = poster.texts(club(kind))
        assert "визит" not in " ".join(ru.steps) and staff in ru.steps[-1]
        assert "бот клуба" in ru.steps[1] if kind == BusinessType.COMPUTER_CLUB else "бот кофейни" in ru.steps[1]


def test_render_is_a4_pdf_and_fits(monkeypatch):
    warnings = []
    monkeypatch.setattr(poster.logger, "warning", lambda *a: warnings.append(a))
    for kind in BusinessType:
        pdf = poster.render(club(kind, "Очень длинное название заведения " * 3), LINK)
        assert pdf.startswith(b"%PDF-") and b"/MediaBox [ 0 0 595" in pdf
    assert not warnings


def test_broken_logo_does_not_break_poster(tmp_path, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "media_dir", str(tmp_path))
    (tmp_path / "424242").mkdir()
    (tmp_path / "424242" / "logo.png").write_bytes(b"not an image")
    assert poster.render(club(BusinessType.BARBER, branding={"logo": "logo.png"}), LINK).startswith(b"%PDF-")
