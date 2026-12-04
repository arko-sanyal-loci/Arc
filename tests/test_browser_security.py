import socket

import pytest

from core.browser import TIMEOUT_MS, extract_page, google_search_url, store_evidence, validate_public_url
from core.scratchpad import scratch
from core.tool_dispatcher import dispatcher


def _resolver(ip):
    def resolve(*args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]
    return resolve


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "https://user:pass@example.com/",
    "http://localhost/", "http://169.254.169.254/latest/meta-data/",
])
def test_rejects_unsafe_urls(url):
    with pytest.raises(ValueError):
        validate_public_url(url, resolver=_resolver("169.254.169.254"))


def test_allows_public_http_and_https():
    assert validate_public_url("https://example.com/a", resolver=_resolver("93.184.216.34"))


def test_google_query_encoding_and_registration():
    assert google_search_url('site:example.com "exact phrase"') == (
        "https://www.google.com/search?q=site%3Aexample.com+%22exact+phrase%22"
    )
    assert "arc_browser_search" in dispatcher
    assert "arc_browser_fetch" in dispatcher


def test_evidence_sync_preserves_url_and_timestamp():
    scratch.clear()
    store_evidence({"final_url": "https://example.com/source", "captured_at": "2026-11-29T00:00:00Z",
                    "title": "Primary", "text": "evidence"})
    saved = scratch.get("browser_evidence")
    assert "https://example.com/source" in saved
    assert "2026-11-29T00:00:00Z" in saved
    assert TIMEOUT_MS == 20_000


def test_browser_tools_are_exposed_through_mcp():
    from app.server import MCP_TOOLS
    names = {tool["name"] for tool in MCP_TOOLS}
    assert {"arc_browser_search", "arc_browser_fetch"} <= names


def test_extraction_is_bounded_and_uses_timeout():
    import asyncio

    class Body:
        async def inner_text(self, timeout):
            assert timeout == TIMEOUT_MS
            return "x" * 100_001

    class Links:
        async def all(self):
            return []

    class Page:
        async def title(self):
            return "Example"

        def locator(self, selector):
            return Body() if selector == "body" else Links()

    result = asyncio.run(extract_page(Page(), "https://example.com", True))
    assert result["title"] == "Example"
    assert len(result["text"]) == 100_000
    assert result["links"] == []
