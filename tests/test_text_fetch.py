import json
import time
import unittest
from unittest.mock import patch

from core import text_fetch as browser


class FakeResponse:
    def __init__(self, status=200, headers=None, body=b"<title>Example</title><p>Hello world</p>"):
        self.status = status
        self.headers = headers or {"Content-Type": "text/html"}
        self.body = body
        self.position = 0

    def getheader(self, name, default=None):
        return self.headers.get(name, default)

    def read(self, amount):
        part = self.body[self.position:self.position + amount]
        self.position += len(part)
        return part


class FakeConnection:
    responses = []
    visits = []

    def __init__(self, host, address, timeout):
        self.host, self.address = host, address
        self.visits.append((host, address))

    def request(self, method, path, headers):
        assert method == "GET"
        assert "Authorization" not in headers and "Cookie" not in headers

    def getresponse(self):
        return self.responses.pop(0)

    def close(self):
        pass


class BrowserTest(unittest.TestCase):
    def setUp(self):
        FakeConnection.responses = []
        FakeConnection.visits = []
        self.enabled = patch.dict("os.environ", {"ARC_BROWSER_FETCH_ENABLED": "1"})
        self.enabled.start()
        self.addCleanup(self.enabled.stop)

    def test_disabled_even_when_called_directly(self):
        with patch.dict("os.environ", {"ARC_BROWSER_FETCH_ENABLED": "0"}):
            with patch.object(browser, "_PinnedHTTPSConnection", side_effect=AssertionError("network")):
                result = json.loads(browser.handle_fetch({"url": "https://example.com"}))
        self.assertIn("disabled", result["error"])

    def test_rejects_private_dns_answer_and_bad_urls(self):
        for url in ["http://example.com", "https://user:pass@example.com",
                    "https://127.0.0.1", "https://example.com:8443"]:
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    browser.fetch_page(url)
        with patch.object(browser.socket, "getaddrinfo", return_value=[
            (2, 1, 6, "", ("93.184.215.14", 443)),
            (2, 1, 6, "", ("10.0.0.5", 443)),
        ]):
            with self.assertRaisesRegex(ValueError, "non-public"):
                browser.fetch_page("https://example.com")

    def test_fetch_extracts_text_and_pins_resolved_ip(self):
        FakeConnection.responses = [FakeResponse(body=(
            b"<title>Public page</title><script>secret()</script><p>Hello <b>world</b></p>"))]
        with patch.object(browser.socket, "getaddrinfo", return_value=[
            (2, 1, 6, "", ("93.184.215.14", 443))
        ]), patch.object(browser, "_PinnedHTTPSConnection", FakeConnection):
            result = browser.fetch_page("https://example.com/docs#fragment")
        self.assertEqual(result["source_url"], "https://example.com/docs")
        self.assertEqual(result["title"], "Public page")
        self.assertIn("Hello world", result["text"])
        self.assertNotIn("secret", result["text"])
        self.assertEqual(FakeConnection.visits, [("example.com", "93.184.215.14")])

    def test_connection_uses_checked_ip_and_dns_name_for_tls(self):
        class Context:
            verify_mode = 2
            check_hostname = True
            def wrap_socket(self, raw, *, server_hostname):
                self.name = server_hostname
                return raw

        class Raw:
            def close(self):
                pass

        context = Context()
        with patch.object(browser.ssl, "create_default_context", return_value=context), patch.object(
            browser.socket, "create_connection", return_value=Raw()
        ) as connect:
            connection = browser._PinnedHTTPSConnection("example.com", "93.184.215.14", 2)
            connection.connect()
        self.assertEqual(connect.call_args.args[0], ("93.184.215.14", 443))
        self.assertEqual(context.name, "example.com")

    def test_redirect_rechecks_destination_dns(self):
        FakeConnection.responses = [FakeResponse(status=302, headers={"Location": "https://internal.example/private"})]
        def lookup(host, *args, **kwargs):
            address = "93.184.215.14" if host == "example.com" else "192.168.1.2"
            return [(2, 1, 6, "", (address, 443))]
        with patch.object(browser.socket, "getaddrinfo", side_effect=lookup), patch.object(
                browser, "_PinnedHTTPSConnection", FakeConnection):
            with self.assertRaisesRegex(ValueError, "non-public"):
                browser.fetch_page("https://example.com")
        self.assertEqual(len(FakeConnection.visits), 1)

    def test_dns_lookup_obeys_total_deadline(self):
        def slow_lookup(*args, **kwargs):
            time.sleep(0.2)
            return [(2, 1, 6, "", ("93.184.215.14", 443))]
        started = time.monotonic()
        with patch.object(browser.socket, "getaddrinfo", side_effect=slow_lookup), patch.object(
                browser, "TOTAL_SECONDS", 0.03):
            with self.assertRaisesRegex(ValueError, "DNS lookup timed out"):
                browser.fetch_page("https://example.com")
        self.assertLess(time.monotonic() - started, 0.15)

    def test_rejects_large_and_nontext_responses(self):
        for response in [FakeResponse(headers={"Content-Type": "image/png"}),
                         FakeResponse(headers={"Content-Type": "text/plain"},
                                      body=b"a" * (browser.MAX_BYTES + 1))]:
            FakeConnection.responses = [response]
            with patch.object(browser, "_public_address", return_value="93.184.215.14"), patch.object(
                    browser, "_PinnedHTTPSConnection", FakeConnection):
                with self.assertRaises(ValueError):
                    browser.fetch_page("https://example.com")


if __name__ == "__main__":
    unittest.main()
