"""Lay the articles out as an EPUB 3 journal."""

import re
import uuid
import zipfile
from datetime import date, datetime, timezone
from html import escape
from pathlib import Path

from .discover import pretty_date
from .extract import Article, to_jpeg

CSS = """
body { line-height: 1.45; margin: 0; }
p { margin: 0 0 0.7em; }
h1, h2, h3, h4, h5, h6 { line-height: 1.2; text-align: left; hyphens: none;
  -webkit-hyphens: none; page-break-after: avoid; break-after: avoid; }
h1 { font-size: 1.7em; margin: 0 0 0.5em; }
h2 { font-size: 1.3em; margin: 1.6em 0 0.5em; }
h3 { font-size: 1.12em; margin: 1.4em 0 0.4em; }
h4, h5, h6 { font-size: 1em; margin: 1.2em 0 0.3em; }
.opener { margin: 1.5em 0 1.6em; padding-bottom: 1em; border-bottom: 1px solid #888; }
.source { font-size: 0.85em; font-weight: bold; margin-bottom: 0.6em; }
.meta { font-size: 0.85em; margin: 0; }
.reason { font-style: italic; margin: 0 0 0.8em; }
.origin { margin-top: 2em; padding-top: 0.8em; border-top: 1px solid #888; font-size: 0.8em; }
figure { margin: 1.3em 0; padding: 0; text-align: center; page-break-inside: avoid;
  break-inside: avoid; }
img { max-width: 100%; height: auto; }
figcaption { font-size: 0.8em; font-style: italic; margin-top: 0.4em; }
blockquote { margin: 1em 0 1em 0.4em; padding-left: 0.9em; border-left: 3px solid #888; }
pre { font-family: monospace; font-size: 0.72em; line-height: 1.35; white-space: pre-wrap;
  overflow-wrap: break-word; text-align: left; margin: 1em 0; padding: 0.7em;
  border: 1px solid #aaa; }
code { font-family: monospace; font-size: 0.88em; }
table { border-collapse: collapse; width: 100%; font-size: 0.8em; margin: 1.2em 0; }
th, td { border-bottom: 1px solid #aaa; padding: 0.35em 0.5em; text-align: left;
  vertical-align: top; }
.contents li { margin-bottom: 1.2em; }
.contents a { font-weight: bold; text-decoration: none; color: inherit; }
.contents p { margin: 0.2em 0 0; }
.cover { text-align: center; margin: 0; }
"""


def xhtml(title: str, body: str, language: str) -> str:
    # EPUB allows only XML's own named entities, so none are used here.
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
        f'lang="{language}" xml:lang="{language}"><head><title>{escape(title)}</title>'
        '<link rel="stylesheet" type="text/css" href="style.css"/></head>'
        f"<body>{body}</body></html>"
    )


def minutes(article: Article) -> str:
    return f"{max(1, round(article.words / 230))} min read"


def cover_html(title: str, day: date, articles: list[Article]) -> str:
    rows = "".join(
        f"<li><b>{escape(a.title)}</b><span>{escape(a.source)}</span></li>" for a in articles[:5])
    return f"""<!doctype html><meta charset="utf-8"><style>
      * {{ box-sizing: border-box; margin: 0 }}
      body {{ width: 1200px; height: 1800px; background: #fff; color: #000; padding: 110px 95px;
        font-family: Georgia, "Liberation Serif", "DejaVu Serif", serif;
        display: flex; flex-direction: column }}
      h1 {{ font-size: 150px; line-height: .98; letter-spacing: -3px; font-weight: 700 }}
      time {{ font-size: 46px; margin-top: 44px; padding-top: 30px; border-top: 10px solid #000 }}
      ul {{ list-style: none; padding: 0; margin-top: auto }}
      li {{ padding: 30px 0; border-top: 2px solid #000 }}
      b {{ display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
        overflow: hidden; font-size: 48px; line-height: 1.15 }}
      span {{ display: block; font-size: 34px; margin-top: 10px }}
    </style><h1>{escape(title)}</h1><time>{day:%A}, {pretty_date(day.isoformat())}</time>
    <ul>{rows}</ul>"""


