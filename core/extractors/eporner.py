"""Custom extractor: Eporner video pages.

Why this exists (2026-12-05): yt-dlp has an Eporner extractor, but
on the bot's server it dies with "Unable to extract hash" — the
main video page served to a datacenter IP carries no player hash
(age gate), so yt-dlp never reaches the sources call. The EMBED
page (``/embed/<id>/``) is small and still carries
``EP.video.player.hash``. This extractor replays the player's own
flow from there:

    GET /embed/<id>/            -> player.hash (32 hex chars)
    GET /xhr/video/<id>?hash=<hash scrambled into base36 chunks>
        &device=generic&domain=www.eporner.com&fallback=false
      -> {"sources": {"mp4": {"480p": {"src": ...}}, "hls": {...}}}

The signed CDN URLs are minted for the requesting IP, so resolve
and download both run on the bot and the link is used fresh.
Best MP4 height wins; HLS is only the fallback when no MP4 source
exists. Galleries are NOT matched here — gallery-dl already
handles eporner galleries.

Verified live 2026-12-05 against moon's failing link
(video-fyAat6xZsv4): embed page carried the hash, xhr answered
available=true with 480p/360p/240p MP4 sources.

The xhr CDN host then timed out from the bot server twice
(2026-12-05/06, IPv4 forcing included) — that cluster drops the
server's IP. Since v1.51.26 the download goes through the site's
own /dload/ route (www host, 302 to a different CDN cluster);
xhr is only used for the height list and videoFID.
"""

import os
import re
from urllib.parse import urlparse

import aiohttp

from core.extractors.direct import BROWSER_UA, download_file, safe_filename
from core.extractors.player_scan import HostError, fetch_partial, page_title

_HOSTS = ("eporner.com", "www.eporner.com")
_ID_RE = re.compile(
    r"^/(?:video-|embed/|hd-porn/)([A-Za-z0-9]+)(?:/|$)")
_HASH_RE = re.compile(r"player\.hash\s*=\s*[\"']([0-9a-fA-F]{32})[\"']")
_HEIGHT_RE = re.compile(r"(\d+)\s*p", re.I)


def is_site_url(url: str) -> bool:
    parsed = urlparse(url)
    return ((parsed.netloc or "").lower() in _HOSTS
            and bool(_ID_RE.match(parsed.path or "")))


def _video_id(url: str) -> str:
    match = _ID_RE.match(urlparse(url).path or "")
    if not match:
        raise HostError("that eporner link has no video id in it")
    return match.group(1)


def _scramble(vid_hash: str) -> str:
    """The player's hash transform: four 8-hex-digit chunks, each
    re-encoded in base36 and concatenated."""
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = []
    for start in range(0, 32, 8):
        number = int(vid_hash[start:start + 8], 16)
        chunk = ""
        while number:
            number, rest = divmod(number, 36)
            chunk = digits[rest] + chunk
        out.append(chunk or "0")
    return "".join(out)


def _best_source(sources: dict) -> tuple[str, bool, int] | None:
    """(media_url, is_playlist, height): best MP4, else first HLS."""
    mp4 = sources.get("mp4") if isinstance(sources, dict) else None
    if isinstance(mp4, dict):
        ranked = []
        for label, entry in mp4.items():
            if not isinstance(entry, dict):
                continue
            src = entry.get("src") or ""
            if not src.startswith("http"):
                continue
            height = _HEIGHT_RE.search(str(label))
            ranked.append((int(height.group(1)) if height else 0, src))
        if ranked:
            height, src = max(ranked)
            return src, False, height
    hls = sources.get("hls") if isinstance(sources, dict) else None
    if isinstance(hls, dict):
        for entry in hls.values():
            if isinstance(entry, dict):
                src = entry.get("src") or ""
                if src.startswith("http"):
                    return src, True, 0
    return None


