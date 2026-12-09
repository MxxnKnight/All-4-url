"""Custom extractor: LuluStream and its clone panels.

Why this exists: yt-dlp has NO extractor for these hosts (latest
yt-dlp, tested 2026-10-26: "Unsupported URL" on a luluvido page),
and the bot's other engines find nothing either — the page's
static HTML has no <video> tag, no download form, and no direct
link. The video only appears after JavaScript runs: the page
ships a Dean Edwards packed eval() block that, once unpacked,
contains a jwplayer setup with a single HLS master-playlist
source. Unpacking that block in plain Python is all the bot
needs — no browser, which could never run on Koyeb free anyway.

How it works, in order:
  1. GET the page (plain HTTP, browser UA — the site does not
     Cloudflare-block a plain request).
  2. Find the packed eval() block, unpack it (base-36 dictionary
     substitution, the same algorithm the packer uses).
  3. Pull the jwplayer source file out of the unpacked code.
     That URL is generated for THIS request, from THIS server —
     so unlike a 1DM-extracted link (locked to the phone's IP),
     a URL the bot extracts itself works from the bot's IP.
  4. If it is an HLS master playlist, estimate the size from its
     highest BANDWIDTH x the setup duration, so an over-2 GB
     video is refused before downloading, not after.
  5. HLS -> ffmpeg downloads the segments and muxes to mp4
     (the CDN 403s yt-dlp's fetcher); a direct mp4 -> the
     direct engine streams it down.

Clone panels: the same LuluStream code runs on several domains
(luluvido.com, lulustream.com, lplaygo.com) with the same packed
jwplayer — and the "watch" URL shape differs per panel
(`/<code>`, `/d/<code>`, `/e/<code>`). So the extractor reads the
host from the link itself and, when the given page carries no
player, tries the panel's `/e/<code>` and `/<code>` pages before
giving up. Verified on a real lplaygo.com link (2026-11-18): the
`/d/` page is a 13 KB shell, its `/e/` iframe carries the packed
jwplayer, and the unpacked master.m3u8 answers 200 #EXTM3U.

Raw CDN playlist links (*.tnmr.org / *.cdn-tnmr.org
/hls2/.../<code>_h/*.m3u8, copied from 1DM) are IP-locked to
the phone that extracted them — the bot gets 403. The file
code sits in the path, so those links route back through the
panel page and mint a fresh playlist for the bot's IP
(2026-12-10).

Fragility, stated plainly: this extractor reads the site's
player code, so if the panel changes its player (different
packer, different player, a captcha in front of the page),
this breaks and the bot will say so instead of silently
sending a wrong file. That is the price of a custom
extractor, and it is why the registry below keeps each site
isolated: one site breaking must never break the others.

Future sites: add a module like this one (is_site_url,
resolve, download) and register it in
core/extractors/site_registry.py — one line, no changes to
the uploader's resolver chain.
"""

import asyncio
import os
import re
import shutil
from urllib.parse import urljoin, urlparse

import aiohttp

from core.extractors.direct import BROWSER_UA, download_file, safe_filename
from core.extractors.player_scan import HostError, normalise_url

#: Panels known to run this player.
HOSTS = (
    "luluvido.com", "www.luluvido.com",
    "lulustream.com", "www.lulustream.com",
    "lplaygo.com", "www.lplaygo.com",
)
# luluvid.com deliberately absent: its DNS does not resolve (checked
# 2026-11-18), and filehosts already claims that spelling.

#: Page shapes the player hides behind, tried in order.
_PAGE_SHAPES = ("{url}", "{origin}/e/{code}", "{origin}/d/{code}",
                "{origin}/{code}")


def _is_cdn_playlist(url: str) -> bool:
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower()
    return (host == "tnmr.org" or host.endswith(".tnmr.org")
            or host == "cdn-tnmr.org"
            or host.endswith(".cdn-tnmr.org")) \
        and "/hls2/" in parsed.path \
        and parsed.path.lower().endswith(".m3u8")


def is_site_url(url: str) -> bool:
    return (urlparse(url).netloc or "").lower() in HOSTS \
        or _is_cdn_playlist(url)


def _origin(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme or 'https'}://{parsed.netloc}"


def _file_code(url: str) -> str:
    if _is_cdn_playlist(url):
        match = re.search(r"/hls2/(?:[^/]+/)*([A-Za-z0-9]+)_h/",
                          urlparse(url).path)
        if match:
            return match.group(1)
        raise HostError("that lulustream CDN link has no file code in it")
    parts = [p for p in urlparse(url).path.strip("/").split("/") if p]
    if not parts:
        raise HostError("that lulustream link has no file code in it")
    code = parts[-1]
    for suffix in (".html", ".htm"):
        if code.lower().endswith(suffix):
            code = code[: -len(suffix)]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", code or ""):
        raise HostError("that lulustream link has no usable file code in it")
    return code


