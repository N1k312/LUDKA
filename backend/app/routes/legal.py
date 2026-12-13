"""Публичные юридические страницы — без входа: политика обработки персональных данных."""

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.services.legal import POLICY_PATH, policy_html

router = APIRouter()


@router.get(POLICY_PATH, response_class=HTMLResponse, include_in_schema=False)
async def privacy_policy() -> HTMLResponse:
    """Одна политика на все заведения; ссылка — из /privacy, «Мои данные» и правил акции."""
    return HTMLResponse(policy_html(), headers={"Cache-Control": "public, max-age=300"})
