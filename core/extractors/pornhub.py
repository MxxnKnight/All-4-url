"""PornHub video pages — custom extractor (v1.51.30/36/37).

yt-dlp has a PornHub extractor, but from the bot server's IP
PornHub redirects the video page (age/region gate) and yt-dlp
dies with "Redirection detected; the video may be deleted or
require login" (moon, 2026-12-09). The same page resolves fine
from a residential IP.

Fallback stack here: www video page and embed first (the
owner's logged-in cookies are a www session), then the
pornhub.net/.org mirrors, then country subdomains, parsing
the player's mediaDefinitions JSON.
Installed pornhub cookies ride along when present. Direct
MP4 entries win; HLS is the last resort.
"""

import json
import os
import re
from urllib.parse import parse_qs, urlparse

import aiohttp

from core.extractors.direct import BROWSER_UA, download_file, safe_filename
from core.extractors.player_scan import HostError, page_title

_HOSTS = ("de", "fr", "es", "it", "nl", "pl", "cz", "jp", "br",
          "mx", "www")
_AGE_COOKIES = {
    "age_verified": "1",
    "accessAgeDisclaimerPH": "2",
    "accessAgeDisclaimerUK": "1",
    "accessPH": "1",
    "platform": "pc",
}


def is_site_url(url: str) -> bool:
    try:
        parsed = urlparse(url or "")
    except Exception:
        return False
    host = (parsed.hostname or "").lower()
    if not (host == "pornhub.com" or host.endswith(".pornhub.com")):
        return False
    if parsed.path.startswith("/embed/"):
        return True
    return "viewkey" in parse_qs(parsed.query)


def _viewkey(url: str) -> str:
    parsed = urlparse(url)
    if parsed.path.startswith("/embed/"):
        return parsed.path.strip("/").split("/")[-1]
    return (parse_qs(parsed.query).get("viewkey") or [""])[0]


def _cookie_dict() -> dict:
    return _cookies_with_count()[0]


