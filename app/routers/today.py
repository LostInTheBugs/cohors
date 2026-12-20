"""Cohors — « Ce soir / À faire »: one call for the dashboard's top card (GET /api/me/today)."""
from __future__ import annotations

from fastapi import APIRouter, Request

from app.core.auth import _require_user
from app.core.db import _db, _db_lock
from app.services.today import build_today

router = APIRouter()


@router.get("/api/me/today")
def api_me_today(request: Request):
    """Tableau de bord personnel : prochain raid, mon inscription, actions du soir (i18n côté i18n.js)."""
    user = _require_user(request)
    with _db_lock, _db() as conn:
        return build_today(conn, dict(user))
