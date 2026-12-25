"""Build today's journal and send it to the Kindle.

    python -m journal            build and send
    python -m journal --dry-run  build only; nothing is sent or recorded
"""

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

from . import discover, epub, pick, send
from .extract import extract

ROOT = Path(__file__).resolve().parent.parent
LIBRARY = ROOT / "data" / "library.json"
# Gmail accepts 25 MB after encoding, which adds about a third.
MAX_BYTES = 17_000_000


def launch(playwright):
    path = os.environ.get("CHROME_PATH")
    return playwright.chromium.launch(**({"executable_path": path} if path else {"channel": "chrome"}))


def open_page(browser):
    return browser.new_page(
        viewport={"width": 1100, "height": 1400}, device_scale_factor=1.5,
        user_agent=discover.HEADERS["User-Agent"])


def outline(article) -> None:
    """Print enough of an article to see whether it was read properly."""
    soup = BeautifulSoup(article.html, "html.parser")
    text = " ".join(soup.get_text(" ").split())
    print(f"  {article.title}\n    starts: {text[:160]}\n    ends: {text[-160:]}")
    for heading in soup.find_all(["h2", "h3"]):
        print(f"    {heading.name} {' '.join(heading.get_text().split())[:80]}")


def collect(browser, ranked: list[dict], settings: dict, library: dict) -> list:
    articles, words = [], 0
    for entry in ranked:
        if len(articles) == settings["articles"]:
            break
        if articles and words + entry["words"] > settings["max_words"]:
            continue
        page = open_page(browser)
        try:
            article = extract(page, entry)
            if article.words < settings["min_words"]:
                raise RuntimeError(f"only {article.words} words extracted")
        except Exception as error:
            reason = str(error).splitlines()[0]
            print(f"::warning::Skipped {entry['url']}: {reason}")
            # Retried on two later days before being given up on.
            tries = library[entry["url"]].get("tries", 0) + 1
            library[entry["url"]]["tries"] = tries
            if tries >= 3:
                library[entry["url"]]["failed"] = True
            continue
        finally:
            page.close()
        print(f"  {article.source}: {article.title} ({article.words} words, {len(article.images)} images)")
        articles.append(article)
        words += article.words
    return articles


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="build only; send and record nothing")
    parser.add_argument("--articles", type=int, help="articles to include, whatever their length")
    parser.add_argument("--once-a-day", action="store_true", help="stop if today's issue was sent")
    options = parser.parse_args()
    dry_run = options.dry_run

    if not dry_run and (missing := send.missing_settings()):
        print(f"::error::Missing settings: {', '.join(missing)}. See the README.")
        return 1

    config = yaml.safe_load((ROOT / "sources.yml").read_text())
    settings, sources = config["journal"], config["sources"]
    if options.articles:
        settings |= {"articles": options.articles, "max_words": 10**9}
    today = datetime.now(ZoneInfo(settings["timezone"])).date()

    library = discover.load_library(LIBRARY)
    if options.once_a_day and discover.sent_on(library, today):
        print("Today's issue was already sent")
        return 0
    with sync_playwright() as playwright:
        browser = launch(playwright)
        for problem in discover.update(library, sources, today, open_page(browser)):
            print(f"::warning::{problem}")
        found = discover.candidates(library, settings, {s["name"] for s in sources}, today)
        print(f"{len(found)} unsent articles to choose from")
        ranked = pick.rank(found, settings)
        articles = collect(browser, ranked, settings, library)
        if articles:
            cover = epub.draw_cover(browser.new_page(), settings["title"], today, articles)
        browser.close()

    if articles:
        path = ROOT / "out" / f"{settings['title']} {today.isoformat()}.epub"
        for quality in (None, 60, 35):
            epub.build(path, settings, today, articles, cover, quality)
            if path.stat().st_size <= MAX_BYTES:
                break
        else:
            print("::error::The journal is too large to email. Lower `articles` in sources.yml.")
            return 1
        print(f"Built {len(articles)} articles, {path.stat().st_size / 1e6:.1f} MB")

    if dry_run:
        for article in articles:
            outline(article)
        return 0 if articles else 1
    if articles:
        send.send(path)
        print("Sent to the Kindle address")
        for article in articles:
            library[article.url]["sent"] = today.isoformat()
    discover.save_library(LIBRARY, library)
    if not articles:
        print("::error::No articles could be built today.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
