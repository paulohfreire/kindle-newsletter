"""Turn an article page into clean XHTML plus its images, using a real browser.

A browser is needed because many of these blogs load images late and draw their
charts with SVG or canvas. Those are captured as pictures.
"""

import io
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from PIL import Image

MAX_IMAGE = (1400, 1800)
DROP = (
    "script style noscript template nav footer form button input select textarea "
    "iframe object dialog aside link meta"
).split()
KEEP = {
    "p": (), "h2": (), "h3": (), "h4": (), "h5": (), "h6": (), "ul": (), "ol": ("start",),
    "li": (), "blockquote": (), "pre": (), "code": (), "em": (), "strong": (), "i": (),
    "b": (), "sub": (), "sup": (), "br": (), "hr": (), "a": ("href",), "figure": (),
    "figcaption": (), "img": ("src", "alt"), "table": (), "thead": (), "tbody": (),
    "tr": (), "th": ("colspan", "rowspan"), "td": ("colspan", "rowspan"),
    "dl": (), "dt": (), "dd": (),
}
BLOCKS = {
    "p", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "blockquote", "pre", "figure",
    "table", "hr", "dl", "div",
}
# Text that marks the end of an article when it is a heading.
ENDINGS = re.compile(
    r"(related (posts|articles|content|reading)|read (more|next)|more (posts|articles|from .*)|"
    r"keep reading|(subscribe|sign up)\b.*|share this.*|recent posts|you might also like|"
    r"get the .* newsletter|want to learn more\??)", re.I)

PREPARE = r"""
() => {
  const visible = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none'; };
  document.querySelectorAll('body *').forEach(e => {
    const s = getComputedStyle(e);
    if (s.position === 'fixed' || s.position === 'sticky') {
      // A sticky article header is content; an overlay is not.
      if (s.position === 'fixed' || e.innerText?.length < 400) e.setAttribute('data-j-drop', '');
    } else if (s.display === 'none' && !e.closest('math, .katex, picture, head')) {
      e.setAttribute('data-j-drop', '');
    }
  });
  document.querySelectorAll('[data-j-drop]').forEach(e => { if (e.isConnected) e.remove(); });
  let shots = 0;
  document.querySelectorAll('img, svg, canvas').forEach(e => {
    if (e.parentElement?.closest('svg')) return;
    const r = e.getBoundingClientRect();
    if (!visible(e) || r.width < 120 || r.height < 60) { e.setAttribute('data-j-small', ''); return; }
    const src = e.currentSrc || '';
    if (e.tagName !== 'IMG' || /\.svg(\?|$)|^data:image\/svg/i.test(src))
      e.setAttribute('data-j-shot', String(shots++));
    else e.setAttribute('data-j-src', src);
  });
  return shots;
}
"""


@dataclass
class Article:
    title: str
    source: str
    url: str
    published: str
    reason: str = ""
    byline: str = ""
    html: str = ""
    words: int = 0
    images: dict[str, bytes] = field(default_factory=dict)


def to_jpeg(data: bytes, quality: int = 82) -> bytes:
    image = Image.open(io.BytesIO(data))
    image.load()
    image.thumbnail(MAX_IMAGE)
    image = image.convert("RGBA")
    flat = Image.new("RGB", image.size, "white")
    flat.paste(image, mask=image.getchannel("A"))
    out = io.BytesIO()
    flat.save(out, "JPEG", quality=quality, optimize=True)
    return out.getvalue()


def find_body(soup: BeautifulSoup) -> Tag:
    """The smallest element that still holds most of the page's running text."""
    def weight(tag: Tag) -> int:
        return sum(len(p.get_text(" ", strip=True)) for p in tag.find_all(["p", "li", "pre"]))

    best = soup.body or soup
    total = weight(best)
    while total:
        child = max(best.find_all(True, recursive=False), key=weight, default=None)
        if child is None or child.name in ("p", "li", "pre", "ul", "ol") or weight(child) < 0.8 * total:
            break
        best = child
    return best


def same_text(a: str, b: str) -> bool:
    return re.sub(r"\W+", "", a).lower() == re.sub(r"\W+", "", b).lower()


