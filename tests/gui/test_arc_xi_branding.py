"""Exercise the real Arc root HTML and static mount without app startup."""
from html.parser import HTMLParser
from pathlib import Path
import unittest
from xml.etree import ElementTree

from fastapi.testclient import TestClient

from app.server import app

URL = "/static/arc-xi-mark.svg"
SVG = "{http://www.w3.org/2000/svg}"


class BrandingParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.icons = []
        self.images = {}
        self.title_present = False

    def handle_starttag(self, tag, pairs):
        attrs = dict(pairs)
        if tag == "link" and attrs.get("rel") == "icon":
            self.icons.append(attrs.get("href"))
        if tag == "img" and attrs.get("src") == URL:
            self.images[attrs["class"]] = attrs
        if attrs.get("id") == "chat-title":
            self.title_present = True


class BrandingTest(unittest.TestCase):
    def test_root_uses_local_xi_logo_and_leaves_favicon_unchanged(self):
        # No context manager: exercise routing without running app lifespan
        # or contacting a model, hardware or external service.
        with_no_lifespan = TestClient(app)
        try:
            page = with_no_lifespan.get("/")
            self.assertEqual(page.status_code, 200)
            doc = BrandingParser()
            doc.feed(page.text)
            self.assertNotIn(URL, doc.icons)
            self.assertTrue(doc.title_present)
            self.assertEqual(
                {name: (values["width"], values["height"], values["alt"])
                 for name, values in doc.images.items()},
                {"arc-logo": ("28", "28", ""),
                 "mobile-brand-mark": ("24", "24", ""),
                 "big-logo": ("56", "56", "")},
            )
            self.assertNotIn('class="big-logo">A', page.text)
            self.assertNotIn('class="arc-logo">A', page.text)
        finally:
            with_no_lifespan.close()

    def test_mark_is_served_as_self_contained_svg(self):
        client = TestClient(app)
        try:
            asset = client.get(URL)
            self.assertEqual(asset.status_code, 200)
            self.assertEqual(asset.headers["content-type"].split(";")[0], "image/svg+xml")
            self.assertEqual(asset.content, Path("app" + URL).read_bytes())
            mark = ElementTree.fromstring(asset.content)
            self.assertEqual(mark.find(SVG + "title").text, "Arc X·I")
            self.assertEqual(mark.attrib["viewBox"], "0 0 64 64")
            self.assertEqual(len(mark.findall(SVG + "path")), 2)
            self.assertEqual(mark.find(SVG + "circle").attrib["cx"], "32")
            self.assertEqual(mark.find(SVG + "circle").attrib["cy"], "32")
            self.assertLessEqual(
                {node.tag.removeprefix(SVG) for node in mark.iter()},
                {"svg", "title", "desc", "defs", "linearGradient", "stop", "rect", "path", "circle"},
            )
            for node in mark.iter():
                self.assertFalse(any(attr.lower().startswith("on") or "href" in attr
                                     for attr in node.attrib))
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
