from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.schemas.ttcup import TtcupExtractedTable, TtcupFieldStats, TtcupPreviewResponse

TTCUP_BASE_URL = "https://ttcup.com"
SKIP_PLAYER_PATHS = {"players", "rating", "tournaments", "scroll", "choice"}
VIDEO_PAGE_PATH_PATTERN = re.compile(r"^/videos/(?P<page_identifier>[^/?#]+)/?$")
MATCH_VIDEO_PAGE_IDENTIFIER_PATTERN = re.compile(r"^[0-9a-f]{40}$")


def normalize_text(value: str | None) -> str | None:
    if value is None:
        return None

    normalized = re.sub(r"\s+", " ", value).strip()
    return normalized or None


def unique_preserve_order(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []

    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)

    return result


def build_ttcup_video_url(page_identifier: str) -> str:
    cleaned_identifier = page_identifier.strip("/")
    return f"{TTCUP_BASE_URL}/videos/{cleaned_identifier}/"


def extract_video_page_identifier_from_url(url: str, base_url: str = TTCUP_BASE_URL) -> str | None:
    absolute_url = urljoin(base_url, url)
    parsed = urlparse(absolute_url)

    if parsed.netloc and not parsed.netloc.endswith("ttcup.com"):
        return None

    match = VIDEO_PAGE_PATH_PATTERN.match(parsed.path)
    if not match:
        return None

    return match.group("page_identifier")


def extract_video_page_identifiers_from_html(
    html: str,
    base_url: str = TTCUP_BASE_URL,
) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    page_identifiers: list[str] = []

    for anchor in soup.select("a[href*='/videos/']"):
        href = anchor.get("href", "").strip()
        if not href:
            continue

        page_identifier = extract_video_page_identifier_from_url(href, base_url=base_url)
        if page_identifier:
            page_identifiers.append(page_identifier)

    return unique_preserve_order(page_identifiers)


def is_match_video_page_identifier(page_identifier: str) -> bool:
    return MATCH_VIDEO_PAGE_IDENTIFIER_PATTERN.fullmatch(page_identifier) is not None


def extract_match_video_page_identifiers_from_html(
    html: str,
    base_url: str = TTCUP_BASE_URL,
) -> list[str]:
    return [
        page_identifier
        for page_identifier in extract_video_page_identifiers_from_html(html, base_url=base_url)
        if is_match_video_page_identifier(page_identifier)
    ]


def extract_tables(soup: BeautifulSoup) -> list[TtcupExtractedTable]:
    extracted: list[TtcupExtractedTable] = []

    for index, table in enumerate(soup.find_all("table"), start=1):
        headers = [
            normalize_text(cell.get_text(" ", strip=True)) or ""
            for cell in table.select("thead th")
        ]

        rows: list[list[str]] = []
        row_nodes = table.select("tbody tr") or table.find_all("tr")

        for row in row_nodes:
            cells = row.find_all(["td", "th"])
            if not cells:
                continue

            row_values = [
                normalize_text(cell.get_text(" ", strip=True)) or ""
                for cell in cells
            ]

            if headers and row_values == headers:
                continue

            if any(value for value in row_values):
                rows.append(row_values)

        extracted.append(
            TtcupExtractedTable(
                index=index,
                headers=headers,
                rows=rows,
                row_count=len(rows),
            )
        )

    return extracted


def extract_player_links(soup: BeautifulSoup) -> tuple[list[str], list[str]]:
    names: list[str] = []
    links: list[str] = []

    for anchor in soup.select("a[href*='/players/']"):
        href = anchor.get("href", "").strip()
        if not href:
            continue

        path = href.strip("/").split("/")
        if len(path) < 2 or path[0] != "players":
            continue

        if path[1] in SKIP_PLAYER_PATHS:
            continue

        absolute_url = urljoin(TTCUP_BASE_URL, href)
        text = normalize_text(anchor.get_text(" ", strip=True))

        links.append(absolute_url)
        if text:
            names.append(text)

    return unique_preserve_order(names), unique_preserve_order(links)


