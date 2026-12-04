"""Opt-in, bounded fetch of public HTTPS documents for Arc tool calls.

This is a text fetcher, not a browser. It never executes page scripts, sends
cookies or credentials, or follows a redirect without checking its new target.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import html
from html.parser import HTMLParser
import http.client
import ipaddress
import json
import os
import socket
import ssl
import time
from urllib.parse import urljoin, urlsplit, urlunsplit

MAX_BYTES = 256 * 1024
MAX_TEXT = 12000
MAX_REDIRECTS = 3
TOTAL_SECONDS = 10.0
_resolver = ThreadPoolExecutor(max_workers=4, thread_name_prefix="arc-public-dns")


def browser_enabled() -> bool:
    """Only the exact configured value enables network access."""
    return os.getenv("ARC_BROWSER_FETCH_ENABLED") == "1"


def _target(url: str) -> tuple[str, str, str]:
    if not isinstance(url, str) or len(url) > 2048 or any(ord(c) < 32 for c in url):
        raise ValueError("invalid URL")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("only public HTTPS URLs without credentials are allowed")
    try:
        if parsed.port not in (None, 443):
            raise ValueError("only HTTPS port 443 is allowed")
        host = parsed.hostname.encode("idna").decode("ascii").lower()
    except (UnicodeError, ValueError) as exc:
        raise ValueError("invalid HTTPS host or port") from exc
    if not host or host.endswith(".") or len(host) > 253:
        raise ValueError("invalid HTTPS host")
    # Disallow raw IPs and numeric/single-label hostnames; the name must be a
    # public DNS name and certificate validation still applies at connection.
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("IP address URLs are not allowed")
    if "." not in host or host.split(".")[-1].isdigit():
        raise ValueError("a public DNS name is required")
    path = parsed.path or "/"
    return host, path + ("?" + parsed.query if parsed.query else ""), urlunsplit(
        ("https", host, path, parsed.query, ""))


def _public_address(host: str, timeout: float) -> str:
    lookup = _resolver.submit(socket.getaddrinfo, host, 443, type=socket.SOCK_STREAM)
    try:
        answers = lookup.result(timeout=timeout)
    except FutureTimeout as exc:
        lookup.cancel()
        raise ValueError("DNS lookup timed out") from exc
    except socket.gaierror as exc:
        raise ValueError("DNS lookup failed") from exc
    if not answers:
        raise ValueError("DNS returned no addresses")
    addresses = [answer[4][0] for answer in answers]
    if any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ValueError("DNS resolved to a non-public address")
    return addresses[0]


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connect only to the checked IP, while verifying the DNS certificate."""

    def __init__(self, host: str, address: str, timeout: float):
        super().__init__(host, port=443, timeout=timeout, context=ssl.create_default_context())
        self._address = address

    def connect(self) -> None:
        raw = socket.create_connection((self._address, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
            self._active_socket = self.sock
        except BaseException:
            raw.close()
            raise


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title: list[str] = []
        self.hidden = 0
        self.in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript", "template", "svg"}:
            self.hidden += 1
        elif tag == "title":
            self.in_title = True
        elif tag in {"p", "div", "br", "li", "h1", "h2", "h3", "tr", "article", "section"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript", "template", "svg"} and self.hidden:
            self.hidden -= 1
        elif tag == "title":
            self.in_title = False
        elif tag in {"p", "div", "li", "h1", "h2", "h3", "tr"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.hidden:
            return
        if self.in_title:
            self.title.append(data)
        else:
            self.parts.append(data)


def _clean(text: str) -> str:
    return "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())[:MAX_TEXT]


def fetch_page(url: str) -> dict[str, str]:
    """Fetch one public text page, returning the final source URL and text."""
    if not browser_enabled():
        raise ValueError("browser fetch is disabled; set ARC_BROWSER_FETCH_ENABLED=1")
    deadline = time.monotonic() + TOTAL_SECONDS
    for redirect in range(MAX_REDIRECTS + 1):
        host, path, source_url = _target(url)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError("fetch timed out")
        address = _public_address(host, remaining)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError("fetch timed out")
        connection = _PinnedHTTPSConnection(host, address, min(remaining, 5.0))
        try:
            connection.request("GET", path, headers={
                "Host": host, "User-Agent": "ArcPublicTextFetch/1.0",
                "Accept": "text/html, text/plain", "Accept-Encoding": "identity",
                "Connection": "close",
            })
            response = connection.getresponse()
            if response.status in {301, 302, 303, 307, 308}:
                location = response.getheader("Location")
                if not location or redirect == MAX_REDIRECTS:
                    raise ValueError("redirect limit reached or Location missing")
                url = urljoin(source_url, location)
                continue
            if response.status != 200:
                raise ValueError(f"HTTP {response.status}")
            content_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type not in {"text/html", "text/plain"}:
                raise ValueError("only HTML and plain text responses are allowed")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("compressed responses are not supported")
            length = response.getheader("Content-Length")
            if length is not None and int(length) > MAX_BYTES:
                raise ValueError("response is too large")
            chunks: list[bytes] = []
            total = 0
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ValueError("fetch timed out")
                active_socket = getattr(connection, "_active_socket", None)
                if active_socket is not None:
                    active_socket.settimeout(remaining)
                # read1 returns the next available bytes instead of waiting
                # for an entire 8 KiB buffer to fill on a trickling response.
                read = getattr(response, "read1", response.read)
                chunk = read(min(8192, MAX_BYTES + 1 - total))
                total += len(chunk)
                if total > MAX_BYTES:
                    raise ValueError("response is too large")
                if not chunk:
                    break
                chunks.append(chunk)
            document = b"".join(chunks).decode("utf-8", errors="replace")
            if content_type == "text/html":
                parser = _TextParser()
                parser.feed(document)
                title = _clean(" ".join(parser.title))
                body = _clean("".join(parser.parts))
            else:
                title = ""
                body = _clean(html.unescape(document))
            return {"source_url": source_url, "title": title, "text": body}
        finally:
            connection.close()
    raise AssertionError("unreachable redirect state")


def handle_fetch(args: dict) -> str:
    try:
        if not isinstance(args, dict) or not isinstance(args.get("url"), str):
            raise ValueError("url must be a string")
        return json.dumps(fetch_page(args["url"]))
    except (ValueError, OSError, ssl.SSLError, http.client.HTTPException) as exc:
        return json.dumps({"error": str(exc)})