def _cookies_with_count() -> tuple[dict, int]:
    cookies = dict(_AGE_COOKIES)
    installed = 0
    try:
        from core.cookies import jar_for_url
        jar = jar_for_url("https://www.pornhub.com/")
        if jar:
            with open(jar, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if line.startswith("#HttpOnly_"):
                        line = line[len("#HttpOnly_"):]
                    if not line or line.startswith("#"):
                        continue
                    parts = line.split("\t")
                    if len(parts) >= 7 and "pornhub.com" in parts[0]:
                        cookies[parts[5]] = parts[6]
                        installed += 1
    except Exception:
        pass
    return cookies, installed


def _media_definitions(page: str) -> list:
    idx = page.find('"mediaDefinitions":')
    if idx < 0:
        return []
    start = page.find("[", idx)
    if start < 0:
        return []
    try:
        defs, _ = json.JSONDecoder().raw_decode(page[start:])
    except Exception:
        return []
    return defs if isinstance(defs, list) else []


async def _fetch(session, url, cookies):
    headers = {"User-Agent": BROWSER_UA,
               "Referer": "https://www.pornhub.com/"}
    async with session.get(url, headers=headers,
                           cookies=cookies) as resp:
        return str(resp.url), await resp.text(errors="replace")


async def _expand_remote(session, defs, cookies):
    """Replace get_media entries with the direct MP4s they list."""
    out = []
    for entry in defs:
        url = entry.get("videoUrl") or ""
        if entry.get("format") == "mp4" and "/video/get_media" in url:
            try:
                _final, body = await _fetch(session, url, cookies)
                listed = json.loads(body)
                if isinstance(listed, list) and listed:
                    out.extend(listed)
                    continue
            except Exception:
                pass
        out.append(entry)
    return out


def _best(defs):
    mp4 = [d for d in defs if d.get("format") == "mp4"
           and d.get("videoUrl")
           and "/video/get_media" not in d["videoUrl"]]
    if mp4:
        best = max(mp4, key=lambda d: d.get("height") or 0)
        return best["videoUrl"], False
    hls = [d for d in defs if d.get("format") == "hls"
           and d.get("videoUrl")]
    if hls:
        best = max(hls, key=lambda d: d.get("height") or 0)
        return best["videoUrl"], True
    return None


async def resolve(url: str) -> dict:
    """Return {title, media_url, approx_size, is_playlist}."""
    viewkey = _viewkey(url)
    if not viewkey:
        raise HostError("couldn't find the PornHub viewkey in that link")
    cookies, installed = _cookies_with_count()
    timeout = aiohttp.ClientTimeout(total=35)
    pages = [f"https://www.pornhub.com/view_video.php"
             f"?viewkey={viewkey}",
             f"https://www.pornhub.com/embed/{viewkey}"]
    for mirror in ("pornhub.net", "pornhub.org"):
        pages.append(f"https://www.{mirror}/view_video.php"
                     f"?viewkey={viewkey}")
        pages.append(f"https://www.{mirror}/embed/{viewkey}")
    pages += [(f"https://{sub}.pornhub.com/view_video.php"
               f"?viewkey={viewkey}") for sub in _HOSTS
              if sub != "www"]
    pages += [f"https://{sub}.pornhub.com/embed/{viewkey}"
              for sub in ("de", "fr")]
    last = "no page carried the player data"
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for page_url in pages:
            try:
                final, page = await _fetch(session, page_url, cookies)
            except Exception as exc:
                last = str(exc)
                continue
            if "/view_video.php" in page_url and \
                    parse_qs(urlparse(final).query).get(
                        "viewkey", [None])[-1] != viewkey:
                last = "PornHub redirected the page (age/region gate)"
                continue
            defs = _media_definitions(page)
            if not defs:
                last = "page carried no mediaDefinitions"
                continue
            defs = await _expand_remote(session, defs, cookies)
            best = _best(defs)
            if not best:
                last = "no playable source in mediaDefinitions"
                continue
            media_url, is_playlist = best
            title = re.sub(r"\s*-\s*Pornhub\.com\s*$", "",
                           page_title(page), flags=re.I).strip()
            if not title or title.lower().startswith("embed player"):
                title = f"pornhub {viewkey}"
            return {
                "title": title,
                "media_url": media_url,
                "approx_size": 0,
                "is_playlist": is_playlist,
                "referer": page_url,
            }
    raise HostError(
        f"PornHub wouldn't serve the video page ({last}; "
        f"{installed} installed cookies sent)")


async def download(url: str, job_dir: str, progress_cb=None,
                   cancel_check=None) -> list[str]:
    info = await resolve(url)
    title = safe_filename(info["title"], "pornhub video")
    if info["is_playlist"]:
        from core.extractors.ytdlp_engine import download as ytdlp_download
        paths = await ytdlp_download(
            info["media_url"], job_dir, progress_cb=progress_cb,
            headers={"Referer": info.get("referer") or url},
            cancel_check=cancel_check)
        return paths
    cookies = _cookie_dict()
    last_error = None
    for attempt in range(2):
        if attempt:
            info = await resolve(url)
        try:
            path = await download_file(
                info["media_url"], job_dir, progress_cb=progress_cb,
                filename=title + ".mp4",
                headers={"Referer": info.get("referer") or url},
                cookies=cookies, force_ipv4=True)
        except Exception as exc:
            last_error = exc
            continue
        if _is_real_mp4(path):
            return [path]
        last_error = HostError("PornHub sent a web page instead of "
                               "the video")
        try:
            os.unlink(path)
        except OSError:
            pass
    raise HostError(f"PornHub download kept failing ({last_error})")


def _is_real_mp4(path: str) -> bool:
    try:
        if os.path.getsize(path) < 20 * 1024:
            return False
        with open(path, "rb") as fh:
            return fh.read(8)[4:8] == b"ftyp"
    except OSError:
        return False