# ---------------------------------------------------------------- packer

_PACKER_RE = re.compile(
    r"\}\('(.*)',(\d+),(\d+),'(.*)'\.split\('\|'\)", re.S)
_BASE_CHARS = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _base_n(n: int, base: int) -> str:
    out = ""
    while True:
        out = _BASE_CHARS[n % base] + out
        n //= base
        if n == 0:
            return out


def unpack_packed(js: str) -> str | None:
    """Unpack a Dean Edwards packed eval() block, or None."""
    match = _PACKER_RE.search(js)
    if not match:
        return None
    payload, base, count = match.group(1), int(match.group(2)), int(match.group(3))
    words = match.group(4).split("|")
    out = payload
    for i in range(count - 1, -1, -1):
        if i < len(words) and words[i]:
            out = re.sub(r"\b" + _base_n(i, base) + r"\b", words[i], out)
    return out


_FILE_RE = re.compile(r"""file\s*:\s*["']([^"']+)["']""")
_DURATION_RE = re.compile(r"""duration\s*:\s*["']?([\d.]+)["']?""")


def _media_from_js(js: str) -> tuple[str, float] | None:
    """(media_url, duration_seconds) from jwplayer setup code."""
    match = _FILE_RE.search(js or "")
    if not match:
        return None
    media = match.group(1)
    # The first `file:` in a packed player is the source; a later
    # one is the logo/track. Only accept something playable.
    if not re.search(r"\.(m3u8|mp4|mkv|webm|mpd)(\?|$)", media, re.I):
        return None
    duration = 0.0
    dur = _DURATION_RE.search(js)
    if dur:
        try:
            duration = float(dur.group(1))
        except ValueError:
            duration = 0.0
    return media, duration


def _title_from_html(html: str) -> str:
    match = re.search(r"<title>([^<]+)</title>", html or "", re.I)
    if not match:
        return "lulustream video"
    title = match.group(1).strip()
    title = re.sub(r"\s*-\s*Lulustream(\.mp4)?\s*$", "", title, flags=re.I)
    title = re.sub(r"\s*-\s*LuluStream\s*$", "", title, flags=re.I)
    return title or "lulustream video"


async def _fetch_page(page_url: str) -> tuple[str, str]:
    """GET a panel page; returns (final_url, html).

    The final URL matters: panels redirect between their mirror
    domains, and a relative media path must be resolved against the
    page that actually served it.
    """
    timeout = aiohttp.ClientTimeout(total=30)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(page_url,
                                   headers={"User-Agent": BROWSER_UA}) as resp:
                if resp.status >= 400:
                    raise HostError(
                        f"the lulustream page returned {resp.status} — "
                        f"the link may be dead or removed")
                return str(resp.url), await resp.text(errors="ignore")
    except HostError:
        raise
    except Exception as exc:
        raise HostError(f"couldn't load the lulustream page ({exc})") from exc


def _find_in_page(html: str) -> tuple[str, float] | None:
    """The jwplayer source hidden in the page's scripts (packed or plain)."""
    for body in re.findall(r"<script[^>]*>(.*?)</script>", html, re.S):
        unpacked = unpack_packed(body)
        if unpacked:
            found = _media_from_js(unpacked)
            if found:
                return found
    return _media_from_js(html)


async def _approx_size(media_url: str, duration: float) -> int:
    """Best-effort size for an HLS video: max BANDWIDTH x duration.

    Returns 0 when it cannot be estimated (direct mp4 size comes
    from its own HEAD probe in the caller instead).
    """
    if not media_url.lower().split("?")[0].endswith(".m3u8") or not duration:
        return 0
    try:
        timeout = aiohttp.ClientTimeout(total=20)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(media_url,
                                   headers={"User-Agent": BROWSER_UA}) as resp:
                if resp.status >= 400:
                    return 0
                body = await resp.text(errors="ignore")
        bandwidths = [int(b) for b in re.findall(r"BANDWIDTH=(\d+)", body)]
        if not bandwidths:
            return 0
        return int(max(bandwidths) * duration / 8)
    except Exception:
        return 0


#: Page titles that carry no video name — a player shell says one of
#: these while the real watch page (fetched earlier in the loop) has
#: the file's own title.
_GENERIC_TITLES = {"loading...", "loading", "play", "video", "player",
                   "lulustream video"}