def sanitize(html: str, title: str, url: str) -> tuple[str, int]:
    """Reduce an article page to simple XHTML that a Kindle can lay out."""
    soup = BeautifulSoup(html, "lxml")
    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for tag in soup.select(", ".join(DROP) + ", [data-j-small], .sr-only, [role=navigation]"):
        tag.decompose()

    for formula in soup.select(".katex, mjx-container"):
        tex = formula.select_one("annotation")
        formula.replace_with(tex.get_text() if tex else formula.get_text(" "))

    body = find_body(soup)
    for heading in body.find_all(["h1", "h2", "h3", "h4"]):
        if same_text(heading.get_text(), title):
            heading.decompose()
        elif heading.name == "h1":
            heading.name = "h2"

    # Drop everything after a "Related posts" style heading in the last part.
    headings = body.find_all(["h2", "h3", "h4"])
    for heading in headings:
        if ENDINGS.fullmatch(heading.get_text(" ", strip=True)):
            after = sum(len(p.get_text()) for p in heading.find_all_next("p"))
            if after < 0.25 * len(body.get_text()):
                for node in list(heading.find_all_next(True)):
                    if body in node.parents:
                        node.extract()
                heading.extract()
                break

    for pre in body.find_all("pre"):
        # Each line is often its own element, sometimes with no newline between.
        lines = pre.select("[data-line], .line")
        text = pre.get_text()
        if len(lines) > 1 and text.count("\n") < len(lines) - 1:
            text = "\n".join(line.get_text().rstrip("\n") for line in lines)
        pre.clear()
        pre.string = text.strip("\n")

    for tag in list(body.find_all(True)):
        if tag.parent is None:
            continue
        shot, src = tag.get("data-j-shot"), tag.get("data-j-src")
        if shot is not None or (tag.name == "img" and src):
            image = soup.new_tag("img", src=f"shot:{shot}" if shot is not None else urljoin(url, src))
            image["alt"] = tag.get("alt") or tag.get("aria-label") or "Illustration"
            tag.replace_with(image)
        elif tag.name == "img":
            tag.decompose()
        elif tag.name in KEEP:
            tag.attrs = {k: v for k, v in tag.attrs.items() if k in KEEP[tag.name]}
            if tag.name == "a":
                target = urljoin(url, tag.get("href") or "")
                if target.startswith(("http://", "https://")) and not (tag.get("href") or "").startswith("#"):
                    tag["href"] = target
                else:
                    tag.unwrap()
        elif tag.find(list(BLOCKS)) or tag.name not in ("div", "section", "header"):
            tag.unwrap()
        else:
            # A plain div around text acts as a paragraph.
            inside = tag.find_parent(["p", "li", "td", "th", "figure", "figcaption", "pre", "dd", "dt"])
            if inside:
                tag.unwrap()
            else:
                tag.name, tag.attrs = "p", {}

    for tag in reversed(body.find_all(True)):
        if tag.name not in ("img", "br", "hr", "td", "th") and not tag.get_text(strip=True) and not tag.find("img"):
            tag.decompose()

    # XHTML does not allow blocks inside these.
    for tag in body.select("p > figure, p > p, p > ul, p > ol, p > pre, p > table, p > blockquote, p > hr"):
        if tag.parent and tag.parent.name == "p":
            tag.parent.unwrap()
    for tag in body.select("h2 p, h3 p, h4 p, h5 p, h6 p, a p, a figure, a h2, a h3, a h4, em p, strong p"):
        if tag.name:
            tag.unwrap()

    # Loose text and inline runs directly in the article become paragraphs.
    run: list = []
    for node in [*body.contents, None]:
        is_block = isinstance(node, Tag) and node.name in BLOCKS
        if node is not None and not is_block:
            run.append(node)
            continue
        if any(str(n).strip() for n in run):
            paragraph = soup.new_tag("p")
            run[0].insert_before(paragraph)
            for item in run:
                paragraph.append(item.extract())
        run = []

    markup = "".join(
        str(n) if isinstance(n, Tag) else (NavigableString(n).output_ready() if str(n).strip() else "")
        for n in body.contents
    )
    return markup, len(body.get_text(" ").split())


def extract(page, entry: dict) -> Article:
    """Read one article with a Playwright page."""
    url = entry["url"]
    response = page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    if response is None or not response.ok:
        raise RuntimeError(f"HTTP {response.status if response else 'no response'}")
    # Scroll through the page so that late images and charts load.
    page.evaluate("""async () => {
      for (let y = 0; y < Math.min(document.body.scrollHeight, 60000); y += 700) {
        scrollTo(0, y); await new Promise(r => setTimeout(r, 80)); }
      scrollTo(0, 0); }""")
    try:
        page.wait_for_load_state("networkidle", timeout=8_000)
    except Exception:
        pass  # Some pages never go quiet; what has loaded is enough.

    author = page.evaluate(
        "() => document.querySelector('meta[name=author]')?.content || ''").strip()
    page.evaluate(PREPARE)
    html, words = sanitize(page.content(), entry["title"], url)

    article = Article(
        title=entry["title"], source=entry["source"], url=url, published=entry["published"],
        reason=entry.get("reason", ""), byline=author if len(author) < 80 else "", words=words)
    soup = BeautifulSoup(html, "html.parser")
    names: dict[str, str] = {}
    for image in soup.find_all("img"):
        src = image["src"]
        try:
            if src not in names:
                if src.startswith("shot:"):
                    data = page.locator(f'[data-j-shot="{src[5:]}"]').screenshot(timeout=10_000)
                else:
                    reply = page.context.request.get(src, timeout=30_000)
                    if not reply.ok:
                        raise RuntimeError(f"HTTP {reply.status}")
                    data = reply.body()
                name = f"{len(article.images) + 1}.jpg"
                article.images[name] = to_jpeg(data)
                names[src] = name
            image["src"] = names[src]
        except Exception as error:
            print(f"  image skipped: {src[:100]} ({str(error).splitlines()[0]})")
            image.decompose()
    for figure in soup.find_all(["figure", "p"]):
        if not figure.get_text(strip=True) and not figure.find("img"):
            figure.decompose()
    article.html = soup.decode(formatter="minimal")
    return article
