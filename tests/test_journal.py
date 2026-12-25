"""Runs the real pipeline against a small blog served from this machine."""

import http.server
import io
import threading
import zipfile
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from epubcheck import EpubCheck
from PIL import Image
from playwright.sync_api import sync_playwright

from journal import discover, epub, pick, send
from journal import __main__ as main_module
from journal.__main__ import launch
from journal.extract import extract

TODAY = date(2026, 1, 15)
SETTINGS = {
    "title": "Test Journal", "language": "en", "articles": 2, "min_words": 100,
    "max_words": 9000, "max_age_days": 60, "interests": "engineering",
}
PROSE = "<p>" + "Real sentences about building systems &amp; agents. " * 20 + "</p>"
ARTICLE = f"""<!doctype html><html><head><title>Scaling &amp; agents | Blog</title>
<meta property="og:title" content="Scaling &amp; agents"><meta name="author" content="Ada Example">
<meta property="article:published_time" content="2026-01-10T00:00:00Z">
<style>.gone{{display:none}} .banner{{position:fixed;bottom:0}}</style></head><body>
<nav><a href="/blog">Site menu</a></nav><div class="banner"><p>Accept cookies</p></div>
<main><article><p>Blog</p><p>By Ada</p><h1>Scaling &amp; agents, in full</h1><p>10 Jan</p>{PROSE}
<div><span>Loose <b>div</b> text</span></div><dl><dt>Term</dt><dd>Meaning</dd></dl>
<p><span><figure><figcaption>Early caption</figcaption><img src="/photo.png"></figure></span></p>
<div><img src="/photo.png"><figcaption>Stray caption</figcaption></div><ul><p>Odd item</p><li>Item</li></ul>
<p class="gone">Hidden words</p>
<h2>Design<a href="#design">#</a></h2>{PROSE}
<figure><img src="/photo.png" alt="A photo"><figcaption>Photo caption</figcaption></figure>
<svg width="16" height="16"><circle r="8"/></svg>
<div><svg width="400" height="200" aria-label="Chart"><rect width="400" height="200" fill="teal"/></svg></div>
<pre><code><span class="line">def f():</span><span class="line">    return 1 &lt; 2</span></code></pre>
<a href="/blog/other"><div><h3>Linked block</h3><p>inside</p></div></a>
<table><tr><th>Model</th><td>42</td></tr></table>{PROSE}{PROSE}
<h2>Related posts</h2><p>Another post teaser</p></article></main>
<footer><p>Footer words</p></footer></body></html>"""


class Blog(http.server.BaseHTTPRequestHandler):
    blocks_browsers = False

    def do_GET(self):
        body, kind = b"", "text/html; charset=utf-8"
        if self.path == "/blog":
            body = b'<a href="/blog/one?ref=x">1</a><a href="/blog/one#c">1</a><a href="/about">no</a>'
        elif self.path == "/blog/one":
            body = ARTICLE.encode()
        elif self.path == "/photo.png":
            out = io.BytesIO()
            Image.new("RGBA", (600, 300), (200, 30, 30, 128)).save(out, "PNG")
            body, kind = out.getvalue(), "image/png"
        if self.path == "/blog/one" and "sec-fetch-mode" in self.headers and self.blocks_browsers:
            body = b"Access denied"
            self.send_response(403)
        else:
            self.send_response(200 if body else 404)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Blog)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_blog_to_valid_epub(site, tmp_path):
    library = {}
    source = {"name": "Blog", "page": f"{site}/blog", "links": r"/blog/[\w-]+"}
    assert discover.update(library, [source], TODAY) == []
    assert list(library) == [f"{site}/blog/one"]
    [entry] = discover.candidates(library, SETTINGS, {"Blog"}, TODAY)
    assert entry["title"] == "Scaling & agents"
    assert entry["published"] == "2026-01-10"

    with sync_playwright() as playwright:
        browser = launch(playwright)
        article = extract(browser.new_page(), entry | {"reason": "Learn <things> & more."})
        cover = epub.draw_cover(browser.new_page(), "Test Journal", TODAY, [article])
        browser.close()

    assert len(article.images) == 2  # the photo and the chart, not the small icon
    for text in ("Photo caption", "<h2>Design</h2>", "Loose", "Linked block", "42",
                 "def f():\n    return 1 &lt; 2", "Meaning", "Early caption", "Stray caption",
                 "Odd item"):
        assert text in article.html
    for text in ("Site menu", "By Ada", "10 Jan", "in full", "Accept cookies", "Hidden words", "Footer words",
                 "Related posts", "teaser", "<h1"):
        assert text not in article.html

    path = tmp_path / "journal.epub"
    epub.build(path, SETTINGS, TODAY, [article], cover)
    result = EpubCheck(str(path))
    assert result.valid, result.messages
    assert zipfile.ZipFile(path).namelist()[0] == "mimetype"


def test_page_that_refuses_browsers_is_still_read(site, monkeypatch):
    monkeypatch.setattr(Blog, "blocks_browsers", True)
    entry = {"url": f"{site}/blog/one", "title": "T", "source": "Blog", "published": "2026-01-10"}
    with sync_playwright() as playwright:
        browser = launch(playwright)
        article = extract(browser.new_page(), entry)
        browser.close()
    assert article.words > 100 and len(article.images) >= 2


def test_unreachable_blog_is_reported_not_fatal(site):
    problems = discover.update({}, [{"name": "Gone", "feed": f"{site}/nope"}], TODAY)
    assert len(problems) == 1 and problems[0].startswith("Gone:")


def test_candidates_leave_out_sent_short_and_old():
    good = {"title": "T", "source": "A", "date": "2026-01-01", "seen": "2026-01-01", "words": 900}
    library = {
        "ok": good, "sent": good | {"sent": "2026-01-02"}, "short": good | {"words": 5},
        "old": good | {"date": "2025-01-01"}, "removed": good | {"source": "B"},
    }
    assert [c["url"] for c in discover.candidates(library, SETTINGS, {"A"}, TODAY)] == ["ok"]


def test_scheduled_run_stops_after_the_day_is_sent(monkeypatch, tmp_path):
    today = datetime.now(ZoneInfo("America/Sao_Paulo")).date().isoformat()
    path = tmp_path / "library.json"
    discover.save_library(path, {"u": {"sent": today}})
    monkeypatch.setattr(main_module, "LIBRARY", path)
    monkeypatch.setattr(main_module, "sync_playwright", lambda: pytest.fail("built a second issue"))
    monkeypatch.setattr("sys.argv", ["journal", "--once-a-day"])
    for name in send.SETTINGS:
        monkeypatch.setenv(name, "x")
    assert main_module.main() == 0
    assert not discover.sent_on({"u": {"sent": "2020-01-01"}, "v": {}}, TODAY)


def test_ranking_without_a_key_alternates_blogs(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    found = [{"source": s, "url": u} for s, u in (("A", "1"), ("A", "2"), ("B", "3"))]
    assert [c["url"] for c in pick.rank(found, SETTINGS)] == ["1", "3", "2"]


def test_email_carries_the_epub(tmp_path):
    path = tmp_path / "Journal 2026-01-15.epub"
    path.write_bytes(b"book")
    message = send.compose(path, "me@example.com", "me@kindle.example")
    [attachment] = message.iter_attachments()
    assert attachment.get_filename() == path.name
    assert attachment.get_content_type() == "application/epub+zip"
