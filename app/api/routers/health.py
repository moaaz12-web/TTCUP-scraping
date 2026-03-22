from __future__ import annotations

import datetime as dt
import logging

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import get_db_session
from app.schemas.health import HealthResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health_check(
    session: AsyncSession = Depends(get_db_session),
) -> HealthResponse | JSONResponse:
    settings = get_settings()
    timestamp = dt.datetime.now(dt.UTC)

    try:
        await session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("Database health check failed.")
        payload = HealthResponse(
            service=settings.app_name,
            status="degraded",
            database="down",
            timestamp=timestamp,
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload.model_dump(mode="json"),
        )

    return HealthResponse(
        service=settings.app_name,
        status="ok",
        database="up",
        timestamp=timestamp,
    )