def extract_score_candidates(body_text: str) -> list[str]:
    candidates = re.findall(r"\b\d{1,2}\s*:\s*\d{1,2}\b", body_text)
    scores: list[str] = []

    for candidate in candidates:
        left_raw, right_raw = [part.strip() for part in candidate.split(":")]
        left = int(left_raw)
        right = int(right_raw)

        # Exclude obvious time values like 00:12 or 18:30 while keeping
        # table-tennis style scores such as 1:0, 11:9, or 10:12.
        if (len(left_raw) == 2 and left_raw.startswith("0")) or left > 21 or right > 21:
            continue

        scores.append(f"{left}:{right}")

    return unique_preserve_order(scores)


def detect_captcha(soup: BeautifulSoup, html: str, body_text: str) -> bool:
    if soup.select_one("form[action*='/captcha/']"):
        return True

    if soup.select_one("script[src*='recaptcha']"):
        return True

    captcha_markers = ["i'm not a robot", "g-recaptcha", "/captcha/"]
    haystacks = f"{html}\n{body_text}".lower()
    return any(marker in haystacks for marker in captcha_markers)


def detect_captcha_response(source_url: str, html: str) -> bool:
    soup = BeautifulSoup(html, "html.parser")
    body_text = normalize_text(soup.get_text(" ", strip=True)) or ""

    if "/captcha/" in source_url:
        return True

    return detect_captcha(soup, html, body_text)


def parse_ttcup_video_html(
    page_identifier: str,
    source_url: str,
    html: str,
    http_status: int,
) -> TtcupPreviewResponse:
    soup = BeautifulSoup(html, "html.parser")
    body_text = normalize_text(soup.get_text(" ", strip=True)) or ""

    title = normalize_text(soup.title.get_text(" ", strip=True) if soup.title else None)

    meta_title = normalize_text(
        (soup.find("meta", attrs={"name": "title"}) or {}).get("content")
        or (soup.find("meta", attrs={"property": "og:title"}) or {}).get("content")
    )
    meta_description = normalize_text(
        (soup.find("meta", attrs={"name": "description"}) or {}).get("content")
        or (soup.find("meta", attrs={"property": "og:description"}) or {}).get("content")
    )

    headings = unique_preserve_order(
        [
            heading
            for heading in (
                normalize_text(node.get_text(" ", strip=True))
                for node in soup.select("h1, h2, h3, h4")
            )
            if heading
        ]
    )

    player_names, player_links = extract_player_links(soup)
    tables = extract_tables(soup)

    score_candidates = extract_score_candidates(body_text)
    date_candidates = unique_preserve_order(
        re.findall(
            r"\b\d{1,2}:\d{2}(?::\d{2})?(?:,\s*|\s+)\d{1,2}\.\d{1,2}\.\d{2,4}\b",
            body_text,
        )
    )

    captcha_detected = detect_captcha(soup, html, body_text)
    if "/captcha/" in source_url:
        captcha_detected = True

    if http_status == 404:
        status = "not_found"
    elif captcha_detected:
        status = "captcha"
    elif tables or player_names or score_candidates:
        status = "ok"
    else:
        status = "partial"

    return TtcupPreviewResponse(
        page_identifier=page_identifier,
        source_url=source_url,
        http_status=http_status,
        status=status,
        captcha_detected=captcha_detected,
        title=title,
        meta_title=meta_title,
        meta_description=meta_description,
        headings=headings,
        player_names=player_names,
        player_links=player_links,
        score_candidates=score_candidates,
        date_candidates=date_candidates,
        tables=tables,
        field_stats=TtcupFieldStats(
            heading_count=len(headings),
            table_count=len(tables),
            player_link_count=len(player_links),
            score_candidate_count=len(score_candidates),
            date_candidate_count=len(date_candidates),
        ),
        raw_text_excerpt=body_text[:500] or None,
    )


async def fetch_ttcup_video_page(page_identifier: str) -> tuple[str, int, str]:
    source_url = build_ttcup_video_url(page_identifier)

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/123.0.0.0 Safari/537.36"
        )
    }

    # TTCup's certificate chain does not validate cleanly in this environment,
    # so disable TLS verification for this preview-only route.
    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=20.0,
        verify=False,
        headers=headers,
    ) as client:
        response = await client.get(source_url)

    return str(response.url), response.status_code, response.text
