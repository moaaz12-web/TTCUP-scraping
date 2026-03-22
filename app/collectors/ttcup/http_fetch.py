from __future__ import annotations

import json
from http.cookiejar import Cookie
from pathlib import Path
from typing import Any

import httpx

DEFAULT_TTCUP_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    ),
}


def _is_ttcup_cookie_domain(domain: str) -> bool:
    normalized = domain.lstrip(".").lower()
    return normalized == "ttcup.com" or normalized.endswith(".ttcup.com")


def load_storage_state_cookies(storage_state_path: Path) -> httpx.Cookies:
    if not storage_state_path.exists():
        raise FileNotFoundError(
            f"Playwright storage state was not found at {storage_state_path}. "
            "Run `ttcup-collector bootstrap-session` first."
        )

    payload = json.loads(storage_state_path.read_text(encoding="utf-8"))
    cookies = httpx.Cookies()
    ttcup_cookie_count = 0

    for item in payload.get("cookies", []):
        name = item.get("name")
        value = item.get("value")
        domain = item.get("domain")
        path = item.get("path", "/")
        if not name or value is None or not domain:
            continue
        cookies.set(name, value, domain=domain, path=path)
        if _is_ttcup_cookie_domain(domain):
            ttcup_cookie_count += 1

    if ttcup_cookie_count == 0:
        raise ValueError(
            f"Playwright storage state at {storage_state_path} does not contain TTCup session cookies. "
            "Run `ttcup-collector bootstrap-session` first."
        )

    return cookies


def _load_storage_state_payload(storage_state_path: Path) -> dict[str, Any]:
    if not storage_state_path.exists():
        raise FileNotFoundError(
            f"Playwright storage state was not found at {storage_state_path}. "
            "Run `ttcup-collector bootstrap-session` first."
        )

    return json.loads(storage_state_path.read_text(encoding="utf-8"))


def _serialize_cookie(cookie: Cookie) -> dict[str, Any]:
    same_site = cookie.get_nonstandard_attr("SameSite") or "Lax"
    return {
        "name": cookie.name,
        "value": cookie.value,
        "domain": cookie.domain,
        "path": cookie.path,
        "expires": float(cookie.expires) if cookie.expires is not None else -1,
        "httpOnly": cookie.has_nonstandard_attr("HttpOnly"),
        "secure": cookie.secure,
        "sameSite": same_site,
    }


def persist_storage_state_cookies(
    storage_state_path: Path,
    cookies: httpx.Cookies,
) -> None:
    payload = _load_storage_state_payload(storage_state_path)
    preserved_cookies = [
        item
        for item in payload.get("cookies", [])
        if not _is_ttcup_cookie_domain(str(item.get("domain", "")))
    ]
    ttcup_cookies = [
        _serialize_cookie(cookie)
        for cookie in cookies.jar
        if _is_ttcup_cookie_domain(cookie.domain)
    ]
    payload["cookies"] = preserved_cookies + ttcup_cookies
    storage_state_path.write_text(json.dumps(payload), encoding="utf-8")


def sync_client_cookies_from_storage_state(
    client: httpx.Client,
    storage_state_path: Path,
) -> None:
    client.cookies.jar.clear()
    client.cookies.update(load_storage_state_cookies(storage_state_path))


def build_http_client(
    *,
    storage_state_path: Path,
    timeout_ms: int,
) -> httpx.Client:
    return httpx.Client(
        cookies=load_storage_state_cookies(storage_state_path),
        follow_redirects=True,
        headers=DEFAULT_TTCUP_HEADERS,
        timeout=timeout_ms / 1000,
        verify=False,
    )