async def resolve(url: str) -> dict:
    """Return {title, media_url, approx_size, is_playlist}."""
    code = _file_code(url)
    # A raw CDN playlist has no panel origin — mint a fresh
    # playlist from the panel page instead of using the
    # phone-IP-locked one.
    origin = ("https://lulustream.com" if _is_cdn_playlist(url)
              else _origin(url))
    tried = []
    best_title = ""
    shapes = _PAGE_SHAPES[1:] if _is_cdn_playlist(url) else _PAGE_SHAPES
    for shape in shapes:
        page_url = shape.format(url=url, origin=origin, code=code)
        if page_url in tried:
            continue
        tried.append(page_url)
        try:
            final_url, html = await _fetch_page(page_url)
        except HostError:
            continue
        page_url = final_url or page_url
        title = _title_from_html(html)
        if title and title.lower() not in _GENERIC_TITLES and not best_title:
            best_title = title
        found = _find_in_page(html)
        if not found:
            continue
        media_url, duration = found
        media_url = normalise_url(media_url, page_url)
        is_playlist = media_url.lower().split("?")[0].endswith(".m3u8")
        # Both the shell and the player page can say just "Loading…":
        # name the file after the panel and its code instead of
        # saving "Loading....mp4".
        final_title = best_title or (
            "" if (title or "").lower() in _GENERIC_TITLES else title)
        if not final_title:
            panel = (urlparse(page_url).netloc or "lulustream").split(".")[0]
            final_title = f"{panel} {code}"
        return {
            "title": final_title,
            "media_url": media_url,
            "approx_size": await _approx_size(media_url, duration)
            if is_playlist else 0,
            "is_playlist": is_playlist,
            "referer": page_url,
            "duration": duration,
        }
    raise HostError(
        "couldn't find the video in the lulustream page — the site "
        "may have changed its player")


def _best_variant(master_text: str, master_url: str) -> str | None:
    best, best_bw, pending_bw = None, -1, 0
    for raw in master_text.splitlines():
        line = raw.strip()
        if line.startswith("#EXT-X-STREAM-INF"):
            m = re.search(r"BANDWIDTH=(\d+)", line)
            pending_bw = int(m.group(1)) if m else 0
        elif line and not line.startswith("#"):
            if pending_bw >= best_bw:
                best, best_bw = urljoin(master_url, line), pending_bw
            pending_bw = 0
    return best


def _rewrite_playlist(text: str, base_url: str):
    """Localise a variant playlist: returns (text, segment URLs,
    key URL or None). Segment lines become segNNNNN.ts names and
    the AES key URI becomes key.bin, so ffmpeg can decrypt and
    remux from disk after a parallel segment download."""
    out, segments, key_url = [], [], None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#EXT-X-KEY"):
            m = re.search(r'URI="([^"]+)"', line)
            if m:
                key_url = urljoin(base_url, m.group(1))
                line = line[:m.start(1)] + "key.bin" + line[m.end(1):]
            out.append(line)
        elif line and not line.startswith("#"):
            name = f"seg{len(segments):05d}.ts"
            segments.append(urljoin(base_url, line))
            out.append(name)
        else:
            out.append(raw)
    return "\n".join(out) + "\n", segments, key_url


def _ffmpeg_cmd(media_url: str, referer: str, dest: str) -> list[str]:
    return [
        "ffmpeg", "-y", "-v", "error",
        "-headers", f"User-Agent: {BROWSER_UA}\r\n"
                    f"Referer: {referer}\r\n",
        "-i", media_url,
        "-c", "copy", "-movflags", "+faststart",
        "-progress", "pipe:1", "-nostats", dest,
    ]


