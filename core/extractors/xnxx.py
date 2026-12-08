"""XNXX video pages + search-video share links (v1.51.31/32).

The long /search-video/<token>/<hash> links XNXX hands out
when sharing from search results do not match yt-dlp's XNXX
pattern, so the bot called them unsupported (moon,
2026-12-09). That link only 301-redirects to the normal
/video-<id>/<slug> page. But yt-dlp fetching that canonical
page from the bot server got HTTP 404, while a plain browser-UA
fetch of the same page worked — so this extractor reads the
player title/HLS itself and downloads the HLS directly,
never handing the page back to yt-dlp. Normal /video- pages
take the same route for the same reason.
"""

import re
from urllib.parse import urlparse

import aiohttp

from core.extractors.direct import BROWSER_UA
from core.extractors.player_scan import HostError, page_title

_TITLE_RE = re.compile(r"setVideoTitle\('((?:[^'\\]|\\.)*)'")
_HLS_RE = re.compile(r"setVideoHLS\('([^']+)'")


def is_site_url(url: str) -> bool:
    try:
        parsed = urlparse(url or "")
    except Exception:
        return False
    host = (parsed.hostname or "").lower()
    return (host == "xnxx.com" or host.endswith(".xnxx.com")) \
        and (parsed.path.startswith("/search-video/")
             or parsed.path.startswith("/video-"))


async def _fetch(url: str):
    timeout = aiohttp.ClientTimeout(total=35)
    headers = {"User-Agent": BROWSER_UA}
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, headers=headers) as resp:
            return str(resp.url), await resp.text(errors="replace")


async def resolve(url: str) -> dict:
    final, page = await _fetch(url)
    if "/video-" not in urlparse(final).path:
        raise HostError(
            "XNXX search link didn't lead to a video page "
            f"(landed on {urlparse(final).path or '/'})")
    title_match = _TITLE_RE.search(page)
    title = (title_match.group(1).replace("\\'", "'")
             if title_match else "")
    if not title:
        title = re.sub(r"\s*-\s*XNXX\.COM\s*$", "",
                       page_title(page), flags=re.I).strip()
    hls_match = _HLS_RE.search(page)
    return {
        "title": title or "xnxx video",
        "media_url": hls_match.group(1) if hls_match else final,
        "approx_size": 0,
        "is_playlist": bool(hls_match),
        "canonical_url": final,
        "referer": final,
    }


async def download(url: str, job_dir: str, progress_cb=None,
                   cancel_check=None) -> list[str]:
    info = await resolve(url)
    from core.extractors.ytdlp_engine import download as ytdlp_download
    # HLS straight from the player data — yt-dlp re-fetching the
    # canonical page from the bot server gets HTTP 404.
    return await ytdlp_download(
        info["media_url"], job_dir, progress_cb=progress_cb,
        headers={"Referer": info["canonical_url"]},
        cancel_check=cancel_check)
