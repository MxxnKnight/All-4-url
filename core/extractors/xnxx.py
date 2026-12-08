"""XNXX video pages + search-video share links (v1.51.31-35).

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

XNXX is intermittent about the player data: the same page can
come back as a 404/no-stream variant on one request and with
setVideoHLS/setVideoUrlHigh on the next, regardless of UA
(verified 2026-12-09). Resolve therefore retries a few times
with rotating UAs, and caches a successful resolve briefly so
the download step reuses it instead of rolling the dice again.
Retries alone still failed from the bot server, so the retry
queue also walks the xnxx.tv mirror and the embedframe page,
which served full player data when xnxx.com did not.
"""

import asyncio
import re
import time
from urllib.parse import urlparse

import aiohttp

from core.extractors.direct import (BROWSER_UA, download_file,
                                    safe_filename)
from core.extractors.player_scan import HostError, page_title

_TITLE_RE = re.compile(r"setVideoTitle\(['\"]((?:[^'\"\\]|\\.)*)['\"]")
_HLS_RE = re.compile(r"setVideoHLS\(['\"]([^'\"]+)['\"]")
_HIGH_RE = re.compile(r"setVideoUrlHigh\(['\"]([^'\"]+)['\"]")
_LOW_RE = re.compile(r"setVideoUrlLow\(['\"]([^'\"]+)['\"]")
_VIDEO_ID_RE = re.compile(r"/video-([A-Za-z0-9]+)")

_USER_AGENTS = (
    BROWSER_UA,
    ("Mozilla/5.0 (Linux; Android 13; POCO M4 Pro) "
     "AppleWebKit/537.36 (KHTML, like Gecko) "
     "Chrome/140.0.0.0 Mobile Safari/537.36"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
     "AppleWebKit/605.1.15 (KHTML, like Gecko) "
     "Version/17.0 Mobile/15E148 Safari/604.1"),
)
_ATTEMPTS = 6
_CACHE_TTL = 180.0
_cache: dict[str, tuple[float, dict]] = {}


def is_site_url(url: str) -> bool:
    try:
        parsed = urlparse(url or "")
    except Exception:
        return False
    host = (parsed.hostname or "").lower()
    return (host == "xnxx.com" or host.endswith(".xnxx.com")) \
        and (parsed.path.startswith("/search-video/")
             or parsed.path.startswith("/video-"))


async def _fetch(url: str, user_agent: str = BROWSER_UA):
    timeout = aiohttp.ClientTimeout(total=35)
    headers = {
        "User-Agent": user_agent,
        "Accept-Language": "en-US,en;q=0.9",
    }
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, headers=headers) as resp:
            return str(resp.url), await resp.text(errors="replace")


def _parse(final: str, page: str) -> dict | None:
    path = urlparse(final).path
    if "/video-" not in path and "/embedframe/" not in path:
        return None
    hls_match = _HLS_RE.search(page)
    mp4_match = _HIGH_RE.search(page) or _LOW_RE.search(page)
    if not hls_match and not mp4_match:
        return None
    title_match = _TITLE_RE.search(page)
    title = (title_match.group(1).replace("\\'", "'")
             if title_match else "")
    if not title:
        title = re.sub(r"\s*-\s*XNXX\.COM\s*$", "",
                       page_title(page), flags=re.I).strip()
    return {
        "title": title or "xnxx video",
        "media_url": (hls_match or mp4_match).group(1),
        "approx_size": 0,
        "is_playlist": bool(hls_match),
        "canonical_url": final,
        "referer": final,
    }


async def resolve(url: str) -> dict:
    cached = _cache.get(url)
    if cached and time.monotonic() - cached[0] < _CACHE_TTL:
        return dict(cached[1])

    last_path = "/"
    queue = [url]
    tried = set()
    for attempt in range(_ATTEMPTS):
        target = queue.pop(0) if queue else url
        tried.add(target)
        try:
            final, page = await _fetch(
                target, _USER_AGENTS[attempt % len(_USER_AGENTS)])
        except (aiohttp.ClientError, asyncio.TimeoutError):
            final, page = target, ""
        last_path = urlparse(final).path or "/"
        info = _parse(final, page)
        if info:
            _cache[url] = (time.monotonic(), dict(info))
            return info
        # Queue the mirror + embed routes once the video id is
        # known (search-video links only reveal it after the
        # redirect), then keep retrying the original page.
        id_match = (_VIDEO_ID_RE.search(urlparse(final).path)
                    or _VIDEO_ID_RE.search(urlparse(url).path))
        if id_match:
            video_id = id_match.group(1)
            for candidate in (
                    f"https://www.xnxx.tv/video-{video_id}/x",
                    f"https://www.xnxx.com/embedframe/{video_id}"):
                if candidate not in tried and candidate not in queue:
                    queue.append(candidate)
        if not queue:
            queue.append(url)
        if attempt + 1 < _ATTEMPTS:
            await asyncio.sleep(0.6)

    if "/video-" not in last_path:
        raise HostError(
            "XNXX search link didn't lead to a video page "
            f"(landed on {last_path})")
    # Never hand the canonical page back to yt-dlp — its fetch
    # from the bot server 404s (2026-12-09).
    raise HostError(
        "XNXX page carried no stream link for the bot server")


async def download(url: str, job_dir: str, progress_cb=None,
                   cancel_check=None) -> list[str]:
    info = await resolve(url)
    if not info["is_playlist"]:
        path = await download_file(
            info["media_url"], job_dir, progress_cb=progress_cb,
            filename=safe_filename(info["title"], "xnxx video")
            + ".mp4",
            headers={"Referer": info["canonical_url"]},
            force_ipv4=True)
        return [path]
    from core.extractors.ytdlp_engine import download as ytdlp_download
    # HLS straight from the player data — yt-dlp re-fetching the
    # canonical page from the bot server gets HTTP 404.
    return await ytdlp_download(
        info["media_url"], job_dir, progress_cb=progress_cb,
        headers={"Referer": info["canonical_url"]},
        cancel_check=cancel_check)
