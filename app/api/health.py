"""Health check endpoint."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.schemas.transcription import HealthResponse

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Check API and database health",
)
async def health_check(db: AsyncSession = Depends(get_db)) -> HealthResponse | JSONResponse:
    """Verify PostgreSQL connectivity and return active STT configuration."""
    settings = get_settings()
    db_status = "connected"
    http_status = status.HTTP_200_OK

    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - defensive runtime check
        logger.error("Health check database ping failed: %s", exc)
        db_status = "unreachable"
        http_status = status.HTTP_503_SERVICE_UNAVAILABLE

    payload = HealthResponse(
        status="ok" if db_status == "connected" else "degraded",
        database=db_status,
        stt_engine=settings.stt_engine or "whisper",
        whisper_model=settings.whisper_model or "small",
    )
    if http_status != status.HTTP_200_OK:
        return JSONResponse(status_code=http_status, content=payload.model_dump())
    return payload
