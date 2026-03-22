from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class TtcupExtractedTable(BaseModel):
    index: int
    headers: list[str]
    rows: list[list[str]]
    row_count: int


class TtcupFieldStats(BaseModel):
    heading_count: int
    table_count: int
    player_link_count: int
    score_candidate_count: int
    date_candidate_count: int


class TtcupPreviewResponse(BaseModel):
    page_identifier: str
    source_url: str
    http_status: int
    status: Literal["ok", "partial", "captcha", "not_found"]
    captcha_detected: bool
    title: str | None = None
    meta_title: str | None = None
    meta_description: str | None = None
    headings: list[str]
    player_names: list[str]
    player_links: list[str]
    score_candidates: list[str]
    date_candidates: list[str]
    tables: list[TtcupExtractedTable]
    field_stats: TtcupFieldStats
    raw_text_excerpt: str | None = None
