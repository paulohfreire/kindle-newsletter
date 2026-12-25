"""Find posts on the configured blogs and remember what is known about them."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit

import feedparser
import requests
import trafilatura
from bs4 import BeautifulSoup

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; kindle-journal/1.0)"}
LINKS_PER_SOURCE = 15


def load_library(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def save_library(path: Path, library: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(library, indent=1, sort_keys=True, ensure_ascii=False) + "\n")


def sent_on(library: dict, day: date) -> bool:
    return any(entry.get("sent") == day.isoformat() for entry in library.values())


def get(url: str) -> requests.Response:
    response = requests.get(url, headers=HEADERS, timeout=30)
    response.raise_for_status()
    return response


def clean_url(url: str) -> str:
    return urldefrag(url)[0].split("?")[0].rstrip("/")


def feed_links(source: dict) -> list[str]:
    entries = feedparser.parse(get(source["feed"]).content).entries
    wanted = source.get("category")
    if wanted:
        entries = [e for e in entries if wanted in [t.get("term") for t in e.get("tags", [])]]
    return [clean_url(e.link) for e in entries if e.get("link")]


def page_links(source: dict, page=None) -> list[str]:
    """Article links on a blog index, read plainly or, given a page, in the browser."""
    if page:
        page.goto(source["page"], wait_until="load", timeout=60_000)
        page.wait_for_timeout(3000)
        base, html = page.url, page.content()
    else:
        response = get(source["page"])
        # Relative links resolve against the address reached after redirects.
        base, html = response.url, response.content
    host = urlsplit(base).netloc.removeprefix("www.")
    index = clean_url(base)
    links = []
    for a in BeautifulSoup(html, "lxml").select("a[href]"):
        url = clean_url(urljoin(base, a["href"]))
        parts = urlsplit(url)
        if parts.netloc.removeprefix("www.") == host and url != index and re.fullmatch(source["links"], parts.path):
            links.append(url)
    return links


def describe(url: str) -> dict:
    html = get(url).text
    meta = trafilatura.extract_metadata(html, default_url=url)
    text = trafilatura.extract(html, include_comments=False) or ""
    return {
        "title": (meta and meta.title) or "",
        "date": (meta and meta.date) or "",
        "summary": ((meta and meta.description) or "")[:400],
        "words": len(text.split()),
    }


def update(library: dict, sources: list[dict], today: date, page=None) -> list[str]:
    """Add unseen posts to the library. Returns a line for each problem."""
    problems = []
    for source in sources:
        name = source["name"]
        try:
            links = feed_links(source) if "feed" in source else page_links(source)
            if not links and page and "page" in source:
                links = page_links(source, page)  # the index may be drawn by scripts
        except Exception as error:
            problems.append(f"{name}: could not read the blog ({error})")
            continue
        links = list(dict.fromkeys(links))[:LINKS_PER_SOURCE]
        if not links:
            problems.append(f"{name}: no article links found")
            if page and "page" in source:
                hrefs = [a.get("href", "") for a in BeautifulSoup(page.content(), "lxml").select("a")]
                print(f"{name}: page {page.url} titled {page.title()!r} links to {hrefs[:40]}")
        failed = []
        new = [url for url in links if url not in library]
        with ThreadPoolExecutor(4) as pool:
            jobs = {url: pool.submit(describe, url) for url in new}
        for url, job in jobs.items():
            if job.exception():
                failed.append(job.exception())
            else:
                library[url] = job.result() | {"source": name, "seen": today.isoformat()}
        if failed:
            problems.append(f"{name}: {len(failed)} posts could not be read ({failed[0]})")
        print(f"{name}: {len(links)} links, {len(failed)} failed")
    return problems


def candidates(library: dict, settings: dict, names: set[str], today: date) -> list[dict]:
    """Unsent posts that qualify for an issue, newest first."""
    oldest = (today - timedelta(days=settings["max_age_days"])).isoformat()
    found = []
    for url, entry in library.items():
        published = entry["date"] or entry["seen"]
        if (
            entry["source"] in names
            and not entry.get("sent")
            and not entry.get("failed")
            and entry["title"]
            and entry["words"] >= settings["min_words"]
            and published >= oldest
        ):
            found.append(entry | {"url": url, "published": published})
    return sorted(found, key=lambda e: e["published"], reverse=True)


def pretty_date(iso: str) -> str:
    day = datetime.fromisoformat(iso)
    return f"{day.day} {day:%B %Y}"
