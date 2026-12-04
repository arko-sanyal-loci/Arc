"""Isolated Playwright/Chromium research tools with SSRF controls."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urljoin, urlsplit

from core.scratchpad import scratch
from core.tool_dispatcher import dispatcher
from core.tool_governance import ToolMetadata

GOOGLE_HOME = "https://www.google.com/"
MAX_TEXT = 100_000
MAX_LINKS = 100
TIMEOUT_MS = 20_000


def validate_public_url(url: str, resolver=socket.getaddrinfo) -> str:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("only fully qualified HTTP(S) URLs are allowed")
    if parsed.username or parsed.password:
        raise ValueError("credentials embedded in URLs are forbidden")
    host = parsed.hostname.rstrip(".").lower()
    if host in {"localhost", "metadata.google.internal"}:
        raise ValueError("local or metadata destinations are forbidden")
    for item in resolver(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(item[4][0])
        if not ip.is_global:
            raise ValueError("non-public network destinations are forbidden")
    return url


def google_search_url(query: str) -> str:
    if not query.strip():
        raise ValueError("query must not be empty")
    return f"{GOOGLE_HOME}search?q={quote_plus(query.strip())}"


async def _browse(url: str, extract_links: bool, screenshot: bool) -> dict[str, Any]:
    validate_public_url(url)
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError("Playwright is required; install dependencies and Chromium") from exc
    captured = datetime.now(timezone.utc).isoformat()
    with tempfile.TemporaryDirectory(prefix="arc-browser-") as profile:
        async with async_playwright() as pw:
            context = await pw.chromium.launch_persistent_context(
                profile, headless=True, ignore_https_errors=False,
                args=["--disable-extensions"],
            )
            page = context.pages[0] if context.pages else await context.new_page()

            async def guard(route: Any) -> None:
                try:
                    validate_public_url(route.request.url)
                except ValueError:
                    await route.abort("blockedbyclient")
                else:
                    await route.continue_()

            await page.route("**/*", guard)
            await page.goto(url, wait_until="domcontentloaded", timeout=TIMEOUT_MS)
            final_url = page.url
            validate_public_url(final_url)
            extracted = await extract_page(page, final_url, extract_links)
            title = extracted["title"]
            text = extracted["text"]
            lower = text.lower()
            blocked = next((x for x in ("captcha", "consent", "access denied", "unusual traffic") if x in lower), None)
            links = extracted["links"]
            artifact = None
            if screenshot:
                out = Path(tempfile.gettempdir()) / f"arc-browser-{int(datetime.now().timestamp())}.png"
                await page.screenshot(path=str(out), full_page=True)
                artifact = str(out)
            await context.close()
    evidence = {"title": title, "final_url": final_url, "text": text,
                "links": links, "screenshot_artifact": artifact,
                "captured_at": captured, "access_block": blocked}
    store_evidence(evidence)
    return evidence


async def extract_page(page: Any, final_url: str, extract_links: bool) -> dict[str, Any]:
    """Extract bounded readable content; separated for deterministic tests."""
    title = await page.title()
    text = (await page.locator("body").inner_text(timeout=TIMEOUT_MS))[:MAX_TEXT]
    links: list[dict[str, str]] = []
    if extract_links:
        for anchor in (await page.locator("a[href]").all())[:MAX_LINKS]:
            href = await anchor.get_attribute("href")
            if not href:
                continue
            absolute = urljoin(final_url, href)
            try:
                validate_public_url(absolute)
            except ValueError:
                continue
            links.append({"text": (await anchor.inner_text())[:300], "url": absolute})
    return {"title": title, "text": text, "links": links}


def store_evidence(evidence: dict[str, Any]) -> None:
    """Synchronize bounded, cited browser evidence into request scratch state."""
    scratch.push("browser_evidence", json.dumps({
        "source_url": evidence["final_url"],
        "captured_at": evidence["captured_at"],
        "title": evidence["title"],
        "text": evidence["text"][:20_000],
    }), tier="hop")


async def browser_fetch(args: dict[str, Any]) -> str:
    return json.dumps(await _browse(str(args["url"]), bool(args.get("extract_links", True)),
                                    bool(args.get("screenshot", False))))


async def browser_search(args: dict[str, Any]) -> str:
    return json.dumps(await _browse(google_search_url(str(args["query"])), True,
                                    bool(args.get("screenshot", False))))


def register_browser_tools() -> None:
    metadata = ToolMetadata(capability="browser_read", externality="read")
    dispatcher.register("arc_browser_fetch", "Open a public HTTP(S) page in isolated Chromium and extract evidence.",
        {"type": "object", "properties": {"url": {"type": "string"},
         "extract_links": {"type": "boolean", "default": True},
         "screenshot": {"type": "boolean", "default": False}}, "required": ["url"]},
        browser_fetch, tags=["browser", "research"], overwrite=True, metadata=metadata)
    dispatcher.register("arc_browser_search", "Search Google in isolated Chromium and extract evidence.",
        {"type": "object", "properties": {"query": {"type": "string"},
         "screenshot": {"type": "boolean", "default": False}}, "required": ["query"]},
        browser_search, tags=["browser", "research"], metadata=metadata)


register_browser_tools()
