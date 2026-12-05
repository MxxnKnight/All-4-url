"""Google Images share links (share.google / imgres).

Long-pressing a Google Images result copies an encrypted-tbn
thumbnail link (low quality — deliberately NOT handled here).
The preview's Share -> Copy route instead gives a
share.google/<code> link (sometimes share.google/images/<code>),
and older copies are google.com/imgres?imgurl=...&imgrefurl=...
links. Neither is a file or a source page, so yt-dlp and
gallery-dl both answer "Unsupported URL".

What the share link actually opens is a Google result page whose
static HTML carries everything needed:

  * og:image — the source image address (Google writes the meta
    tag content-first, which the scrape regexes miss). Usually a
    direct image, but some hosts (Instagram's lookaside crawler
    URL) redirect it to the source post page instead.
  * the source page link, repeated as the result's hrefs.

resolve() returns both; the uploader downloads the image when it
really is one, and otherwise hands the source page to the normal
resolver chain (an Instagram post then goes through the carousel
/ gallery-dl route like any pasted Instagram link).
"""

import html as html_lib
import re
from collections import Counter
from urllib.parse import parse_qs, urlparse

import aiohttp

from core.extractors.direct import BROWSER_UA

#: Hosts that are Google itself, never the source page.
_GOOGLE_HOST_RE = re.compile(
    r"(^|\.)google\.[a-z.]+$|(^|\.)gstatic\.com$"
    r"|(^|\.)googleusercontent\.com$|(^|\.)ggpht\.com$")


class GoogleShareError(Exception):
    pass


def is_google_share_url(url: str) -> bool:
    """True for share.google links and google imgres links."""
    parsed = urlparse(url or "")
    host = (parsed.netloc or "").lower().split(":")[0]
    if host == "share.google":
        return bool(parsed.path.strip("/"))
    if _GOOGLE_HOST_RE.search(host) and parsed.path == "/imgres":
        query = parse_qs(parsed.query)
        return bool(query.get("imgurl") or query.get("imgrefurl"))
    return False


def _meta_content(page: str, prop: str) -> str | None:
    """A meta tag's content, whichever attribute order Google used."""
    for tag in re.findall(r"<meta[^>]+>", page, re.I):
        if not re.search(rf'(?:property|name)=["\']{re.escape(prop)}["\']',
                         tag, re.I):
            continue
        match = re.search(r'content=["\']([^"\']+)["\']', tag, re.I)
        if match:
            return html_lib.unescape(match.group(1))
    return None


def parse_share_page(page: str) -> dict:
    """{image_url, source_url} from a share link's result page.

    The source page is the most-repeated external href (the result
    links to it three times; related results appear once). Ties go
    to the first seen, which is the main result.
    """
    image_url = _meta_content(page, "og:image")
    hrefs = []
    for raw in re.findall(r'href=["\'](https?://[^"\']+)["\']', page):
        href = html_lib.unescape(raw)
        host = (urlparse(href).netloc or "").lower().split(":")[0]
        if host and not _GOOGLE_HOST_RE.search(host):
            hrefs.append(href)
    source_url = None
    if hrefs:
        counts = Counter(hrefs)
        best = max(counts.values())
        source_url = next(h for h in hrefs if counts[h] == best)
    return {"image_url": image_url, "source_url": source_url}


async def resolve(url: str) -> dict:
    """{image_url, source_url} for a share.google / imgres link.

    imgres links carry both addresses in their query string, so
    they need no fetch. share.google links are fetched once (the
    redirect lands on Google's result page; no browser, no login).
    """
    parsed = urlparse(url or "")
    if parsed.path == "/imgres":
        query = parse_qs(parsed.query)
        image_url = (query.get("imgurl") or [None])[0]
        source_url = (query.get("imgrefurl") or [None])[0]
        if image_url or source_url:
            return {"image_url": image_url, "source_url": source_url}
        raise GoogleShareError("imgres link carries no image address")
    timeout = aiohttp.ClientTimeout(total=30)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(
                    url, headers={"User-Agent": BROWSER_UA},
                    allow_redirects=True) as resp:
                if resp.status >= 400:
                    raise GoogleShareError(
                        f"Google answered HTTP {resp.status}")
                page = await resp.text(errors="replace")
    except GoogleShareError:
        raise
    except Exception as exc:
        raise GoogleShareError(f"couldn't open the share link: {exc}")
    found = parse_share_page(page)
    if not found["image_url"] and not found["source_url"]:
        raise GoogleShareError(
            "no image or source page inside that Google link")
    return found
