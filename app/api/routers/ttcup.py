from __future__ import annotations

import httpx
from fastapi import APIRouter, HTTPException

from app.schemas.ttcup import TtcupPreviewResponse
from app.services.ttcup_preview import fetch_ttcup_video_page, parse_ttcup_video_html

router = APIRouter(prefix="/api/v1/ttcup", tags=["ttcup"])


@router.get("/videos/{page_identifier}/preview", response_model=TtcupPreviewResponse)
async def preview_ttcup_video_page(page_identifier: str) -> TtcupPreviewResponse:
    try:
        source_url, http_status, html = await fetch_ttcup_video_page(page_identifier)
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail=f"Failed to fetch TTCup page: {exc}") from exc

    return parse_ttcup_video_html(
        page_identifier=page_identifier,
        source_url=source_url,
        html=html,
        http_status=http_status,
    )