async def _download_hls_parallel(media_url: str, referer: str,
                                 dest: str, approx_size: int = 0,
                                 progress_cb=None,
                                 cancel_check=None) -> str:
    """8-connection segment download, then local ffmpeg remux.

    One ffmpeg connection gets throttled to ~170 KB/s by the
    tnmr CDN from the bot host; parallel segment fetches beat
    the per-connection cap. Segments stay AES-encrypted on
    disk — the localised playlist points ffmpeg at the local
    key file, so no crypto code lives here.
    """
    from core.jobs import JobCancelled
    headers = {"User-Agent": BROWSER_UA, "Referer": referer}
    timeout = aiohttp.ClientTimeout(total=None, connect=30,
                                    sock_read=120)
    seg_dir = dest + ".hls"
    os.makedirs(seg_dir, exist_ok=True)
    done_bytes = 0
    try:
        async with aiohttp.ClientSession(
                headers=headers, timeout=timeout,
                trust_env=True) as session:
            async def fetch_text(url):
                async with session.get(url) as resp:
                    if resp.status != 200:
                        raise HostError(f"playlist HTTP {resp.status}")
                    return await resp.text()

            master = await fetch_text(media_url)
            variant_url = _best_variant(master, media_url)
            if variant_url:
                variant = await fetch_text(variant_url)
            else:
                variant_url, variant = media_url, master
            local_text, segments, key_url = _rewrite_playlist(
                variant, variant_url)
            if not segments:
                raise HostError("playlist carried no segments")

            async def fetch_file(url, path):
                nonlocal done_bytes
                last = None
                for _ in range(3):
                    if cancel_check and cancel_check():
                        raise JobCancelled()
                    try:
                        async with session.get(url) as resp:
                            if resp.status != 200:
                                raise HostError(
                                    f"segment HTTP {resp.status}")
                            with open(path, "wb") as fh:
                                async for chunk in \
                                        resp.content.iter_chunked(262144):
                                    fh.write(chunk)
                                    done_bytes += len(chunk)
                                    if progress_cb:
                                        await progress_cb(
                                            done_bytes,
                                            approx_size or done_bytes)
                        return
                    except JobCancelled:
                        raise
                    except Exception as exc:  # retry the segment
                        last = exc
                        await asyncio.sleep(1)
                raise HostError(f"segment download failed: {last}")

            if key_url:
                await fetch_file(key_url,
                                 os.path.join(seg_dir, "key.bin"))
            sem = asyncio.Semaphore(8)

            async def fetch_seg(i, url):
                async with sem:
                    await fetch_file(
                        url, os.path.join(seg_dir, f"seg{i:05d}.ts"))

            await asyncio.gather(*(
                fetch_seg(i, u) for i, u in enumerate(segments)))
        playlist = os.path.join(seg_dir, "index.m3u8")
        with open(playlist, "w") as fh:
            fh.write(local_text)
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-v", "error",
            "-allowed_extensions", "ALL",
            "-i", playlist, "-c", "copy",
            "-movflags", "+faststart", dest,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE)
        _, err = await proc.communicate()
        if proc.returncode != 0 or not os.path.isfile(dest) \
                or os.path.getsize(dest) < 20 * 1024:
            raise HostError(
                "ffmpeg couldn't remux the lulustream video "
                f"({err.decode(errors='ignore').strip()[-160:]})")
        return dest
    finally:
        shutil.rmtree(seg_dir, ignore_errors=True)


async def _download_hls(media_url: str, referer: str, dest: str,
                        duration: float = 0, approx_size: int = 0,
                        progress_cb=None,
                        cancel_check=None) -> str:
    """HLS via ffmpeg: the tnmr CDN 403s yt-dlp's fetcher even
    with browser UA/Referer/impersonation, while ffmpeg with
    the same headers is served (verified 2026-12-10)."""
    from core.jobs import JobCancelled
    try:
        return await _download_hls_parallel(
            media_url, referer, dest, approx_size=approx_size,
            progress_cb=progress_cb, cancel_check=cancel_check)
    except JobCancelled:
        raise
    except Exception:
        pass  # fall through to single-connection ffmpeg
    proc = await asyncio.create_subprocess_exec(
        *_ffmpeg_cmd(media_url, referer, dest),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE)
    try:
        while True:
            if cancel_check and cancel_check():
                proc.kill()
                raise JobCancelled()
            try:
                line = await asyncio.wait_for(
                    proc.stdout.readline(), timeout=2)
            except asyncio.TimeoutError:
                if proc.returncode is not None:
                    break
                continue
            if not line:
                break
            text = line.decode(errors="ignore").strip()
            # progress_cb speaks bytes. ffmpeg's total_size is
            # the real byte count; out_time is seconds and must
            # never be reported as bytes (210s showed as 210 B).
            if progress_cb and text.startswith("total_size="):
                try:
                    size = int(text.split("=", 1)[1])
                except ValueError:
                    continue
                if size > 0:
                    await progress_cb(size, approx_size or size)
        await proc.wait()
    except BaseException:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise
    if proc.returncode != 0 or not os.path.isfile(dest) \
            or os.path.getsize(dest) < 20 * 1024:
        err = (await proc.stderr.read()).decode(errors="ignore")
        raise HostError(
            "ffmpeg couldn't download the lulustream video "
            f"({err.strip()[-160:] or proc.returncode})")
    return dest


async def download(url: str, job_dir: str, progress_cb=None,
                     cancel_check=None) -> list[str]:
    """Resolve the page and download the video; returns file paths."""
    info = await resolve(url)
    title = safe_filename(info["title"], "lulustream video")
    media_url = info["media_url"]
    referer = info.get("referer") or url
    if info["is_playlist"]:
        dest = os.path.join(job_dir, title + ".mp4")
        return [await _download_hls(
            media_url, referer, dest,
            duration=info.get("duration") or 0,
            approx_size=info.get("approx_size") or 0,
            progress_cb=progress_cb, cancel_check=cancel_check)]
    ext = os.path.splitext(urlparse(media_url).path)[1].lower() or ".mp4"
    return [await download_file(media_url, job_dir, progress_cb=progress_cb,
                                filename=title + ext,
                                headers={"Referer": referer})]