async def resolve(url: str) -> dict:
    """Return {title, media_url, approx_size, is_playlist}."""
    video_id = _video_id(url)
    embed_url = f"https://www.eporner.com/embed/{video_id}/"
    _final, page = await fetch_partial(
        embed_url, needle="player.hash", max_bytes=256 * 1024,
        timeout=25, headers={"User-Agent": BROWSER_UA})
    match = _HASH_RE.search(page or "")
    if not match:
        raise HostError(
            "couldn't find eporner's player hash in the embed page — "
            "the site may have changed its player")
    xhr_url = (
        f"https://www.eporner.com/xhr/video/{video_id}"
        f"?hash={_scramble(match.group(1))}"
        "&device=generic&domain=www.eporner.com&fallback=false")
    headers = {"User-Agent": BROWSER_UA, "Referer": embed_url}
    timeout = aiohttp.ClientTimeout(total=35)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(xhr_url, headers=headers) as resp:
                status = resp.status
                try:
                    data = await resp.json(content_type=None)
                except Exception:
                    raise HostError(
                        f"eporner's sources step answered with a web "
                        f"page (HTTP {status}), not JSON")
    except HostError:
        raise
    except Exception as exc:
        raise HostError(
            f"couldn't ask eporner for the sources ({exc})") from exc
    if not isinstance(data, dict):
        raise HostError("eporner's sources step returned an unexpected reply")
    if data.get("available") is False:
        raise HostError(
            f"eporner wouldn't play this video "
            f"({data.get('message') or 'unavailable'})")
    best = _best_source(data.get("sources") or {})
    if not best:
        raise HostError("eporner returned no playable source for this video")
    media_url, is_playlist, height = best
    xhr_src = media_url
    dload_urls = []
    if not is_playlist and height and data.get("videoFID"):
        # The xhr CDN host (vid-s3-c50-ca-cdn) drops the bot
        # server's connects entirely — IPv4 forcing did not help
        # (2026-12-06). The site's own Download button goes
        # through www.eporner.com/dload/<id>/<height>/<fid>-<h>p.mp4,
        # which 302s to a different CDN cluster (fr hosts seen
        # 2026-12-06). Download that instead; the redirect is
        # followed by download_file.
        # The 7 KB page is an AGE-VERIFICATION gate served by
        # the bot server's IP country (2026-12-06) — every www
        # retry hits it. Fallback stack in download(): installed
        # eporner cookies (logged-in session passes the gate),
        # language-subdomain /dload/ routes, the xhr CDN src,
        # and finally Telegram-server fetch (uploader) of the
        # /dload/ URL from Telegram's own IPs.
        for sub in ("www", "fr", "de", "jp", "pt", "es", "pl", "ph"):
            dload_urls.append(
                f"https://{sub}.eporner.com/dload/{video_id}/{height}/"
                f"{data['videoFID']}-{height}p.mp4")
        media_url = dload_urls[0]
    title = re.sub(r"\s*-\s*EPORNER\s*$", "", page_title(page),
                   flags=re.I).strip() or f"eporner {video_id}"
    return {
        "title": title,
        "media_url": media_url,
        "approx_size": 0,
        "is_playlist": is_playlist,
        "referer": embed_url,
        "dload_urls": dload_urls,
        "xhr_src": xhr_src if not is_playlist else None,
        "telegram_fetch_url": dload_urls[0] if dload_urls else None,
    }


def _cookie_dict() -> dict | None:
    """Installed eporner cookies (owner's logged-in session), if any.

    The age gate passes for logged-in accounts, so a cookies.txt
    installed via /setcookies (Other site: eporner.com) is the
    cleanest way through."""
    try:
        from core.cookies import jar_for_url
        jar = jar_for_url("https://www.eporner.com/")
        if not jar:
            return None
        cookies = {}
        with open(jar, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if line.startswith("#HttpOnly_"):
                    line = line[len("#HttpOnly_"):]
                if not line or line.startswith("#"):
                    continue
                parts = line.split("\t")
                if len(parts) >= 7 and "eporner.com" in parts[0]:
                    cookies[parts[5]] = parts[6]
        return cookies or None
    except Exception:
        return None


async def download(url: str, job_dir: str, progress_cb=None,
                   cancel_check=None) -> list[str]:
    info = await resolve(url)
    title = safe_filename(info["title"], "eporner video")
    media_url = info["media_url"]
    referer = info.get("referer") or url
    if info["is_playlist"]:
        from core.extractors.ytdlp_engine import download as ytdlp_download
        paths = await ytdlp_download(media_url, job_dir,
                                     progress_cb=progress_cb,
                                     headers={"Referer": referer},
                                     cancel_check=cancel_check)
        media = [p for p in paths
                 if os.path.splitext(p)[1].lower() in
                 (".mp4", ".mkv", ".webm", ".ts")]
        if media:
            ext = os.path.splitext(media[0])[1]
            dest = os.path.join(job_dir, title + ext)
            if dest != media[0]:
                try:
                    os.rename(media[0], dest)
                    paths[paths.index(media[0])] = dest
                except OSError:
                    pass
        return paths
    ext = os.path.splitext(urlparse(media_url).path)[1].lower() or ".mp4"
    # Fallback stack (2026-12-06): /dload/ on www + language
    # subdomains (with installed cookies when present — a
    # logged-in session passes the age gate), then the xhr CDN
    # src. Every attempt's bytes are verified as a real MP4;
    # the age-gate page is ~7 KB HTML. If all fail, the uploader
    # tries Telegram-server fetch of the /dload/ URL.
    # force_ipv4 stays: CDN hosts publish AAAA and aiohttp has
    # no happy-eyeballs fallback.
    cookies = _cookie_dict()
    attempts = list(info.get("dload_urls") or [media_url])
    if info.get("xhr_src") and info["xhr_src"] not in attempts:
        attempts.append(info["xhr_src"])
    last_error = None
    for attempt_url in attempts:
        try:
            path = await download_file(
                attempt_url, job_dir, progress_cb=progress_cb,
                filename=title + ext, headers={"Referer": referer},
                cookies=cookies, force_ipv4=True)
        except Exception as exc:
            last_error = exc
            continue
        if _is_real_mp4(path):
            return [path]
        last_error = HostError(
            "eporner sent an age-verification page instead of "
            "the video")
        try:
            os.unlink(path)
        except OSError:
            pass
    raise HostError(
        f"eporner download kept failing ({last_error})")


def _is_real_mp4(path: str) -> bool:
    """MP4 files carry an ftyp box at byte 4; HTML pages do not."""
    try:
        if os.path.getsize(path) < 20 * 1024:
            return False
        with open(path, "rb") as fh:
            header = fh.read(12)
    except OSError:
        return False
    return header[4:8] == b"ftyp"