def draw_cover(page, title: str, day: date, articles: list[Article]) -> bytes:
    page.set_viewport_size({"width": 1200, "height": 1800})
    page.set_content(cover_html(title, day, articles))
    return to_jpeg(page.screenshot(), quality=88)


def build(path: Path, settings: dict, day: date, articles: list[Article], cover: bytes,
          image_quality: int | None = None) -> None:
    language = settings["language"]
    title = f"{settings['title']}, {pretty_date(day.isoformat())}"
    book_id = uuid.uuid5(uuid.NAMESPACE_URL, title + "".join(a.url for a in articles))
    files: dict[str, bytes | str] = {"style.css": CSS, "cover.jpg": cover}
    manifest = [
        '<item id="css" href="style.css" media-type="text/css"/>',
        '<item id="cover-image" href="cover.jpg" media-type="image/jpeg" properties="cover-image"/>',
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
    ]
    spine, contents, points = ['<itemref idref="nav"/>'], [], []

    for number, article in enumerate(articles, 1):
        name = f"article{number}.xhtml"
        html = article.html
        for image, data in article.images.items():
            target = f"images/{number}-{image}"
            html = html.replace(f'src="{image}"', f'src="{target}"')
            files[target] = to_jpeg(data, image_quality) if image_quality else data
            manifest.append(f'<item id="img{number}-{image[:-4]}" href="{target}" media-type="image/jpeg"/>')
        meta = ", ".join(filter(None, [article.byline, pretty_date(article.published), minutes(article)]))
        reason = f'<p class="reason">{escape(article.reason)}</p>' if article.reason else ""
        files[name] = xhtml(article.title, (
            f'<div class="opener"><p class="source">{escape(article.source)}</p>'
            f"<h1>{escape(article.title)}</h1>{reason}"
            f'<p class="meta">{escape(meta)}</p></div>{html}'
            f'<p class="origin">Originally published at <a href="{escape(article.url)}">'
            f"{escape(re.sub('^https?://(www[.])?', '', article.url))}</a></p>"), language)
        manifest.append(f'<item id="a{number}" href="{name}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="a{number}"/>')
        contents.append(f'<li><a href="{name}">{escape(article.title)}</a></li>')
        points.append(
            f'<navPoint id="n{number}" playOrder="{number}"><navLabel><text>{escape(article.title)}'
            f'</text></navLabel><content src="{name}"/></navPoint>')

    # The navigation list may hold only links, so details go in a list of their own.
    details = "".join(
        f'<li><a href="article{n}.xhtml">{escape(a.title)}</a>'
        f"<p>{escape(a.source)}, {minutes(a)}</p>"
        + (f"<p><em>{escape(a.reason)}</em></p>" if a.reason else "") + "</li>"
        for n, a in enumerate(articles, 1))
    files["nav.xhtml"] = xhtml(title, (
        f'<h1>In this issue</h1><ol class="contents">{details}</ol>'
        f'<nav epub:type="toc" id="toc" hidden="hidden"><ol>{"".join(contents)}</ol></nav>'), language)
    files["toc.ncx"] = (
        '<?xml version="1.0" encoding="utf-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" '
        f'version="2005-1"><head><meta name="dtb:uid" content="urn:uuid:{book_id}"/></head>'
        f"<docTitle><text>{escape(title)}</text></docTitle><navMap>{''.join(points)}</navMap></ncx>")
    files["content.opf"] = (
        '<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" '
        'version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="id">urn:uuid:{book_id}</dc:identifier><dc:title>{escape(title)}</dc:title>'
        f"<dc:language>{language}</dc:language><dc:creator>{escape(settings['title'])}</dc:creator>"
        f"<dc:date>{day.isoformat()}</dc:date>"
        f'<meta property="dcterms:modified">{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}</meta>'
        '<meta name="cover" content="cover-image"/></metadata>'
        f'<manifest>{"".join(manifest)}</manifest><spine toc="ncx">{"".join(spine)}</spine></package>')

    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as book:
        book.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        book.writestr("META-INF/container.xml", (
            '<?xml version="1.0"?><container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile '
            'full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>"))
        for name, data in files.items():
            book.writestr(f"OEBPS/{name}", data)
