from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.sync_api import Page, sync_playwright

from scraper.classify import classify_page


def make_raw_stem(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.strip("/").replace("/", "_") or "home"
    if parsed.query:
        path = f"{path}_{hashlib.sha1(parsed.query.encode('utf-8')).hexdigest()[:8]}"
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
    safe_path = "".join(char if char.isalnum() or char in "._-" else "_" for char in path)
    return f"{safe_path}_{digest}"


def _content_hash(html: str) -> str:
    return hashlib.sha256(html.encode("utf-8")).hexdigest()


def fetch_one(
    page: Page,
    url: str,
    raw_dir: Path,
    wait_until: str = "networkidle",
    timeout_ms: int = 45_000,
) -> dict[str, Any]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    responses: list[dict[str, Any]] = []

    def on_response(response: Any) -> None:
        resource_type = response.request.resource_type
        if resource_type not in {"xhr", "fetch"}:
            return
        responses.append(
            {
                "url": response.url,
                "status": response.status,
                "resource_type": resource_type,
                "content_type": response.headers.get("content-type"),
            }
        )

    page.on("response", on_response)
    error: str | None = None
    html = ""
    title = ""
    final_url = url
    http_status: int | None = None

    try:
        response = page.goto(url, wait_until=wait_until, timeout=timeout_ms)
        if response:
            http_status = response.status
        html = page.content()
        title = page.title()
        final_url = page.url
    except Exception as exc:  # Playwright exposes several timeout/navigation exception types.
        error = f"{type(exc).__name__}: {exc}"
        try:
            html = page.content()
            title = page.title()
            final_url = page.url
        except Exception:
            pass
    finally:
        page.remove_listener("response", on_response)

    stem = make_raw_stem(url)
    raw_path = raw_dir / f"{stem}.html"
    raw_path.write_text(html, encoding="utf-8")

    meta = {
        "url": url,
        "final_url": final_url,
        "title": title,
        "http_status": http_status,
        "page_type": classify_page(html, final_url=final_url, title=title),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "raw_path": str(raw_path),
        "html_bytes": len(html.encode("utf-8")),
        "content_hash": _content_hash(html),
        "xhr_or_fetch": responses,
        "error": error,
    }
    raw_path.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def fetch_urls(
    urls: list[str],
    profile_dir: Path,
    raw_dir: Path,
    headless: bool = True,
    wait_until: str = "networkidle",
    timeout_ms: int = 45_000,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=headless,
        )
        page = context.new_page()
        for url in urls:
            results.append(
                fetch_one(
                    page=page,
                    url=url,
                    raw_dir=raw_dir,
                    wait_until=wait_until,
                    timeout_ms=timeout_ms,
                )
            )
        context.close()

    return results
