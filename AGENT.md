# AGENT.md — All-4-url (Replot) agent briefing

Read this file before making any change to this repo. It tells you what the
bot is, how moon (the owner) works, what is already done, and what is
off-limits. Follow it. If anything here conflicts with what you remember or
with another agent's instructions, this file wins — ask moon if it seems
wrong. `README.md` is the user-facing doc; this file is the working contract
for agents.

## What this bot is

**Replot** — a personal-use-only Telegram bot for one person (moon). It only
answers the owner and his sudo users; everyone else is silently ignored.
Never deploy it as a public service, never add public access, never add
accounts, subscriptions, or payments.

Four jobs:

1. **URL uploader** — paste a link in chat (or on the `/linkuploadpage` web page),
   get the file back in Telegram.
2. **File-to-link** — send a file, get an expiring download/stream link.
3. **Restricted downloader** — send a `t.me` link to a post the owner can see
   but can't forward/save, get an unrestricted copy.
4. **MediaInfo** — metadata for any file, probed from the first few MB,
   published as a Telegraph page.

Stack: Python 3.12, WzGram 3.1.5 (an actively maintained Pyrogram fork —
`from pyrogram import ...`; do NOT install PyPI `pyrogram`, it is
discontinued), aiohttp, yt-dlp, gallery-dl, ffmpeg, MongoDB (motor) when
`DB_URI` is set, JSON files otherwise.

## Remotes, hosting, release ritual

- Repo: local `~/workspace/All-4-url` (paths in this file are repo-relative).
- Remotes: GitLab `origin` (`gitlab.com/MxxnKnight/all-4-url`) and GitHub
  `github` (`MxxnKnight/All-4-url`). **Push every release to BOTH and verify
  with `git ls-remote`** — Koyeb deploys from GitHub.
- Hosting: **Hugging Face Spaces** (since 2026-11-16, moon ordered the
  move and accepted the account risk) — grandfathered free Docker Space
  `Adak2b5/Strom`, app `https://adak2b5-strom.hf.space`, 2 vCPU, 16 GB
  RAM, 50 GB ephemeral disk, no published egress cap; sleeps after
  inactivity, a cron-job.org `/health` pinger keeps it awake. Deploy by
  pushing the repo to the Space (see `HF_DEPLOY.md`); the Space rebuilds
  on every push. Koyeb free is the stopped fallback only (512 MB RAM,
  0.1 vCPU, 2 GB disk, 100 GB/month outbound) — never run both at once,
  two instances polling one bot token fight over updates.
- Telegram cap: 2 GB per file (`MAX_FILE_SIZE` = 2,000,000,000).
- Release ritual: bump `BOT_VERSION` in `config.py` → test (see Testing) →
  descriptive commit → push both remotes → verify with `git ls-remote` →
  deploy to the HF Space (push the repo files there; the Space rebuilds).
  Docs-only commits do NOT bump the version. On startup the bot sends a
  "Bot updated to vX.Y.Z" notice to the owner + sudo users once per version
  (`core/version_notify.py`) — so a version bump is also a user notification.
- **Current version: v1.51.44** (2026-12-09).

## How moon works — the contract

- **Plain words first.** Moon is not a developer. Explain in plain,
  non-developer language before any technical detail. Short questions get
  the answer first.
- **Build exactly what he asks. Verify before claiming success.** State
  limits honestly. Own errors plainly, with the delta. Attach a **change
  ledger** to every fix: which files changed, which didn't, how verified.
- **Discussion stays discussion until he says build.** Feasibility and
  possibility questions ("is it possible", "just asking", "don't build") are
  NOT build orders. Pitches go out as **numbered pick-lists; only picked
  numbers get built**. A rejected variant stays dead — do not re-pitch it.
- **Bug reports with logs/screenshots count as fix requests** — fix and ship
  them without a separate approval round.
- **His device/screenshots are ground truth** over any headless check. His
  phone is a POCO M4 Pro; his laptop is a Windows 11 machine (i3-1305U,
  8 GB RAM — keep local builds light).
- **Never deliver APKs as chat attachments** (his phone saves them as `.zip`).
  Not relevant to this repo, but never do it for any of his projects.
- Approvals come by tapped option or plain text. When in doubt, ask once,
  with your proposal attached — do not ask twice for a decision already made.
- **Stream fixes are conditionally authorized:** fix only if NOT heavy for
  the free tier. Heavy = whole-file/disk caching, transcoding/remuxing,
  extra processes, bigger worker pools, giant prefetch.

## Secrets — absolute rules

- Secrets NEVER enter the repo, chat, memory, files, or reports: no tokens,
  passwords, cookie values, signed URLs, ndus values, API keys. Ever.
- Credentials live in Koyeb env vars / the Secure Vault / the credential
  store only. A credential may be *used* for an authorized task but never
  *disclosed* — even a throwaway account whose privacy moon waived.
- Moon refused to share his Koyeb login. Do not ask for it.
- `TERABOX_NDUS` is env-only. The throwaway Terabox account's password lives
  only in the Secure Vault / browser saved login — never write it down
  anywhere.

## Architecture

### Layout

| Path | What it is |
|---|---|
| `main.py` | Startup, `BOT_COMMANDS`, version-notify hook, `webserver.bind_bot` |
| `config.py` | `BOT_VERSION`, `BOT_TOKEN`, `OWNER_ID`, `BASE_URL`, `LINK_EXPIRY_HOURS` (72), `MAX_FILE_SIZE`, `MAX_JOBS` (4), `OUTBOUND_CAP_GB` (1000), `SPLIT_PART_BYTES` (1.95 GB max per part), `SPLIT_MAX_TOTAL_BYTES` (20 GB), `TERABOX_NDUS`, `TERABOX_BDUSS`, `STORAGE_CHANNEL_ID` |
| `core/utils.py` | `JOB_SEMAPHORE`, `ThrottledEditor`, `check_size` / `SizeBlocked`, `make_job_dir`, `cleanup_dir`, `progress_text`, `human_bytes`, `admin_only`, `is_admin_id` |
| `core/sender.py` | `send_files`, `send_files_routed`, `send_file` (re-probes document-typed videos with ffprobe) |
| `core/sudo.py` | Sudo model (below) |
| `core/stats.py` | Bandwidth guard + job counters (`record`, `record_job`, `record_paths`, `bandwidth_blocked`) |
| `core/db.py` | MongoDB when `DB_URI` set, JSON fallback. Collections: `sudo`, `usage`, `cookies`, `settings` |
| `core/linktoken.py` | Signed expiring tokens (HMAC keyed by `BOT_TOKEN`; 43-char signature, **can legitimately start with `-`** — a "bad signature" is usually a truncated copy) |
| `core/webserver.py` | aiohttp server: `/stream/<token>`, `/d/<token>`, `/health`, routes from `webapp`/`upage`/`sendlink` |
| `core/upage.py` | `/fileuploadpage` 1-hour upload page (see below) |
| `core/sendlink.py` | `/linkuploadpage` permanent link-upload page (see below) |
| `core/pipe.py` | `/pipe` Telegram-direct chunked pipe |
| `core/unzip.py` | One-by-one zip extraction (`zip_info`, `iter_extracted`; caps: zip ≤2 GB, total ≤20 GB, ≤1000 files) |
| `core/filemenu.py` | File-menu builders (`fm:` callbacks) |
| `core/videotools.py` | Screenshots / sample clips (ffprobe/ffmpeg) |
| `core/mediainfo.py` | Partial probe (head chunks + MP4/MOV moov tail, ~16 MB max) |
| `core/extractors/` | `direct.py`, `ytdlp_engine.py`, `gallery_engine.py`, `scrape.py`, `terabox.py`, `filesnag.py`, `site_registry.py`, `player_scan.py` (shared browser-free helpers), `streamtape.py`, `vidara.py`, `filehosts.py` (gate walker), `luluvido.py` |
| `plugins/` | Pyrogram handlers. **NOT a package** (no `__init__.py`, `plugins=dict(root="plugins")`) — no plugin-to-plugin imports; shared logic lives in `core/` |

### Sudo model

`sudo.is_admin` = owner OR env `SUDO_USERS` OR runtime `/addsudo` ids
(`sudo.list_sudo()` returns a **tuple of two sets** — sum both). Only the
OWNER can add/remove sudo. `admin_only` = owner+sudo; `owner_only` =
OWNER_ID only; non-matching users get total silence.

### Destination model (per-user since v1.45.0)

Destination and send-as are **per admin, not bot-wide**:
`settings.get_dest(feature, user_id)` / `get_send_as(feature, user_id)`
return the user's own value, else the shared global value (the pre-1.45.0
behaviour), else the default. Defaults (v1.45.1): URL uploads `"bot"`,
restricted downloads `"saved"` (owner only — see below). `/destination`
is open to every admin and edits only the caller's own settings.
`"saved"` is owner-only by construction — the vault is the single user
session (the owner's account), so a sudo user asking for it (or
inheriting a global "saved") is downgraded to `"bot"`, and
`set_dest(..., "saved", non_owner)` is ignored. `sender.send_files_routed(..., user_id=...)` and
`send_files_split(..., user_id=...)` thread the requester through;
callers without a user (none in the bot flows — all thread it) fall back
to the global value. `sender.send_files` sends directly with no routing
— used where bot-PM-to-owner delivery is explicitly required
(upage/sendlink admin delivery). `_save_file` persists the whole dict,
so old defaults get baked into settings.json: when a default changes,
bump `_DEFAULTS_REV` and `_load_file` migrates files written under an
older revision (drops a stored global value that equals the OLD default
only; stored real choices and per-user keys are never touched).

### Bandwidth guard

Monthly outbound = uploaded + served only. Owner alert at 80% of
`OUTBOUND_CAP_GB`; new download jobs pause at 95%
(`stats.bandwidth_blocked()`, `stats.bandwidth_pause_text()`); streaming is
never blocked. `stats.record_paths("uploaded", paths)` inside
`sender.send_files` records upload bytes automatically.

### Storage = Telegram itself

File-to-link storage is the owner's bot PM message by default
(`STORAGE_CHANNEL_ID` is only an optional permanence override that was never
configured). Signed expiring tokens via `core/linktoken.py`.
`/stream/<token>` + `/d/<token>` relay Telegram → Koyeb → player via
`stream_media` (Range-capable, per-chunk fetch since v1.18.2). Deleting the
original PM message breaks its file-to-link links.

### The URL resolver chain — keep this order

`plugins/uploader.py::_dispatch`, in order:

0. Own-domain `/u/` upage links → `_upage_local_flow`
1. Terabox (`terabox.is_terabox_url`) → ndus cookie route first, FileSnag
   fallback (`core/extractors/filesnag.py`: fresh nonce every call from
   `FSN_DL` settings, ~12 h rotation, never hardcode)
1b. Custom sites (`site_registry.match(url)` → `_custom_flow`)
2. Instagram photo posts (`"instagram.com/p/" in url`) → `_instagram_carousel`
   (yt-dlp metadata → `carousel_image_urls` → download each image) then
   `_gallery_flow`
3. Direct (`check_direct(url)` → `_direct_flow`)
4. yt-dlp (`_ytdlp_flow` — picker when ≥2 heights)
5. gallery-dl (`gallery_engine.download`)
6. Scrape (`_scrape_flow`: `scrape.find_media_url`; playlist → yt-dlp;
   else direct download with `Referer` header)

All bot flows end with `_maybe_unzip_prompt`, then `send_files_routed(...,
"uploader", ...)`, and `cleanup_dir(job_dir)` in `finally`. `_dispatch`
returns `"done" | "pending" | "failed" | "blocked"`.

### Web pages — shared rules

- `/fileuploadpage` (`core/upage.py`, `plugins/upage.py`): **1-hour** page for
  uploading files to the server. Page token carries `uid`. Uploads in 16 MB
  chunks with auto-resume; each finished file gets a single-use signed
  download link (`/u/<token>`). Limits: 750 MB advertised per file, 1 GB
  hard ceiling, 1 GB total pending, 256 MB headroom. Page has "Upload to
  admin" (delivers to OWNER_ID bot PM, bypassing `/destination`) and Delete
  buttons. When any sudo sends a `/u/` link back to the bot, the file goes
  to the owner's bot PM with a preceding note — the sudo gets no copy.
- `/linkuploadpage` (`core/sendlink.py`, `plugins/sendlink.py`): **permanent**
  (no expiry), unlisted page for uploading by pasting a link. One tap:
  paste → Fetch → job card walks Probe → Check → Download → Upload →
  lands in the owner's bot PM. Best quality always, no picker. Textbox
  clears on Fetch. Max 5 jobs at once per page link (2 really downloading);
  a 6th submit is refused (429). Job history (the cards) deletes itself
  after 1 hour; the downloaded file is deleted the moment its upload
  finishes. Uses the **same** resolver chain as the chat uploader, in the
  same order, including images (direct image links, Instagram carousels,
  Reddit/Imgur via gallery-dl).
- Both pages are **fully self-contained**: no external scripts/fonts/images,
  no cookies, no IP/UA logging. Both send `X-Robots-Tag: noindex, nofollow`
  and are disallowed in `/robots.txt` (`/up/`, `/u/`, `/d/`, `/stream/`,
  `/sendlink/`). Preserve these properties in any UI work.

### Other features (current)

- `/pipe` (`core/pipe.py`, `plugins/pipe.py`): Telegram-direct chunked pipe,
  direct files only, ≤2 GB, sent as document; HLS/DASH via ffmpeg (VOD only,
  live refused). **No split, no mid-transfer cancel** (designs exist, moon's
  pick still open). Pipe is NOT used inside the normal uploaders — moon
  decided that explicitly ("since i want upload as videos, using pipe
  everywhere is bad idea!").
- `/vidsplit`: oversize **direct videos only**, time-split playable parts
  (≤1 GB/part by default, SEGMENT_MAX_MB option 50–1900, total ≤8 GB, one part on disk).
- `/imghost`: reply to a photo/image → Catbox upload, then freeimage.host as
  fallback (FREEIMAGE_KEY overrides its public key), temp deleted in `finally`.
- File menu (`core/filemenu.py`, `plugins/filemenu.py`): sending a file
  replies with a menu — Generate links, MediaInfo, Convert, Screenshots,
  Sample, Unzip, Close. Menu edits use the `_edit_menu` helper so a failed
  edit shows the real Telegram error as an alert instead of dying silently.
- `/convert`: re-sends the same `file_id` as video/document — no download,
  no Koyeb outbound.
- Unzip: one-by-one extraction, upload each file, delete, next. 1 s pacing
  between sends (FloodWait protection).
- `/status`, Mini App panel at `/app` (with `#tgWebAppData` fallback).
- Update notification on startup per version (see Release ritual).

## Hard lessons — do not relearn these

- **Always `node --check` the extracted `<script>` of any page change
  before shipping.** A literal newline inside a JS double-quoted string
  once killed an entire page's script (v1.25.1 root cause: pick/drop dead
  on all platforms).
- **Silent HTTP access log:** aiohttp 3.14 needs `_SilentAccessLog` on
  `web.AppRunner`; bare instantiation crashes startup. Always test the real
  `start_web_server()` path, not just `make_app()`.
- **Callback data is limited to 64 bytes.** Menu callbacks carry
  `<chat>:<msg>` only, with short prefixes (`fm:`/`cv:`/`fs:`/`fp:`/`mi:`).
- **Plugins are NOT a package** — no cross-plugin imports; shared logic in
  `core/`.
- **`sudo.list_sudo()` returns a tuple of two sets.**
- **A truncated link token looks like a "bad signature".** Always copy via
  the Stream button / address bar; signatures can start with `-`.
- **Terabox `ndus` is env-only** — `/setcookies` and cookie jars do NOT
  activate it. 1DM content links extracted on moon's phone are IP/session-
  locked — page links work for the bot, extracted content links don't.
- **FileSnag resolve is slow/variable (~1 s to ~31 s)** and downloads can
  crawl (~50 KB/s observed once). That is the fallback, not a bug.
- **Never write `/*` inside a Kotlin comment** (nests, unclosed comment) —
  not this repo's language, but the rule travels: check comment nesting
  when touching any language with nested block comments.
- **No backticks in `git commit -m "..."`** — bash executes them and the
  words vanish from the message. Use plain words or `git commit -F`.
- **Koyeb has no documented metrics/egress endpoint** — the bot's own
  bandwidth counter is the source of truth.
- **Stream seeks:** per-chunk fetch only (`_stream_window`, one chunk per
  `stream_media` call, 20 s timeout, 4 attempts). Long seeks in mpvRx are
  the ground-truth test; the Download link played locally is the fallback.

## Testing

- `python -m py_compile` every touched module.
- Web pages: extract `PAGE_HTML`'s `<script>` and run `node --check` on it;
  assert the page has no external refs and the paste box is above the
  explanation.
- End-to-end: run `make_app()` on a test port with a fake bot client
  (records `send_video`/`send_document`/`send_message`, stubs `get_chat`)
  plus a tiny local HTTP server serving a small file — submit → poll status/
  jobs → done, fake bot received the file, job dir cleaned. Bad token → 410,
  bad URL → 400.
- Do not run internet probes that depend on proxy credentials; local
  aiohttp servers are unaffected and are the reliable test surface.
- **Handler registration is tested, not assumed.** After ANY change
  to a plugin file (especially moving functions in uploader.py),
  run `test_v1453.py`: it builds a real Client, loads the plugins,
  and asserts every handler is registered and no helper is. A
  decorator that lands on the wrong function kills the feature
  silently — no error reaches the user (v1.44.0–v1.45.2: plain
  links dead for two days because the entry-point decorator sat
  on _run_links, then _job_label, instead of url_handler).
- Check `git status` before committing; never commit secrets, `data/`
  runtime files, or `__pycache__`.

## Current status (2026-12-27) — v1.51.44

- PHOTO_EXT_INVALID fix (Discord images): sender sniffs real
  image format; JPEG/PNG pass (renamed if ext lies), webp/avif/
  bmp convert to JPEG, unreadable sends as document. Single +
  album paths. Tests test_v1554 9/9.

## Current status (2026-12-17) — v1.51.43

- MongoDB back beside Upstash: DB_URI set = Mongo first
  (old sudo/usage/cookies/settings collections), unreachable
  or unset = Upstash fallback, else local files. motor back
  in requirements. /status storage line names the backend.
  Tests test_v1553 10/10.

## Current status (2026-12-16) — v1.51.42

- HF Space Adak2b5/Strom DISABLED 2026-12-16 (content
  policy; rootel too). Moving back to old Koyeb free nano.
- v1.51.42 LOW_RESOURCE=1 mode: MAX_JOBS 1, browser engine
  off, unzip caps 700MB/1.2GB/500 files, collect 1.2GB,
  split total 2GB. Dockerfile.koyeb skips Chromium.
  Tests test_v1552 4/4, test_v1453 17/17.

## Current status (2026-12-10) — v1.51.41

- v1.51.41: single ffmpeg connection throttled ~170 KB/s;
  LuluStream HLS segments now download 8-parallel, localised
  playlist + key remuxed by ffmpeg, single-connection
  fallback kept. Tests test_v1551 5/5, test_v1453 17/17; live parallel download 55.7 MB in 28.6s sandbox, duration verified, file deleted.

## Current status (2026-12-10) — v1.51.40

- v1.51.40: ffmpeg progress reported seconds as bytes
  (210s video showed 210 B at 3 B/s); now total_size bytes
  against approx_size. Tests test_v1550 4/4, test_v1453 17/17.

## Current status (2026-12-10) — v1.51.39

- v1.51.39: tnmr CDN 403s yt-dlp fetcher even with UA/
  Referer/impersonation; LuluStream HLS now downloads via
  ffmpeg with browser headers (ffprobe verified live).
  Tests test_v1549 3/3, test_v1453 17/17.

## Current status (2026-12-10) — v1.51.38

- v1.51.38: raw tnmr CDN m3u8 links are IP-locked (403);
  file code from path routes through LuluStream panel for a
  fresh playlist. Tests test_v1548 4/4, test_v1453 17/17.

## Current status (2026-12-09) — v1.51.37

- v1.51.37: PornHub still gated with 20 cookies sent;
  pornhub.net/.org mirror pages + embeds added to stack.
  Tests test_v1547 2/2, test_v1453 17/17.

## Current status (2026-12-09) — v1.51.36

- v1.51.36: PornHub logged-in cookies still failed; www page
  + embed now tried before country subdomains, age cookie
  value corrected, error reports installed-cookie count.
  Tests test_v1546 5/5, test_v1453 17/17.

## Current status (2026-12-09) — v1.51.35

- v1.51.35: XNXX retries alone still failed from HF; retry
  queue now also walks xnxx.tv mirror + embedframe page.
  Tests test_v1545 4/4, test_v1453 17/17.

## Current status (2026-12-09) — v1.51.34

- v1.51.34: XNXX intermittently serves a 404/no-stream page
  variant for the same video; resolve retries 5x with rotating
  UAs and caches success 180s so download reuses it. Tests
  test_v1544 5/5, test_v1453 17/17.

## Current status (2026-12-09) — v1.51.33

- v1.51.33: XNXX page variant without HLS fell back to
  canonical page (yt-dlp 404). Now mp4 high/low fallback,
  honest error if no stream link. Tests test_v1543 3/3.

## Current status (2026-12-09) — v1.51.32

- v1.51.32: XNXX yt-dlp canonical page fetch 404s from HF;
  download HLS direct from player data, normal /video- pages
  matched too. Tests test_v1542 3/3, test_v1453 17/17.

## Current status (2026-12-09) — v1.51.31

- v1.51.31: XNXX /search-video/ share links — yt-dlp pattern
  misses them; link 301s to canonical /video-<id>/ page.
  xnxx.py follows redirect, yt-dlp downloads canonical.
  Tests test_v1541 5/5, test_v1453 17/17.

## Current status (2026-12-09) — v1.51.30

- v1.51.30: PornHub custom extractor. yt-dlp dies from HF IP
  with Redirection detected (age/region gate redirect);
  sandbox resolves fine. Stack: country subdomains
  de/fr/es/it/nl/pl/cz/jp/br/mx/www video page, then embed,
  parse mediaDefinitions, expand get_media, best direct MP4,
  HLS last; installed pornhub cookies ride along. Tests
  test_v1540 9/9, test_v1453 17/17. Moon retest pending —
  country-subdomain bypass unproven from HF.

## Current status (2026-12-06) — v1.51.29

- v1.51.29 (moon pick): multi-link caps split — direct image
  links 50/message, other links 10, mixed keeps both quotas,
  order preserved. _cap_specs in uploader. Tests test_v1539
  6/6, test_v1453 17/17.

## Current status (2026-12-06) — v1.51.28

- v1.51.28 (moon, 2026-12-06): 7 KB page identified as
  AGE-VERIFICATION gate by bot-server IP country; all www
  retries gated. Fallback stack: installed eporner cookies
  (logged-in session passes gate; /setcookies Other site
  eporner.com), /dload/ on www+fr/de/jp/pt/es/pl/ph
  subdomains, xhr CDN src, then uploader Telegram-server
  fetch of /dload/ URL (info telegram_fetch_url, ~20 MB cap,
  dest/send-as honoured, collect mode excluded). Tests
  test_v1538.py 5/5, test_v1453 17/17. Moon to re-send link;
  if Telegram fetch also gated, cookies are the remaining way.

## Current status (2026-12-06) — v1.51.27

- v1.51.27 (moon retest, 2026-12-06): /dload/ route reached a
  file but it was a 7 KB HTML page saved as .mp4 — some www
  backends intermittently answer /dload/ with a page instead of
  the 302 (reproduced in sandbox: 7190-byte HTML once, 302
  other times). Eporner download now verifies MP4 ftyp header
  + size, deletes fakes, retries up to 5x with fresh resolve;
  honest HostError after that. Tests test_v1537.py 6/6,
  test_v1453 17/17. Moon to re-send link.

## Current status (2026-12-06) — v1.51.26

- v1.51.26 (moon retest, 2026-12-06): eporner CDN still timed
  out with IPv4 forced — that cluster drops HF IPs, IPv6 theory
  dead. All xhr device variants return same c50-ca host; host
  swaps hit wildcard vhost (301 to www, 404). Working alternate:
  site Download route www.eporner.com/dload/<id>/<height>/
  <videoFID>-<height>p.mp4, 302 to fr CDN clusters, 206 range
  verified live. resolve() now returns dload URL (xhr only for
  heights + videoFID). Tests test_v1536.py 4/4, test_v1453
  17/17. Moon to re-send link; if fr cluster also drops HF,
  next route is Telegram-server fetch (20 MB URL cap).

## Current status (2026-12-05) — v1.51.25

- v1.51.25 (moon retest, 2026-12-05): eporner resolve worked
  but CDN connect timed out from HF (vid-s3-c50-ca-cdn).
  CDN host publishes AAAA; aiohttp has no happy-eyeballs
  fallback. direct.py download_file/parallel/single gained
  force_ipv4 (TCPConnector family AF_INET, default off);
  eporner download passes force_ipv4=True. Tests
  test_v1535.py 8/8, test_v1453 17/17. Hypothesis, not proven:
  if IPv4 endpoint also drops HF, next step is alternate-host
  research. Moon to re-send link.

## Current status (2026-12-05) — v1.51.24

- v1.51.24 (moon, 2026-12-05): eporner video pages fixed.
  yt-dlp died "Unable to extract hash" on the bot server (main
  page served to datacenter IP has no player hash), gallery-dl
  only covers eporner galleries, scrape/browser found nothing
  usable (JSON-LD contentUrl is a 403). New
  core/extractors/eporner.py registered in site_registry:
  embed page carries player.hash, hash scrambled to base36
  chunks, GET /xhr/video/<id> sources, best MP4 height (HLS
  fallback), signed URLs IP-minted so resolve+download on bot.
  Galleries not matched. Live-verified with curl on moon's link
  (embed hash, xhr available, 480/360/240p); unit tests
  test_v1534.py 12/12, test_v1453 17/17. Device proof pending:
  moon re-sends the eporner link.

## Current status (2026-12-05) — v1.51.23

- v1.51.23 (moon, 2026-12-05): Instagram post chain speed.
  Moon's share-link retest reached the IG post but took ages:
  silent yt-dlp carousel metadata pass first, then gallery-dl
  (30s timeout), then yt-dlp again, then browser scrape on the
  login wall. Now gallery-dl runs FIRST for /p/ posts, carousel
  pass is the labelled fallback, and scrape/browser is skipped
  for IG posts entirely. The underlying failure that day was
  Instagram refusing the server (gallery timeout, yt-dlp API
  not granting access) — fresh IG cookies via /setcookies are
  moon's next step. Tests test_v1533.py 5/5, test_v1453 17/17.

## Current status (2026-12-05) — v1.51.22

- v1.51.22 (moon, 2026-12-05): Google Images share links work.
  Long-press Copy link now gives an encrypted-tbn thumbnail link
  (low quality — moon explicitly rejected thumbnail support, do
  not add it). The preview Share -> Copy route gives
  share.google/<code> (or share.google/images/<code>), which
  every engine answered Unsupported URL / captcha. New
  core/extractors/google_share.py: share.google and
  google.com/imgres links resolve to {image_url, source_url} —
  imgres from its imgurl/imgrefurl params, share links by
  fetching Google's result page once and reading og:image
  (content-first meta order) plus the most-repeated external
  href as the source page. Uploader flow downloads og:image
  when it really is an image (extension from mime, so it lands
  as a photo); when og:image only redirects to the source page
  (Instagram lookaside does), the source page goes through the
  normal chain (IG post -> carousel/gallery). Verified against
  moon's live share link (IG source C8bU6nyyCYa) parser-side;
  tests test_v1532.py 17/17, test_v1453 17/17, test_v1531
  fails only its version pin. Device proof pending: moon
  re-sending the share link (IG source may still need his
  Instagram cookies).

## Current status (2026-12-02) — v1.51.21

- v1.51.21 (moon, 2026-12-02): per-link `-ud` argument. Writing
  `-ud <link>` uploads that link's files as plain documents,
  overriding the sender's whole "Send URL uploads as" setting
  for that link only; in a multi-link message it binds to the
  next link only (the flag must stand alone and sit directly
  before the link — `-ud` inside a URL or in prose never binds,
  and a flag before a t.me link is spent on it). Duplicate link
  sent both ways: `-ud` wins. Implementation:
  `_extract_link_specs` in plugins/uploader.py returns
  (url, force_document) pairs; the flag threads through
  `_run_links`/`_dispatch`/every flow into `_deliver`, and is
  stored in every pending picker (quality, Terabox, gdflix,
  unzip) so a button tap keeps it; core/unpackrun +
  core/zipbrowse carry it for archives. Sender gains
  `document_all` (stronger than the setting's force_document,
  which only demotes videos): every resulting file of a `-ud`
  link — video, photo, audio — goes out as a document, in
  order, no photo albums. Also works with `/browser -ud <link>`
  and `/gallery -ud <link>`. Collection mode ignores it (files
  go into the zip). Help text updated (plugins/start.py).
  Tests: test_v1531.py 24/24 (parser, sender, deliver, pickers,
  callbacks, archive unpack, zip browser); test_v1453 17/17;
  test_v1524/v1526/v1480 fail only their version pins.
  NOTE: deploying v1.51.21 also deploys v1.51.19/v1.51.20
  (OnlyFans/Fansly, dormant without moon's cookies/token) —
  the Space was still on v1.51.17 before this.

## Current status (2026-11-28) — v1.51.20

- v1.51.20 (moon, 2026-11-28): DRM answer + a segment fix in the
  OnlyFans extractor. Moon asked "does it download free drm
  videos?" — no: a DRM video is locked even when it is free to
  watch, the browser plays it encrypted and the bot has no key
  (no CDM). But his question caught a real flaw: the collector
  kept a streamed video's segments (.ts/.m4s), so a non-DRM HLS
  video would have arrived as the clean file PLUS a pile of clips,
  and a DRM one as encrypted garbage while yt-dlp failed on the
  manifest. Now `_without_segments` drops every segment when a
  manifest is present (same-directory fragments, plus any .ts/.m4s
  anywhere) and only the manifest goes to yt-dlp — which fails
  plainly on DRM. A second bug in the same pass: the 30 KB size
  filter dropped the manifest itself (a playlist is a few hundred
  bytes of text), so a streamed video would never have reached
  yt-dlp at all — manifests are now exempt from the size filter.
  Tests: test_v1520.py 5/5 (DRM post, cross-domain HLS segments,
  direct video untouched, collect+drop), test_v1529.py still 25/25.

## Current status (2026-11-28) — v1.51.19

- v1.51.19 (moon, 2026-11-28): OnlyFans + Fansly the SIMPLE way —
  cookies, not DevTools secrets. Moon pushed back on v1.51.18
  ("why you build something like it! build something simple, like
  work with cookies?") and he was right: the OF-Scraper route needed
  four values out of DevTools. It was reverted before it ever
  deployed (never ran live on the Space).
  - **OnlyFans: new `core/extractors/onlyfans.py`.** The bot opens
    the post in its headless browser with the owner's cookies.txt
    (installed with /setcookies, auto-detect files it as the
    onlyfans.com jar) and downloads the photos/videos the page
    loads. The page's own JavaScript does the API signing, so the
    bot never has to — no x-bc, no user_agent, no secrets at all.
    Single post links only (onlyfans.com/<id>/<user>); profiles
    refused. Network log first (content-type + size, avatars and
    icons filtered out under 30 KB), DOM as fallback; direct files
    via download_file, HLS/DASH via yt-dlp. A human check fails
    fast with that message; DRM videos fail plainly (the browser
    plays them encrypted).
  - **Fansly: no new extractor.** gallery-dl already handles it —
    but its Fansly needs the API token (localStorage, not a
    cookie), so no cookies.txt can carry it. gallery_engine now
    passes it as `-o extractor.fansly.token=...` when
    FANSLY_AUTH_TOKEN is set. Verified: a fake token reaches the
    API (401 from apiv3.fansly.com) and without one gallery-dl
    only warns "No 'token' provided". One secret, no UA needed.
  - **Cookie-jar bug found and fixed** (`core/cookies.py`):
    auto-detect filed a custom jar under the registrable part
    ("onlyfans") but platform_for_url() matches by domain — so an
    OnlyFans cookies.txt would have been installed yet silently
    unreachable. fallback_platform() now returns the full base
    domain ("onlyfans.com"), so the jar is keyed by domain as the
    code always intended (cookies/onlyfans.com.txt).
  - **RedGifs + DarkFans verdicts from v1.51.18 stand:** RedGifs
    needs no new code (yt-dlp + gallery-dl already handle it;
    gallery-dl pulled a real 26 MB file in the sandbox). DarkFans
    has no open extractor — honest no, not built.
  - Tests: test_v1529.py (matching + cookie gate, jar install
    round-trip, Netscape -> Playwright cookie parse, media filter,
    gallery-dl Fansly command, full browser run against a local
    test page with real Chromium). Registry check: OF url ->
    onlyfans module with the jar, None without; Fansly/RedGifs/
    YouTube -> None (not shadowed).
  - Deploy order: the code ships first (dormant without the jar /
    token); moon installs the OnlyFans cookies with /setcookies
    and adds the one FANSLY_AUTH_TOKEN secret, then the Space is
    pushed — the live test is a real OF post link + a Fansly post.

## Current status (2026-11-28) — v1.51.18

- v1.51.18 (moon, 2026-11-28): OnlyFans + Fansly via OF-Scraper —
  BUILT, TESTED, PUSHED, NEVER DEPLOYED, REVERTED in v1.51.19.
  Moon's call: the four DevTools secrets were too much work; the
  cookie route replaced it. The code lives in git history
  (26cd3bb) if it is ever needed again. RedGifs/DarkFans findings
  from that round are kept in the v1.51.19 entry above.

## Current status (2026-11-28) — v1.51.17

- v1.51.17 (moon, 2026-11-28): MongoDB is gone — the bot's database
  is now Upstash Redis. Moon asked for a working DB after MongoDB
  kept failing; the root cause (found 2026-11-18) is HF's egress,
  which allows only ports 80/443/8080 while Atlas needs 27017, so
  Mongo could never connect from the Space. Upstash talks over its
  REST API (plain HTTPS, port 443), so it works from HF.
  - Account + database: Upstash account moonagent2@botsinbox.com
    (the agent's inbox; moon set the password on the secure card,
    the verification code came from that inbox via the BotsInbox
    reset dance). Database `all4url`, region us-east-1, Free plan
    (500K commands/month, 250 MB, 10 GB bandwidth, $0, no card).
    The bot reads UPSTASH_REDIS_REST_URL + UPSTASH_REDIS_REST_TOKEN
    from the Space secrets — moon adds both (values in the file
    handed to him; the token never goes in chat or the repo).
  - Implementation: core/db.py rewritten on the REST API (aiohttp,
    GET/SET, 10 s timeout, never raises — any failure falls back
    to the local files). Same public function signatures, so no
    caller changed: init() PINGs, enabled(), schedule(), close(),
    load/save sudo ids, load_usage()/inc_usage() (dotted paths,
    read-modify-write — the REST API has no $inc), load/save
    cookies, load/save settings. Four JSON keys: a4u:sudo,
    a4u:usage, a4u:cookies, a4u:settings (one GET/SET each, values
    POSTed as the body so big cookie jars never travel in the URL).
    motor dropped from requirements.txt. Storage labels in
    webapp.py + start.py now say "Upstash Redis". Stale Mongo
    comments in stats/sudo/cookies/backup/settings/destination/
    main updated to Redis.
  - Verified: test_v1527.py 39/39 (fake REST transport: init,
    sudo/usage/cookies/settings round-trips, dotted increments,
    transport-error and disabled-backend behaviour, real _http
    against a dead loopback port). Live end-to-end against the
    real database from the sandbox (init + all four round-trips,
    then all four keys deleted, dbsize 0). Regression: v1453 17/17;
    older suites fail only their version checks.
  - Traps: the first token the browser copied had one extra `A`
    (gQ + 8 As instead of 7) and the database answered WRONGPASS —
    always verify a copied token with a real PING before trusting
    it. The sandbox egress proxy breaks aiohttp TLS unless the
    session passes trust_env=True (curl works without it); the bot
    on HF needs no proxy, so db.py passes none.
  - Device proof pending: after moon adds the two secrets and this
    deploys, /status should show "Upstash Redis", and sudo/usage
    should survive a redeploy. The Atlas M0 cluster is still
    auto-paused (data retained) — irrelevant now, leave it.

## Current status (2026-11-28) — v1.51.16

- v1.51.16 (moon, 2026-11-28): /upzip — collect links into one
  zip (his 2nd idea). `/upzip` opens a session: every link he
  sends afterwards is downloaded through the normal chain and
  appended to one zip instead of being sent to him. A status
  message in the chat shows what was added (name, type, size),
  the file count and the total size, with 🌐 View files (the
  temporary page), 📦 Send as zip and 🗑 Discard buttons. The
  page lists the live contents with totals, a Refresh button,
  and the same Send/Discard. Send as zip sends the zip (split
  into parts past the 2 GB cap, like any big file) and ends the
  session — the page dies with it. Discard throws it away.
  Sending /upzip again re-shows the session (fresh status
  message + fresh page link). One session per user; a failed
  link is named on the status and the rest keeps going; a file
  that would push the zip past 19 GB (just under the splitter's
  20 GB cap) or that the disk can't hold is refused, not added.
  - Implementation: core/collect.py (session, ZIP_STORED appends
    with duplicate-basename dedupe, status text/markup, HMAC
    token with a 24 h expiry, page + entries/send/discard
    routes; the page reads the live zip's central directory on
    every load so it is never stale). plugins/upzip.py (the
    command + the collect: callback). The choke point is
    uploader._deliver(): every download flow's unpack-prompt +
    send pair now runs through it — with a session active it
    appends the paths to the zip and returns, skipping the
    prompt and the send; without one it behaves exactly as
    before (prompt/announce flags keep the gallery/carousel
    flows' old silence). Picker skips while collecting: the
    yt-dlp quality picker (best goes straight in) and the
    gdflix Telegram-link choice (download straight in) — the
    Terabox multi-file picker is a real file choice, so it
    still asks and the pick is collected. Picker callbacks
    (format/gdflix) flow through _deliver, so a pick made
    mid-session is collected too. Own /u/ links sent during a
    session are also collected (the single-use token is only
    consumed once the file lands in the zip). The page's
    Send/Discard need the session owner's Telegram signature
    (validate_init_data, user_id == session user — not
    OWNER_ID, so a sudo user's own session works). A session
    survives nothing: a restart wipes it and the zip, like a
    pending unpack picker.
  - Tests: test_v1526.py 38/38 (token round-trip/tamper/expiry,
    start + reshow, appends + dedupe + totals + refusals, page
    200/410, entries 403 for a non-owner, page send end-to-end
    with a fake sender, discard, chat buttons, _deliver divert
    vs normal send vs archive prompt, yt-dlp divert + picker,
    _dispatch ask_format flag both ways). Page JS passes
    node --check. Regression: v1453 17/17 (now pins upzip_cmd +
    collect_callback), v1480 22/23, v1490 19/20, v1500 37/38,
    v1516 43/44, v1517 23/24, v1518 23/24, v1520 13/14,
    v1522 11/12, v1523 11/12, v1524 33/34, v1525 8/9 — each
    failing only its pinned version check (expected). Two bugs
    caught in testing: the page auth checked fields["id"] where
    validate_init_data returns "user_id" (403s), and reshow
    passed a bare id to delete_messages where the fake (and
    zipbrowse) takes a list. Device proof pending: /upzip, send
    2-3 links, watch the status update, open the page, Send as
    zip — the zip arrives and the page dies.

- v1.51.15 (moon, 2026-11-28): on-demand video thumbnails in
  the zip browser — "Yeah add it!". Videos showed only 🎬 in
  v1.51.14; now tapping a video's 🎬 grabs one frame with
  ffmpeg (~1s in, the sender's own _make_thumb) and shows it
  in place, and tapping the frame opens it full-size like an
  image preview. Frames are made ONLY on tap — never up front
  for the whole zip, which would make the page sit there
  extracting and frame-grabbing every video before showing
  anything. The frame is Pillow-downscaled to 320 px and cached
  on disk (job_dir/.vthumbs), so a second tap serves the cache.
  The video itself is extracted only while ffmpeg runs and
  deleted right after (the generator deletes its yield on
  close anyway — the frame is made before the generator is
  closed). A video with no frame (corrupt, audio-only) keeps
  its 🎬 and never retries. Route: GET
  /api/zip/{token}/vthumb/{idx} (token bearer, like the image
  thumb). Link lifetime, confirmed in code for moon's question:
  the page dies the moment he hits Send (the send endpoint
  drops the record first, so entries/thumbs/files/send all
  answer 410 from then on) and at most 1 hour after the picker
  appeared (token expiry + UNZIP_TTL prune) — exactly what he
  asked for, no change needed.
  - Tests: test_v1525.py 9/9 (real 2s mp4 via ffmpeg: frame is
    a JPEG, second tap serves the cached bytes, extracted video
    gone after the frame; fake mp4 -> 404, non-video -> 404,
    bad token -> 410, page carries the tap hook). Regression:
    v1524 33/34, v1480 22/23, v1523 11/12 — each failing only
    its pinned version check (expected); v1453 17/17. Caught
    while testing: the first edit swallowed api_file's def line
    (its body sat as dead code inside api_vthumb) — restored,
    and v1524's file-serve check proves it. Device proof
    pending: tap a video's 🎬 on the browser page, the frame
    appears; tap the frame, it opens full-size.

- v1.51.14 (moon, 2026-11-28): zip file-manager page — "Yeah and
  i liked all your suggestions too". Moon's idea: the chat picker
  is fine for a few files, but tapping through 100+ zip entries
  one by one is painful. A "🔍 Browse files" web_app button on
  the picker opens a temporary page inside Telegram that shows
  the archive like a file manager — thumbnail, name with
  extension, size — with search, sort (name/size), collapsible
  folder tree, quick-select (Images/Videos/Subtitles), Select
  all shown / None, a live "N files · X total" line, a warning
  when a picked file is over Telegram's split cap, tap-an-image
  full preview, and two ways out: "Send selected" (the usual
  one-by-one unpack) and "Send as new zip" (re-pack just the
  picks into one stored zip, folders kept).
  - core/zipbrowse.py: HMAC-signed 1-hour token carrying the
    PENDING_UNZIP job id (same shape as core/linktoken.py);
    routes GET /zip/{token} (page), POST /api/zip/{token}/entries
    (initData + owner), GET thumb/{i} and file/{i} (the token
    itself is the bearer — img tags can't carry initData),
    POST send {indices, mode} (initData + owner). The record IS
    the PENDING_UNZIP job dict (same object, no second copy):
    the picker registers it, the page reads it, the run drops
    it. The send endpoint marks web_started, deletes the picker
    message, and schedules the run — a later chat tap is
    refused ("Already sending from the file browser.").
    Thumbnails are Pillow-downscaled JPEGs (320 px; the original
    is served when Pillow is missing — the Space has it via
    requirements.txt). The page is Telegram-theme styled like
    the panel. The Browse button only appears when BASE_URL is
    set; without a public URL the page is unreachable.
  - core/unpackrun.py: the picker's go/asis run body moved here
    unchanged (register, per-file sends, summary, fallbacks,
    cleanup) so the page starts the exact same run; the callback
    is now a thin wrapper. New mode "rezip": extract the picks,
    pack them into "<stem>-selection.zip" (ZIP_STORED — the
    files are media, deflate would only burn CPU), send it via
    send_files_split (so an oversize selection still splits).
    Gotcha found while testing: iter_extracted deletes the file
    it yielded on the next extraction AND on close — so the
    rezip stages each file (move to a stage dir, arcname kept
    from the entry's own folder path) before closing its
    generator, and _extract_one copies the bytes to a stable
    path before closing. The rezip checks disk room for twice
    the selection (extracted files + the new zip) and refuses
    with a plain message when it doesn't fit.
  - Tests: test_v1524.py 34/34 (token round-trip/tamper/expiry,
    browse URL, picker button + prompt text, page 200/410,
    entries payload incl. kinds/folders, 401/403, thumbnail
    JPEG magic, file serve, web send end-to-end with only the
    picked files + summary + picker deleted + token dead after,
    chat-tap-after-web-run refused, rezip end-to-end with the
    selection zip's contents verified). test_v1480's summary
    checks updated to unpackrun._summary (same text, new home);
    its go/asis end-to-end runs still pass through the moved
    code. Live-scale check: 61 entries across 12 folders,
    poster thumbnail a real 1749-byte JPEG, 10-file rezip kept
    folder paths. Regression: v1453 17/17; v1480 22/23, v1490
    19/20, v1500 37/38, v1516 43/44, v1517 23/24, v1518 23/24,
    v1519 10/11, v1520 13/14, v1521 7/8, v1522 11/12, v1523
    11/12 — each failing only its pinned version check
    (expected). (v1521 needed /tmp/test1.png re-created — the
    file was made in the v1.51.11 session and /tmp was wiped
    since; not a code failure.) Device proof pending: moon
    sends a zip, taps Browse files, picks from the page, and
    sends — both modes.

- v1.51.13 (moon, 2026-11-27): progress bar back on split-file
  uploads — "Yes, fix it". Moon's screenshot of a 2.62 GB split
  upload showed only "Uploading… / 2.57 GB downloaded / Speed:
  3.53 MB/s": no bar, and "downloaded" mid-upload. Root cause
  (core/sender.py send_files): total_all was only added up when
  progress_cb was given; the uploader flow passes job=job with
  no progress_cb, so the document-album branch built
  _media_group_progress with total 0 and progress_text fell
  into its no-total branch. Fix: sizes/total_all are computed
  whenever there is any progress target (progress_cb or
  group_editor), and sent_bytes keeps accumulating across
  groups for a job-only run, so a second group's bar continues
  instead of restarting at 0. The no-total branch of
  progress_text (core/utils.py) now says "transferred" instead
  of the hardcoded "downloaded" — neutral for uploads and
  downloads alike. Verified live-scale through the real
  send_files path with two sparse parts totalling 2.62 GB:
  mid-upload text shows the bar + 87.2% + "2.13 GB / 2.44 GB"
  (bot units are GiB), no "downloaded", final 100.0%. Tests:
  test_v1523.py 12/12 (fake client + job: 2-part bar, 12-part
  two-group cumulative, progress_cb regression, single-file
  regression, "transferred" wording). test_v1453 17/17;
  v1480 22/23, v1516 43/44, v1522 11/12 — each failing only
  its pinned version check (expected). Device proof pending:
  a real >2 GB split upload shows the bar + percent + X / Y
  and a single-file upload bar still works.

- v1.51.12 (moon, 2026-11-27): YouTube bot-check fallback —
  "add it too". When a YouTube download or extract fails with
  the bot-check wall ("Sign in to confirm you're not a bot") or
  a 403, the engine retries ONCE with no cookiefile and with
  YouTube's JS-less clients only (extractor_args youtube
  player_client ["ios", "visionos"]). This EXTENDS the v1.51.5
  cookieless-403 retry in _download_sync (which retried with
  default clients) and adds the same fallback to extract_info
  (probe_live + quality picker hit the same wall). The forced
  list lives ONLY on the retry: v1.51.3 forced JS-less clients
  globally and v1.51.4 reverted it, because yt-dlp silently
  drops those clients when a login session is present — the
  retry drops the cookies AND forces the clients together.
  The retry no longer needs cookies to have been present (the
  forced clients are the new value). Verified: "ios" +
  "visionos" are real clients in yt-dlp 2026.10.26 (visionos is
  THE JS-less client); the exact retry options extract a real
  video live (48 formats, 251 audio present); the bot's real
  download path fetched a 5.1 MB mp3 live from the sandbox.
  Tests: test_v1522.py 12/12 (fake YoutubeDL: retry triggers,
  cookies dropped, clients forced, other errors don't retry,
  extract_info same fallback, base opts force nothing).
  test_v1453 17/17; v1521 7/8 fails only its pinned version
  check (expected). Device proof pending: a YouTube link that
  fails with the bot-check on the live bot, plus a normal
  cookie-based download still working.

- v1.51.11 (moon, 2026-11-26): /imghost had no working host.
  Both broke at once, different reasons, both verified live:
  Catbox is UP for normal users but its API times out from the
  bot's server AND from here — it won't connect from a datacenter
  IP at all; freeimage.host is reachable but its public API key
  is dead — 400 "You have been forbidden to use this website"
  (Chevereto code 103), reproduced from here with the same key.
  New first host: **uguu.se** — a real upload from here returned
  a working d.uguu.se link that serves the image. Order is now
  uguu.se → Catbox → freeimage.host (the last two stay as
  fallbacks in case they recover; freeimage works again if
  FREEIMAGE_KEY is set to a live key). Connect timeout tightened
  30 s → 15 s so a dead host can't hold the command up. 0x0.st
  has uploads switched off ("AI botnet spam", no ETA) and
  telegra.ph wouldn't connect either — neither is in the
  rotation. Tests: test_v1521.py 8/8 (uguu/catbox/freeimage reply
  shapes against a fake server, fallback order, all-down error).
  test_v1453 17/17; v1520 13/14 fails only its pinned version
  check (expected). Device proof pending: moon replies /imghost
  to an image → expects a d.uguu.se link.

- v1.51.10 (moon, 2026-11-26): three things off one screenshot
  of a /live -s 10 recording. (1) The Stop button was missing
  under the status message — the post-send edit_reply_markup
  attach never rendered, twice, on two sites (Kick, Stripchat),
  while buttons attached AT SEND time (job Stop rows, picker
  buttons) always show. Diagnosis: the library path checks out
  (the edit_text sentinel preserves markup; the raw EditMessage
  carries the markup), so the separate attach edit is the
  suspect — it is gone now. The button rides on the send itself:
  live_cmd claims the slot first, makes the job id, and sends
  the status WITH its markup; _send_segment passes the markup
  into send_files_routed → send_files → send_file (new optional
  reply_markup, single-file sends only; the "saved" destination
  drops it since a user-sent message can't carry a bot
  callback). _finish still clears both buttons at the end.
  (2) "-s 10 but it says 15 min!": when the stop time is shorter
  than a part, the status now says what actually arrives
  ("(15 min each, but this recording stops after 10 min — so
  you'll get one part of about 10 min)"). (3) The timer: the
  status ticked every second, so the watcher edited the message
  every ~5 s for a whole recording just for a clock — moon asked
  if it is heavy (yes, it was: ~720 edits/hour). Elapsed now
  counts in 10-minute steps ("<10 min", "~10 min", "~20 min"),
  so edits drop to a handful an hour plus part arrivals.
  Tests: test_v1520.py 14/14 (status sent with button, same id
  into run_live_job, coarse timer, short-stop wording, part
  markup at send, sender threading); test_v1517 updated to the
  new mechanism, 24/24. test_v1453 17/17; v1480/v1490/v1500 and
  v1518/v1519 fail ONLY their pinned version checks (expected).

- v1.51.9 (moon, 2026-11-26): stripchatlive.com is a Stripchat
  domain too. His link was https://stripchatlive.com/Mohni_love
  and the bot only knew stripchat.com, so probe_live sent it to
  yt-dlp, which answered "Unsupported URL". Verified live:
  stripchatlive.com serves the same model pages (same viewCam
  state — isLive true, status public on the first fetch), so the
  fix is just the HOSTS list (+ www variant). Second finding,
  same night: by the time the fix was probed, Mohni_love's status
  had flipped public → groupShow, and resolve() correctly
  refused her as a paid group show — that refusal is the gate
  working, not a bug. These flip fast; retry when she's back in
  free chat. Tests: test_v1519.py 11/11 (domain list incl.
  lookalike rejection, probe routing, public resolves,
  group-show refused). test_v1453 17/17; v1518 23/24 fails only
  its pinned version check (expected).

- v1.51.8 (moon, 2026-11-26): /live arguments, moon's syntax.
  `/live -t 30 <link>` — each part is 30 minutes (5–60, default
  15); `/live -s 20 <link>` — the whole recording stops after 20
  minutes; both combine (`/live -t 10 -s 30 <link>`). Flags may
  sit before or after the link; a bad value answers with the
  usage instead of starting. The part length rides on the job
  (LiveJob.segment_min) into ffmpeg's -segment_time and the
  status line; the total limit is a deadline the watcher checks
  each poll, ending with a "⏱ Time limit reached" summary (the
  partial last part is finished and sent, like a Stop tap). The
  status line also shows "stops after N min" while a limit is
  set. Tests: test_v1518.py 24/24 (parser incl. edges and
  errors, ffmpeg segment time, status text, deadline watch,
  time-up summary). test_v1453 17/17, test_v1452 19/19; v1517
  22/23 fails only its pinned version check (expected).

- v1.51.7 (moon, 2026-11-25): /live stopping you can actually
  reach. His Kick recording worked (2x 15-min parts) but he saw no
  Stop button, and /cancel did nothing. Root cause, verified in
  code: the Stop button lived ONLY on the status message, which
  scrolls away under the parts as they arrive — and /cancel only
  knew about /batch downloads (its reply, "Cancelling after the
  current item finishes…", was a lie when no batch was running).
  Fix: (1) every part video now carries its own ⏹ Stop recording
  button (lv:stop:<id>, attached in _send_segment from the
  send_files_routed return; a part sent to Saved Messages isn't
  the bot's to edit, so that attach fails quietly), cleared along
  with the status button in _finish; older parts keep their
  button, which still stops the same recording. (2) /cancel now
  stops a live recording too (new live.active_job(), since the
  slot allows at most one) — and answers honestly: "Nothing
  running to stop." when idle, the batch line when only a batch
  runs, both when both run. Help texts updated (/cancel command
  description, /live usage, _BUSY_TEXT, /start help). Tests:
  test_v1517.py 23/23 (markup shape, active_job, lv:stop tap /
  double-tap / stale / non-admin, part-button attach + file
  cleanup, _finish clears both buttons, /cancel live / idle /
  batch / both). test_v1453 17/17, test_v1452 19/19.

- v1.51.6 (moon, 2026-11-25): the multi-link progress bar's two
  flaws, from his screenshots of other bots. (1) Stop buttons are
  Telegram's NEW in-message buttons (Bot API 10.3, Aug 2026):
  each job gets its own small red (DANGER) Stop button right under
  its progress bar, via send_rich_message + RichMessageButton +
  InputRichBlockButtons — verified present in the installed WzGram
  3.1.5, and the raw serialisation carries
  InlineButtonTypeCallback(data=b'jb:stop:<id>'), so the existing
  stop handler needs no change. The old long "Stop <label>" rows
  are gone (they truncated to 22 chars, so two same-link jobs had
  identical buttons). If the rich send/edit fails, the plain text
  + old keyboard is the fallback and the job keeps running.
  (2) The shared message re-posts: a new link, and a finished job
  once its file + notice are out, delete the old message and send
  a fresh one at the bottom (send-first, so a failed send keeps
  the old message). Progress edits between events still edit in
  place. Re-posts are spaced >= 2 s so a 10-link burst can't flood
  Telegram — inside the spacing it edits in place. Tests:
  test_v1516.py 44/44 (blocks shape, raw button bytes, re-post
  order + spacing, finish re-post, both fallbacks, failed re-post
  keeps the old message). Device proof still needed: the render
  on his phone + a tap coming back as a callback query can only
  be proven live — he was told that before building.

## Current status (2026-11-23) — v1.51.5

- v1.51.5 (same night): v1.51.4's probe WORKS — the
  resolution picker appeared (first time tonight) — but the
  download then failed "unable to download video data: HTTP
  Error 403: Forbidden" after a long delay (retries: 10
  stretches any failure out). The same download works from
  the sandbox with BOTH node and Deno v2.9.8 + yt-dlp-ejs,
  so the 403 is Space-specific (logged-in session tokens
  vs the Space IP — undetermined). Two changes: (1) a
  _CollectingLogger on every yt-dlp call captures warnings
  (PO-token / n-sig / cookie warnings) and _wrap_error
  appends the newest 3 to the failure message, so the next
  failure explains itself; (2) download() retries ONCE
  without the cookiefile on a 403 — the cookieless clients
  need no PO tokens. Unit-tested (warning capture, dedup,
  retry only on 403-with-cookies, no retry otherwise).
  Still open: why the Space 403s while the sandbox does
  not; the next failure's attached warnings should say.
- v1.51.4 (2026-11-23) below.

## Previous status (2026-11-23) — v1.51.4

- v1.51.4 (same night): v1.51.3's retest failed with "The
  page needs to be reloaded" — YouTube's own player-response
  reason, still zero formats. Root cause (read from yt-dlp
  2026.10.26 source): when a login session is present yt-dlp
  SILENTLY DROPS visionos/android/ios from the client list
  (they don't support cookies), so the forced list collapsed
  to [tv, web] — both JS-needing, and the Space had no JS
  runtime. There is no client that is both JS-less and
  cookie-supporting, so the real fix is a JS runtime:
  Dockerfile installs Deno v2.9.8 (pinned, checksum-verified,
  yt-dlp's default runtime — no code config needed) and
  requirements.txt adds yt-dlp-ejs (the challenge-solver
  scripts; without it yt-dlp warns "n challenge solving
  failed" even with a runtime). The forced player_client
  list is REMOVED — defaults are correct again with JS.
  Verified in the sandbox: node + yt-dlp-ejs extracts the
  Avengers trailer fine (impersonation + cookies + default
  clients), where every no-JS attempt failed. The live
  retest is still the verdict for the Space (Deno there,
  node here). Notes: nodejs-bin on PyPI is a dead end
  (18.4.0a4 alpha, no node binary lands in the venv bin);
  Debian's nodejs 18 lacks the permission flags yt-dlp's
  node provider passes. The sandbox proxy stalls YouTube
  API POSTs intermittently — a trailer failure here is not
  conclusive; a success is.
- v1.51.3 (2026-11-23) below.

## Previous status (2026-11-23) — v1.51.3

- v1.51.3 (same night): v1.51.2 got further — impersonation
  works, the extractor now reaches YouTube — but the Avengers
  trailer failed with "Requested format is not available".
  Mechanism (read from yt-dlp 2026.10.26 source): with a
  logged-in session yt-dlp picks _DEFAULT_AUTHED_CLIENTS
  (web_embedded, tv_samsung, web) BEFORE the JS-less
  fallback, and web-family clients need a JS runtime to
  unscramble video URLs. The Space has no JS runtime, so
  every format was dropped and the selector matched nothing.
  Fix: extractor_args forces player_client to
  [visionos, android, ios, tv, web] — the first four return
  plain URLs needing no JS; web stays last as fallback.
  Keyed to the youtube extractor only. Verified end-to-end
  through the real engine module (opts + Shorts extraction);
  the trailer itself cannot be tested from the sandbox (the
  proxy stalls on its API page), so the live retest is the
  real verdict. Side findings, not fixed here: (1) every
  YoutubeDL close() SAVES the cookiejar back to the
  cookiefile, so installed jars mutate on every run —
  YouTube expires invalid auth cookies and the save drops
  them; (2) a fake-jar test expiry (1790000000 = Sep 2026)
  was already past, which silently disabled the authed path
  until fixed to 1890000000.
- v1.51.2 (2026-11-23) below.

## Previous status (2026-11-23) — v1.51.2

- v1.51.2 (same night): the v1.51.1 diagnostics paid off
  immediately — the YouTube retry showed "yt-dlp:
  AssertionError", and the cause was MY bug in v1.51.0, not
  the server: the yt-dlp Python API expects an
  ImpersonateTarget OBJECT for the impersonate option, but I
  passed the raw string "chrome". The CLI converts the string
  first; the API does not — YoutubeDL.__init__ calls
  is_supported_target("chrome"), whose bare assert fails with
  an empty AssertionError before any request goes out. So
  v1.51.0/1.51.1 broke EVERY yt-dlp download, all sites, not
  just YouTube. Reproduced exactly in the sandbox (string ->
  AssertionError '', object -> extracts fine). Fix: _base_opts
  now passes ImpersonateTarget.from_str("chrome"), still
  guarded by the curl_cffi + module imports. Verified
  end-to-end through the real engine module: opts carry the
  ImpersonateTarget object and _extract_sync pulls the
  fQfOJRhmDEc Short. The original SSL EOF question is still
  open — impersonation has never actually run on the Space
  yet, so the live retest decides whether it fixes the
  handshake kill.
- v1.51.1 (2026-11-23) below.

## Previous status (2026-11-23) — v1.51.1

- v1.51.1 (same night): v1.51.0's retest failed with a BLANK
  yt-dlp error line — the SSL EOF was gone, but the failure
  carried no message at all, and /updateytdlp showed the Space
  already on 2026.10.26 (same version as the working sandbox
  smoke test, so stale versions are ruled out). A killed
  connection does NOT explain the blank: a local RST-server
  experiment gives full error text in both the urllib and the
  curl-cffi paths, and impersonation + a fake HttpOnly cookie
  jar extracts fine from the sandbox. So this version adds
  diagnostics instead of another blind fix: _extract_sync and
  _download_sync now catch Exception (JobCancelled is a
  BaseException, so cancels still propagate) and wrap it via
  _wrap_error, which puts the exception TYPE in the message
  (a bare failure now shows e.g. "yt-dlp: TransportError"
  instead of "yt-dlp: ") and logs the full traceback to the
  Space logs. Next evidence needed: an Instagram/Reddit link
  on the live bot (decides YouTube-only vs every-site) plus
  the typed error on the next YouTube retry.
- v1.51.0 (2026-11-23) below.

## Previous status (2026-11-23) — v1.51.0

- v1.51.0 (moon's YouTube reports, same day): every YouTube link
  failed from the HF Space with yt-dlp SSL EOF on the API page —
  the TLS handshake itself was killed, before cookies or login
  could matter (both failing videos extract fine from the sandbox
  with no cookies at all). Fix: ytdlp_engine now sets
  impersonate=chrome on EVERY yt-dlp call (moon's call: all
  cookie sites plus normal sites, not YouTube-only), so the
  handshake looks like real Chrome; guarded by a curl_cffi
  import check so a missing dep never breaks downloads.
  Same version: the cookie parser skipped every line starting
  with #, so all #HttpOnly_ login cookies (SID, HSID, ...) were
  invisible — a 5-cookie YouTube file counted 2 and looked
  logged-out. parse_cookies and cookie_names now strip the
  prefix first via a shared _cookie_lines helper. Verified by
  unit checks (parser counts 5, SID found, looks_logged_in
  true; _base_opts sets impersonate for YouTube/Instagram/
  Reddit/generic URLs) plus a yt-dlp impersonate smoke test.
  Live-bot retest still needed: the same two YouTube links,
  then Instagram/Reddit.
- v1.50.0 (2026-11-20) below.

## Previous status (2026-11-20) — v1.50.0

- v1.50.0 (moon's pack link, same day): gdflix works again, plus
  a Telegram-link choice. The site changed since the extractor
  was written (Nov 16): the Instant DL button is JS-driven now —
  it POSTs to /mfile/<id> with the page's own key (per-page, read
  from the page's script, never hardcoded) and an empty Turnstile
  token, and the server answers JSON {url} — a direct
  video-downloads.googleusercontent.com link. The old plain
  instant anchor is gone; the extractor now POSTs first and only
  falls back to the anchor hunt for old-layout pages.
  Three traps found live, all fixed in this version:
  (1) _alive read the whole response body — a server that ignores
  Range and answers 200 with a multi-GB file (googleusercontent
  does exactly this) stalled the probe 20 s per file and blew
  the 45 s resolve budget; it now reads headers only.
  (2) Pack items skipped the size probe (the pack page lists
  each file's size in the link text) so 8 probes can't burn the
  budget. (3) The pack path built file URLs against the INPUT
  origin (gdflix.vip), but the page redirects to new10.gdflix.io
  — a POST to the old host gets a 302, which turns the POST into
  a GET and the server answers HTML instead of JSON; all URLs
  now use ps_request's FINAL host. Media URLs are short-lived
  (one expired within ~25 min, answering 400) — downloads
  always re-resolve fresh (already the _custom_flow design).
  Verified live against moon's pack link: 8 files, 19.38 GB,
  every file with a media URL and a Telegram deep link, in ~3 s.
  Sandbox note: the egress proxy stalls on
  video-downloads.googleusercontent.com (curl hangs there too),
  so the size probe is covered by unit checks + the live curl
  probe, not by a sandbox resolve.
- The Telegram choice (moon's ask): gdflix file pages carry a
  "Telegram Generate" button — a bot deep link (_bot?start=;
  the channel links t.me/gdflix_com / the release-group channel
  are NOT file links). hubcloud returns it as telegram_url
  (single) / per-file (packs). _custom_flow prompts after
  resolve when one exists: "Download the file" vs "Telegram
  link" (packs: "Download all N files" vs "Telegram links",
  noting when only some files have one). The choice callback
  (gdf:<id>:dl / :tg, PENDING type "gdflix") either re-enters
  _custom_flow with offer_telegram=False (fresh job, user_id
  passed explicitly — the callback's message belongs to the bot)
  or just sends the link(s) as a message (no bandwidth check —
  it downloads nothing) and reacts thumbs-up. Only hubcloud
  returns telegram links, so other sites never see the prompt.
  test_v1500.py pins it (38 checks: POST flow, pack sizes,
  redirect origin, fallback, _alive headers-only, the choice
  helper, prompt + both callback branches, stale + non-admin
  taps). test_v1453.py now also pins gdflix_callback as a
  registered handler.

## Current status (2026-11-20) — v1.49.0

- v1.49.0 (moon's pick, same day): split parts go back out as a
  DOCUMENT album (reversing v1.47.0's one-by-one), each part
  captioned with the full rich caption plus just the total
  ("7 parts" — moon's pick: the filename already shows which
  part it is, only the total is new info). Runs chunk at 10
  (Telegram's group cap); a lone part falls through to the
  plain single-file send. The bar is cumulative across the
  group via _media_group_progress (v1.48.0's wrapper, now with
  an `action` parameter so the unzip label rides the group bar
  too); Stop works between groups only — a run of 10 or fewer
  parts can't be stopped mid-upload. test_v1490.py pins it
  (20 checks: album shape, total-only captions, cumulative
  progress, 10+2 chunking, lone part, mixed batch, cancelled
  job, label on the group bar). test_v1470.py's one-by-one
  A-checks now fail BY DESIGN (behavior intentionally
  changed); its _rich_caption B-checks still pass.

## Current status (2026-11-20) — v1.48.0

- v1.48.0 (moon's picks, same day): unzip runs + photo albums.
  (1) The progress bar keeps the filename and file number:
  send_file/send_files/send_files_split/send_files_routed take
  an optional `progress_label` that replaces the generic
  "Uploading…" line; the unzip flow passes "Uploading 2 of 5:
  name…". (2) The extract phase shows "Unpacking file N of M…"
  — the loop is a manual next() so the line is set BEFORE the
  extraction starts (a `for path in gen` only learns the name
  after the file is out). (3) Unzip runs join the shared
  progress message (core/jobs): one line with a Stop button.
  The picker message is deleted once the job registers; the
  tap is answered FIRST (Telegram only waits so long); cancel
  is checked between files and mid-upload via the job, and a
  cancelled run ends with "⏹ Unzip cancelled — sent N of M
  files." via job.fail(). (4) The run ends with a summary as
  its own message via job.finish(text) — "✅ Unpacked x.zip:
  sent 5 of 5 file(s)" (_unzip_summary; counts skipped/failed
  and the bandwidth stop) — instead of the status message just
  vanishing. The as-is path also runs under a job but finishes
  quietly. (5) Photo media groups stream live progress:
  _media_group_progress stitches WzGram's per-file callbacks
  into one cumulative bar (new file detected by a current drop
  or a total change; a fresh wrapper per send attempt, so a
  FloodWait retry can't double-count). test_v1480.py pins it
  (23 checks, incl. a full unzip-callback run against a real
  .zip with a fake client). Split parts as an album was NOT in
  this version (moon's caption pick was still open) — built in
  v1.49.0 after he picked the total-only line.

## Current status (2026-11-19) — v1.47.1

- v1.47.1 (hotfix, moon's report same day): every restricted
  download failed with KeyError 'sendas_restricted'. Root cause
  (latent since the v1.45.x per-user settings refactor, NOT
  v1.47.0): get_send_as("restricted") built the key
  "sendas_restricted" and _get validated it against _VALID,
  which only knows sendas_uploader — the docstring always said
  other features send videos as video, but the code raised
  instead. The restricted plugin is the only caller with a
  feature other than "uploader". Fix (core/settings.py):
  get_send_as returns "video" for any feature without a
  send-as setting, set_send_as ignores those features.
  test_v1471.py pins it (13 checks; the suite fails on the old
  code with the exact KeyError).

## Current status (2026-11-19) — v1.47.0

- v1.47.0 (moon's QA on the live 13 GB transfer.it job, same
  day): split parts now go one by one instead of as a media
  group (core/sender.py send_files) — each part is its own
  message with the full caption (plus a "Part N of M" line)
  visible in the chat, one cumulative progress bar across the
  whole upload, and a Stop that works between parts. CORRECTION
  (2026-11-20, moon's catch): the original reason written here
  was wrong — Telegram DOES accept a caption on every album
  item (each keeps its own), and WzGram reports per-file progress
  for media groups. Refined the same day by moon's screenshot: the
  "no caption under the group" rule is only about photo/video
  grids — for DOCUMENT albums each card shows its own caption
  inline in the chat (.zip.001/.002 album, caption under each
  card). So the caption argument against albums was wrong twice
  over. One-by-one stays the better choice for big splits (one
  cumulative bar + Stop between parts), but not for the reasons
  first written. Every part now carries the caption plus a "Part N of
  M" line and its own live progress bar; the cost is separate
  messages instead of one album. _rich_caption applies the
  clean title ("Show S01E01") to a whole split run too (stem
  must match, mixed batches excluded). The Panel menu button
  lost its emoji (main.py _register_panel_button: "Panel" —
  Telegram already shows its own icon). Photo media groups are
  unchanged (still grouped, still one caption + no live
  progress).

## Current status (2026-11-19) — v1.46.0

- v1.46.0 (moon's ask, same night): transfer.it extractor
  (core/extractors/transferit.py, registered in site_registry).
  transfer.it is MEGA's own transfer service (launched July
  2025) but NOT MEGA Drive: no end-to-end encryption, no MEGA
  Drive links, downloads are plaintext (server-side decrypt).
  The module lists a transfer through MEGA's own API (POST
  f-command, domain=transferit, g.api host with bt7 fallback),
  decrypts node filenames from their AES-CBC attrs blobs
  (pycryptodome, new in requirements.txt; file keys are 8
  words with the attr key XORed, folder keys 4 words as-is),
  and downloads each file from a fresh /cs/g URL with Referer
  transfer.it (302 to userstorage, Range-capable, so the
  parallel downloader applies). Folders download whole, up to
  100 files; dead/expired transfers fail honestly. Verified:
  listed transfer TVaJtqIjRLAI live (one 13.3 GB mkv, attrs
  decrypted to the real name) and a 1 MB Range GET on the
  fresh /cs/g URL answered 206 with a plaintext Matroska
  header. CORRECTION (same night): the assistant's earlier
  claim that a 1DM-extracted transfer.it download URL serves
  MEGA-encrypted bytes was WRONG — the bytes are plaintext and
  the real blocker is the temp URL is IP-bound (HEAD 200, GET
  403 from another machine). MEGA Drive support (megatools)
  would NOT help transfer.it links — different service; still
  shelved, awaiting moon's pick. Live-bot retest pending:
  moon sends the transfer.it link to the bot (13 GB pull,
  transfer.it's free limits unproven).
- TOOL GOTCHA (2026-11-19): the literal MEGA file-host domain
  (mega, dot, nz) in ANY tool argument makes the call fail with
  "this URL could not be accessed" — the runtime tries to fetch
  it and fails. Never write that literal string in file
  contents, edits, exec input, or commit messages; say "MEGA
  Drive" instead. The API hosts (g.api / bt7 under mega.co.nz)
  are fine, and transfer.it URLs are fine.

## Current status (2026-11-19) — v1.45.3

- v1.45.3 (the link hang, SOLVED): plain links were dead since
  v1.44.0 — the entry-point decorator in uploader.py sat on
  _run_links (v1.44.0–v1.44.1) then _job_label (v1.45.0–v1.45.2)
  instead of url_handler, so WzGram called a helper with the
  wrong arguments, logged a TypeError, and dropped the update:
  no reaction, no reply, no job, while every command worked.
  Fixed by moving the decorator onto url_handler. Proof: a real
  Client.load_plugins probe lists url_handler as a MessageHandler
  and no helper; test_v1453.py pins it (17 checks: registration
  of all 44 handlers, filter routing for links vs commands vs
  groups vs strangers) and FAILS on the old code. The v1.45.2
  /status jobs diagnostic stays — it is still the right tool if
  a link ever stalls mid-download. Mega links are still
  unsupported (moon shelved Mega): after this fix they get an
  honest error reply instead of silence.
- v1.45.2 (bot-silence diagnosis, same night): /start was dead
  because HOME_TEXT is 4936 chars — over Telegram's 4096 cap, so
  reply_text raises and the handler dies silently. It was ALREADY
  4859 chars at v1.44.1 (pre-existing, not a v1.45.0 break — moon
  only noticed now because he never uses /start). Fixed by
  trimming HOME_TEXT to 1241 chars (same expandable-blockquote
  shape, one short line per feature); all four SECTION_TEXTS
  verified under 4096 too. /status now shows live jobs +
  free/total job slots (new jobs.snapshot(), Job.started) so the
  next link-hang is visible through the one command that still
  replies. Link hang itself still undiagnosed at that point
  (SOLVED in v1.45.3 — see above: misplaced decorator): ruled out the
  browser scan (BROWSER_TIMEOUT 100 s caps it), the sendlink
  semaphore (try/finally release, no leak), react() (swallows
  all errors), and /health (static string — proves nothing
  about the Telegram side). Space logs need an HF owner sign-in
  (no saved login). A Space restart at ~02:31 IST revived the
  bot briefly (deploy notice + /status + one error reply, then
  silent again). Verified: 19 checks in test_v1452.py.
  NOTE: /tmp test suites get wiped between sessions (v145,
  v145_hosts, v1451 all gone) — suites now also saved under
  ~/workspace/tests-all4url/.

## Current status (2026-11-19) — v1.45.1

- v1.45.1 (moon's ask, same night): restricted downloads now
  default to Saved Messages for the owner (`dest_restricted`
  default "bot" -> "saved" in core/settings.py); URL uploads
  still default to "bot". Sudo users are unaffected — they
  inherit the global "saved" but get downgraded to "bot" by the
  existing owner-only rule, and an explicit per-user choice
  (either side) still wins over the default. Settings files
  written before this carry the old default baked in
  (_save_file persists the whole dict), so _load_file migrates
  them: a stored global "bot" for dest_restricted is dropped
  when the file lacks the _defaults_rev marker (rev 2), a
  stored "saved" is kept, per-user keys are never touched.
  Verified: 19 checks in /tmp/test_v1451.py + the v1.45.0
  suite still 67/67.

## Current status (2026-11-19) — v1.45.0

- v1.45.0 is the WZML-X round-3 batch (moon's picks 1, 3, 5 +
  his redefinition of 2) plus per-user settings and the sudo
  persistence fix (both his asks the same night):
  (1) ONE shared progress message per chat (new core/jobs.py):
  every running URL job is one block (label + progress line)
  with its own ⏹ Stop button (callback jb:stop:<8-hex-id>); the
  message is deleted when the last job finishes. Errors/final
  notices NEVER go into the shared message — job.fail() /
  job.finish(text) send them as their own messages. Pickers
  (Terabox file list, yt-dlp quality, unzip prompt) are their
  OWN messages now; picking registers a fresh job.
  Cancel: Job.cancel() flags, flows check via check_cancelled(),
  JobCancelled is a BaseException on purpose (engines treat a
  plain Exception from a progress callback as retryable).
  yt-dlp aborts via the progress hook, gallery-dl via proc.kill,
  sender via StopTransmission -> None -> JobCancelled, direct
  downloads via the progress callback raising. _dispatch returns
  "cancelled" (no reaction, no failed stat). (2) Archive file
  picker: the unzip prompt lists contents with tap-to-tick
  buttons (unzip:<id>:t:<idx>/all/none), Unpack sends only the
  ticked files (core/unzip.py iter_extracted gains only_names;
  untouched = all, as before; 0 ticked = alert, prompt stays).
  (3) 15 more host resolvers (21 registry sites now): pixeldrain,
  GitHub releases, SourceForge (all three verified live via their
  public APIs), buzzheavier, fuckingfast, lulacloud, krakenfiles,
  solidfiles, upload.ee, 1fichier, uploadhaven (replay-only —
  need one real link each as live proof), racaty/hxfile/devuploads
  (XFS, added to filehosts.py HOSTS). transfer.it (MEGA-backed)
  and mediafile.cc (60s wait, fragile) skipped with reasons;
  OSDN unreachable + WZML-X's own osdn() broken; OneDrive/Yandex
  need moon's real links. Site download() convention gains
  cancel_check=None (yt-dlp modules pass it through; direct
  modules abort via the progress callback). (4) Per-user upload
  settings: dest_uploader / dest_restricted / sendas_uploader
  are per admin (own value, else the shared global, else the
  default); /destination is open to every admin and edits only
  the caller's own; "saved" is owner-only by construction (a sudo
  asking for it, or inheriting a global "saved", gets "bot").
  send_files_routed/send_files_split take user_id; all bot flows
  thread the requester. (5) Sudo/settings persistence: the vault
  now backs up data/sudo.json + data/settings.json as well as
  stats.json (immediately on /addsudo + /destination changes,
  plus on shutdown), settings.json restores on startup, and ALL
  vault backups are sent silently (disable_notification — moon
  asked not to be pinged by them). Verified: 67 checks in
  /tmp/test_v145.py + 102 in /tmp/test_v145_hosts.py (4 live
  checks skipped — sandbox aiohttp TLS; verified live separately
  via curl_cffi). Known gap: the v1.45.0 deploy itself wipes the
  disk BEFORE the new shutdown backup exists, so a sudo added
  under v1.44.1 must be re-added once under v1.45.0 (or put in
  the SUDO_USERS env var for permanence).
- v1.44.1 drops the "Unpacked from …" caption (moon's call):
  /unzip and the file-menu Unpack button now caption each file
  with its OWN clean title (same as the uploader prompt flow
  since v1.44.0). The job summary ("✅ Unpacked N file(s) from
  …") is unchanged — it is a status message, not a caption.
  Bundled parser fix found by the v1.44.1 tests: _EXTENSIONS
  now covers document/text extensions (txt/pdf/nfo/doc/epub/
  json/…), so "readme.txt" cleans to "readme", not "readme txt".
  Verified: 7 checks in /tmp/test_v1441.py (both unpack flows
  end to end with fakes) + parser suite now 35 + v1.44.0 suite
  still 47.
- v1.44.0 is the WZML-X round-2 batch (moon's "Make all" on the
  7-item pick-list; ideas/patterns only, AGPL, no copy-paste):
  (1) clean filenames — new core/filename_parser.py (title/year/
  S-E/quality/clean; hex names yield no title; quality read
  before bracket-strip so [1080p] counts); captions show the
  clean title when the caption was the raw filename, the unzip
  prompt header + entry list show cleaned names, each unzipped
  file goes out under its own clean title. (2) TMDB posters —
  new core/tmdb.py (v4 token preferred, v3 key fallback, no
  token = None before any network, in-memory cache incl.
  misses); sender tries the poster before the frame thumbnail.
  Needs moon's free TMDB key as a Space Secret (TMDB_API_KEY
  or TMDB_ACCESS_TOKEN) — without it, frames as before.
  (3) captions gain a quality bucket + audio/subtitle languages
  from ffprobe (sender._ffprobe now reports has_video/has_audio/
  audio_langs/sub_langs/probed; language map covers 2- and
  3-letter codes). (4) smarter file typing — send_file follows
  the streams, not the extension: image-codec "video" streams
  (mjpeg/png cover art) don't count as video, audio-only files
  send as audio, and a failed probe keeps the extension kind.
  (5) /metadata — new plugins/metadata.py (reply to a video/
  audio file, `key=value | key=value`, ffmpeg stream-copy
  remux; menu is 24 commands now). (6) .rar/.7z unpacking —
  core/unzip.py generalised (archive_kind/is_archive_file/
  archive_info; 7z l -slt listing + 7z e one entry at a time;
  p7zip-full in the Dockerfile; prompt + /unzip + file menu
  all say Unpack now; the `unzip:` callback prefix is kept).
  (7) .txt file of links — plugins/filetolink.py intercepts
  .txt documents (≤1 MB, ≤50 links, one per line) and runs
  them through the shared _run_links helper (url_handler's
  loop, extracted unchanged). Verified: 33 checks in
  /tmp/test_v144_parser_tmdb.py + 47 in /tmp/test_v144.py
  (real ffmpeg fixtures for the ffprobe/language/remux checks,
  mocked 7z for the rar/7z listing + extraction — no 7z binary
  in the sandbox).
- v1.43.0 fixes the season-zip gap (moon's order): a zip link
  over 2 GB used to arrive as .zip.001/.002 parts with NO unzip
  question, because every dispatch flow split first and prompted
  after (and the prompt only fires for a single file). New
  `plugins/uploader.py::_prompt_or_split` asks FIRST: a single
  zip within the unzip caps gets the prompt (the callback's
  send_files_split already splits oversize episodes), anything
  else is split as before — including an over-cap zip, which
  the prompt refuses with a "can't unzip" message first. All
  six dispatch flows use it (direct, custom, terabox, yt-dlp,
  gallery, scrape; joinzip was already prompt-first); gallery
  and scrape gained the prompted-flag + "pending" return so
  _dispatch reports them right. The prompt now LISTS the
  contents (first 10 entries with sizes, "…and N more") from
  a new `zip_info` "entries" key [(name, size)] — `files`
  (names only) is unchanged for existing callers. Verified:
  26 checks in /tmp/test_v143.py.
- v1.42.0 fixes the two sites moon reported on 2026-11-18 (MissAV
  page links, Stripchat live recordings) with two new extractors.
  (1) **Stripchat — the "free model shown as paid" bug is gone.**
  yt-dlp's Stripchat extractor refuses any page whose state still
  carries a `viewCam.show` object. Stripchat keeps the *last* show
  there after it ends, so plain live free models were reported as
  "Model is in a private show" and never recorded (measured on five
  live public models: `isLive=True`, `status="public"`, stale
  `show.endedAt`). New `core/extractors/stripchat.py` reads
  `window.__PRELOADED_STATE__` and gates on the model's own
  `isLive`/`status` pair — `status` other than `public` is a real
  paid/private/group show and still refuses. It also fixes the
  *second* reason recordings were wrong: DoppioCDN answers the bare
  variant URL with a 291-byte advert playlist (#EXT-X-MOUFLON-ADVERT /
  cpa/chunk_000.m4s), so anything that just followed the master
  recorded an advert. The extractor appends the master's
  `#EXT-X-MOUFLON:PSCH:v2:<pkey>` as `&psch=&pkey=`, which yields the
  real live playlist. Its segment URLs are hidden in
  `#EXT-X-MOUFLON:URI:` lines and need the Mouflon-v2 decode (reverse
  the token, base64, XOR with SHA-256 of a per-pkey "pdkey"); the CDN
  honours *any* pkey the master lists, so the bot asks with a pair it
  holds the key for and gets a playlist it can decode. Keys come from
  `STRIPCHAT_PDKEY` (Space secret), `data/stripchat_keys.json`, or a
  small built-in pair list, and a candidate is only used after it
  decodes a real token AND a decoded segment downloads. Because a
  live playlist changes every few seconds,  `/live` reads it through
  a tiny loopback HLS proxy (`/sc/<token>/live.m3u8` +
  `/sc/<token>/media`, 127.0.0.1 only, CDN-host allow-list) that
  re-decrypts each refresh and forwards segments with the right
  Referer — no new process, no streamlink plugin, no re-encode.
  `core/live.py::probe_live` routes stripchat links to
  `stripchat.open_stream()`; `download()` refuses with "use /live".
  Verified live 2026-11-18: page state + status, live playlist (not
  the advert) and pdkey selection on several public models, and a
  REAL 15-second recording of a live free model through the proxy
  with ffmpeg — two standalone parts, `ffprobe` reports h264 720x960
  + aac, ffmpeg exit 0. NOT verified: a long multi-hour run, a
  rotated key (then the error names the two places to put the new
  `pkey:pdkey`), and a private/paid model being refused live (that
  branch is covered by the offline tests only).
  (2) **MissAV page links** → new `core/extractors/missav.py`
  (`missav.ws`, `missav.live`, `missav.com`): the page's packed player
  script holds `source: 'https://surrit.com/<uuid>/<quality>.m3u8'`;
  the extractor unpacks every packed script, prefers the
  `playlist.m3u8` master, and falls back to probing
  360p/480p/720p/1080p when only the uuid is in the page. Segments are
  MPEG-TS with `.jpeg` names and unencrypted — the download is plain
  HLS through yt-dlp with the page's `Referer`/`Origin`. The site sits
  behind Cloudflare for datacenter IPs: when the challenge page comes
  back the error says so and points at `/browser` instead of
  pretending the link is dead. NOT verified live: this sandbox's IP
  only ever gets Cloudflare's "Just a moment…", so the parser was
  tested against the known page shape (synthetic + packed scripts),
  never a freshly fetched article.
  Verified: 74 checks in `/tmp/test_v143_sites.py` (state parsing with
  nested braces, slug/host guards, variant pkey pairing and
  known-pair ordering, advert detection/refusal, Mouflon encrypt→
  decrypt round trip, wrong-key rejection, decoded-playlist shape,
  proxy playlist + SSRF refusal, /live wiring, registry, MissAV parse
  /title/uuid/quality fallback/Cloudflare message), plus the earlier
  52 + 33 suites still pass and `py_compile` is clean.
- v1.41.0 makes the browser resolver (and so `/browser`, the scrape
  last resort, and sendlink) actually usable on hard pages:
  (1) **session handoff** — `browser_scan.find_media()` now returns
  `{url, playlist, headers, cookies, page_url}` instead of a bare URL,
  and both dispatch sites pass the cookies + User-Agent + Referer to
  the download (yt-dlp or plain HTTP). Hosts that lock a stream to the
  session that loaded the page used to answer a bare request with 403
  for a link the browser had just played; that is the main "some
  sites don't work" cause. `find_media_url()` stays as a thin
  compatibility wrapper.
  (2) **scored candidates** instead of "first manifest, else biggest
  file": a manifest still wins, then a real video, then audio, then a
  bare `.ts`/`.m4s` segment; ad/tracker/poster URLs (doubleclick,
  googlesyndication, adsystem, sprite, preroll…) are never candidates;
  a <100 KB "video" is penalised. Prevents downloading an ad bumper or
  an audio track the page also fired.
  (3) **extensionless media caught** — `page.on("request")` records
  `resource_type == "media"` requests, so a tokenised stream URL with
  no extension is found even when its response never completes; blob:
  and data: URLs are skipped (undownloadable outside the browser).
  (4) **honest manifest detection** — `playlist` is decided from the
  response Content-Type too, so an extensionless `.m3u8` goes to
  yt-dlp instead of being saved as a few KB of text.
  (5) faster/more robust visits: DOM-ready then an 8 s settle window
  (a polling page no longer eats the full 20 s page timeout), JS
  dialogs dismissed (they used to freeze the click loop), jwplayer's
  `.jw-icon-display` and lowercase `aria-label='play'` added to the
  narrow play-selector list, total budget 75 s → 100 s.
  (6) `/browser` now takes several links in one message (same
  MAX_MULTI_LINKS cap and sequential rule as the uploader), refuses
  plainly when Playwright is not installed, and a failure adds the
  "page needs a login or captcha — send the file" hint.
  (7) **a registered site no longer kills the chain**: a `HostError`
  from a custom extractor's `resolve()` is converted to `FallThrough`
  (plugins/uploader.py `_custom_flow`), so yt-dlp, gallery-dl, scrape
  and the browser still get their turn on a host whose template
  changed — previously one broken host extractor ended the job.
  Verified: 52 checks in /tmp/test_v141_browser.py (scoring order, ad
  exclusion, extensionless media, blob/data skip, manifest detection,
  DOM/HTML fallbacks, cookie handoff incl. cross-domain fallback and a
  throwing context, play-click success/failure, availability error,
  AST parse + wiring of both callers). NOT verified live: no Chromium
  and no Playwright in the sandbox, so `_visit` itself and the real
  cookie handoff need moon's re-send of a failing link.
- v1.41.0 (second half) fixes the per-site failures moon reported on
  2026-11-18. Each failing page was fetched and replayed through the
  real modules; the causes were site-shaped, not one bug:
  (1) **lplaygo.com** (a LuluStream clone): the pasted `/d/<code>`
  page is a 13 KB shell; the packed jwplayer sits on the `/e/<code>`
  iframe. `luluvido.py` is now a **LuluStream-family** extractor —
  host list (`luluvido.com`, `lulustream.com`, `lplaygo.com`) read
  from the link, page shapes tried in order
  (`<link>` → `/e/<code>` → `/d/<code>` → `/<code>`), relative media
  resolved against the FINAL url, generic shell titles ("Loading…")
  skipped so the file keeps its real name. Live: master.m3u8 → 200
  `#EXTM3U`.
  (2) **firestream.to** → new `core/extractors/firestream.py`: the
  page 302s to `frstream.life` and ships a one-time token in
  `<script id="token-blob">`; `POST /api/videos/<slug>/resolve`
  trades it for `signedVideoUrl` (HLS) / `signedVideoMp4Url`. The
  page is huge and slow (21 KB in 5 s, never finishing inside 45 s),
  so the new `player_scan.fetch_partial()` reads a byte budget and
  stops at the token — that, not the player, was why it failed
  (the scrape step had a 25 s cap). Live: signed m3u8 → 206
  `#EXTM3U`.
  (3) **streamfiles.net** 301s to `streamfile.net`, which was already
  in the walker's HOSTS but not under that spelling — alias added.
  The page is now a Cloudflare-cached "xvs-ph" placeholder (comment
  in its own HTML: "the player for this viewer comes from op=play";
  a real `op=play` POST answers a 403 / empty shell). Its
  `?nc=1` uncached page DOES carry the `.m3u8`, so `filehosts._walk`
  now fetches the uncached page once, with a partial read, when it
  sees `xvs-ph` — on the ORIGINAL host (streamfiles.net?nc=1 works,
  streamfile.net?nc=1 answers the empty shell; measured).
  (4) **Wrong-file bugs found while replaying**: `player_scan`
  returned a URL built from the page TITLE on lplaygo
  (`https://lplaygo.com/SGNEW \u002d Lulustream.mp4`), a **favicon
  `.webm`** on StreamFile, and a `github.com/zloirock/core-js` string
  from a page's bundled JS (`source:` key). `_plausible` now rejects
  whitespace-bearing URLs, `favicon`/`.webmanifest`, and code/schema
  hosts (`_CODE_HOSTS`); `filehosts._walk` and the new scrape path
  additionally PROBE a candidate (2-byte Range GET) and refuse one
  that answers `text/html` (firestream's fake
  `/e/<uuid>/video.mp4` route was exactly that).
  (5) **scrape.py** now makes candidates absolute before probing
  (a root-relative `<video src="/fake.mp4">` used to be returned
  raw), gives the browser a turn only on an image, and takes the
  same `?nc=1` uncached page for placeholder shells.
  (6) A registered site's `resolve()` failure now becomes
  `FallThrough` (`_custom_flow`, any exception — not just
  `HostError`), so one changed panel never ends a job the next
  engine could finish.
  **Still failing, honestly:** `luluvid.com` no longer resolves in
  DNS (the domain is gone — nothing to fix); `wexiostream.com` is a
  Next.js app that mints a playback *grant* server-side
  (`/api/media/<token>/…` plus ad/view analytics) — no browser-free
  path exists, so it stays on yt-dlp → gallery-dl → scrape → browser
  and the browser is the only realistic chance.
  Verified: 33 checks in `/tmp/test_v142_hosts.py` (guards, registry,
  LuluStream `/e/` fallback, FireStream token trade incl. a real
  POST round trip, walker nc=1 path, scrape HTML-as-mp4 refusal,
  nc=1 scrape, parse) plus 52 in `/tmp/test_v141_browser.py`, and a
  LIVE resolve of all eight reported links (six now return real
  bytes/`#EXTM3U`; the other two are the dead domain and the
  Next.js grant app above).

- v1.40.0 adds /joinzip (moon's order): he has 10 GB+ files as
  zip splits and wants the video out as MoonStream-playable
  .mkv.001/.002 parts. `/joinzip <link1> <link2> …` takes ALL
  the part links of ONE archive in one message (`.001/.002/…`
  with one shared stem; missing parts are named, not guessed).
  Parts must be direct links (check_direct probe); total over
  20 GB refused up front; disk must hold 2x the total (parts +
  joined file). Parts download in order, join on disk (size
  verified, parts deleted), then the usual unzip prompt — whose
  callback now SPLITS oversize videos into .001/.002 parts
  instead of skipping them (core/sender.py::send_files_split,
  used by the unzip callback's three send sites and /unzip).
  A joined non-zip (e.g. .mkv parts) is split and sent
  directly. MAX_ZIP_BYTES raised 2 GB → 20 GB (only joined
  archives reach the unzipper over 2 GB); zip_info /
  iter_extracted no longer exclude oversize entries (the
  `too_big` key stays, always empty, because plugins/unzip.py
  reads it). "joinzip" is in the uploader exclusion list.
  Menu 22 → 23 commands. Verified: 35 checks in /tmp/test_v140.py.
- v1.39.0 adds the "Send URL uploads as" setting (moon's order):
  /destination now also picks whether video files from links arrive
  as 🎬 Video (inline player, default) or 📄 Document (plain file).
  Setting key `sendas_uploader` in core/settings.py ("video" |
  "document", Mongo or settings.json like the destinations).
  Sender threading: send_file/send_files take force_document
  (video → document; photos, audio, split parts unaffected);
  send_files_routed takes force_document=None (follow the feature
  setting — only "uploader" has one) or an explicit bool.
  Restricted downloads always send videos as video (moon's rule).
  /live parts and samples pass force_document=False (meant to be
  watched inline). The link-upload page (core/sendlink.py) reads
  the setting itself — it calls send_files directly, bypassing
  routing. Verified: 30 checks in /tmp/test_v139.py.
- v1.38.0 adds multi-link messages (moon's order): paste several
  links in one message and they download one after another, each
  with its own status message ("Working on it… (1 of 3)").
  `_extract_urls` (new) returns every uploadable URL in order,
  de-duplicated, skipping t.me links (the restricted plugin owns
  those); `_extract_url` is now its first-result wrapper, so
  /browser and /gallery are unchanged. Sequential by design (each
  link is a full download + upload job; parallel runs would fight
  over the 2 CPUs and the job slots). A failed link never stops
  the rest; a "pending" link resolves through its own button
  callback while the loop moves on; "blocked" (bandwidth cap)
  stops the loop. Cap: MAX_MULTI_LINKS = 10 per message, the rest
  skipped with a note. Single-link messages behave exactly as
  before (same status text, same reactions). Verified: 23 checks
  in /tmp/test_v138.py.
- v1.37.1 shortens the /start message with a FREE collapsible
  blockquote (Bot API 7.4, no Premium needed; older clients just
  show a normal quote). HOME_TEXT keeps its short intro visible
  and wraps the whole feature list in one expandable blockquote
  ("Full feature list — tap to expand"), written in Pyrogram's
  markdown quote syntax: first line `**>`, every following line
  (incl. blank ones) prefixed `>`, last line ending `||` (the
  parser strips it — it is a terminator, not a spoiler). Verified
  by parsing HOME_TEXT with Pyrogram's own Markdown parser:
  exactly one blockquote entity with collapsed=True, covering the
  tail to the message end, bold/code intact inside, no spoiler
  entity, no stray markers. Also fixed the stale unzip caps in the
  same text (1 GB / 8 GB / 200 files → 2 GB / 20 GB / 1000 files,
  the v1.34.0 limits). 27 checks in /tmp/test_v1371.py. Note for
  future parser tests: this Pyrogram's Markdown.parse returns a
  dict {"message", "entities"} of RAW types, and the raw
  MessageEntityBlockquote flag is `collapsed`, not `collapsible`.
- v1.37.0 fixes the thumbnail-instead-of-video bug AND adds the two
  override commands moon asked for. Root cause, proven on a real
  StreamFile page (replayed its saved HTML): the static scrape's
  PATTERNS matched `og:image` BEFORE any video pattern, so the
  placeholder page's thumbnail was downloaded and sent, and the
  browser scan (incl. v1.35.0 click-to-play) never ran. gallery-dl
  was NOT the culprit — it answers "Unsupported URL" for
  streamfiles.net (verified with gallery-dl 1.32.20); an earlier
  explanation blaming gallery-dl was wrong. Fixes: (1) og:image
  moved LAST in scrape.py's PATTERNS, so a real video URL in the
  same HTML always wins; (2) a new `scrape.is_image_url` helper,
  and both scrape flows (chat uploader `_scrape_flow`, sendlink
  `_download_resolved` gallery branch) now give the browser a turn
  when the static result is only an image — video wins if found,
  the thumbnail is the fallback when the browser finds nothing.
  (3) New commands `/browser` (force_browser flag on
  `_scrape_flow`: skips the static steps entirely) and `/gallery`
  (runs `_gallery_flow` only). Menu is now 22 commands; both new
  commands are in the uploader's exclusion list (the v1.36.1
  lesson). Verified: 45 checks in /tmp/test_v137.py (pattern order,
  real-page replay, both flows mocked incl. fallbacks, command
  routing, menu + exclusion). Live proof pending: moon re-sending
  the StreamFile link — this also proves v1.35.0 click-to-play,
  which has never run on a real page yet.
- v1.36.1 fixes a pre-existing double-fire found while wiring
  /live: the uploader's URL handler excluded only start/help/batch/
  cancel/mediainfo/live from its command filter, so `/pipe <link>`
  and `/vidsplit <link>` ALSO ran the normal uploader chain on the
  same link (a second download of the same thing, double bandwidth
  and double sends). Both are now in the exclusion list. Any future
  command that takes a URL argument MUST be added to that list in
  plugins/uploader.py (the exclusion is a manual list, not
  automatic).
- v1.36.0 adds `/live` (moon's order): record a live stream into
  Telegram, part by part. New files `core/live.py` + `plugins/live.py`.
  yt-dlp probes the link (refuses non-live / not-started / ended
  streams in plain words) and hands ffmpeg the best stream URL
  (combined format preferred, else best video-only + best audio-only
  as two inputs; Referer + User-Agent forwarded, cookies never).
  ffmpeg records with stream-copy into the segment muxer
  (`-segment_time` = LIVE_SEGMENT_MIN minutes, default 15,
  env-overridable 5–60; `-reset_timestamps 1`; mp4 parts) — the
  muxer cuts by TIME only, there is no byte-size option (verified
  against ffmpeg's own muxer help), so the part length is the only
  knob; at live bitrates a 15-minute part is a few hundred MB, far
  under the 2 GB cap. A watcher sends each finished part as a video
  the moment it closes (a part counts as complete ONLY when a newer
  part exists or ffmpeg has exited — never the part still being
  written), then deletes it from disk. A ⏹ Stop button
  (`lv:stop:<8-hex-job-id>`, 16 bytes) ends it cleanly (SIGTERM,
  SIGKILL only if ffmpeg refuses); a stream ending on its own, or
  the bandwidth cap, ends it the same way. ONE recording at a time
  (own LIVE_LOCK — deliberately NOT JOB_SEMAPHORE, a hours-long
  recording must not hold a download slot); a second /live gets an
  "already recording" reply. A Space restart kills a recording with
  no resume — accepted, not fixed. No streamlink, no third-party
  plugins: moon confirmed skipping the unofficial Stripchat
  streamlink plugin (yt-dlp already reads Stripchat directly).
  Wiring: menu is 20 commands now; `/live` added to the uploader's
  command-exclusion list so the URL handler doesn't double-fire on
  it. Verified: 48 checks in /tmp/test_v136.py (mocked yt-dlp +
  ffmpeg + sender — the sandbox cannot reach live sites); the live
  proof is moon sending a live link to the bot.
- v1.35.0 teaches the headless browser to click play (moon's order).
  Some players show only a thumbnail + play button and request
  NOTHING until a click — StreamFile's own code says so ("a page
  that is only looked at — or loaded by a bot — adds no view"), which
  is why moon's streamfiles.net link failed at every engine (the
  registry also misses streamfiles.net — only streamfile.net is in
  the host table — but the alias alone would NOT fix it: the walker
  does static form/media scanning and this page has no download form
  and no media URL in its HTML, so the alias was deliberately not
  added). When the first load finds no media, the browser now tries
  up to 3 clicks on a narrow play-only selector list (StreamFile's
  #vplayer button first, then Plyr/Video.js/generic play controls),
  waits for a new media response after each click (8 s max, ends
  early), and re-checks network + DOM + rendered HTML. Popups get
  closed; a click that navigates away is undone with go_back; a
  captcha revealed by a click still fails honestly. The no-cache
  alternative (fetch the page with ?nc=1 — verified 2026-11-17: the
  uncached page carries the real .m3u8 and it serves 200) was NOT
  built — moon picked the click approach instead. Verified: 14
  checks in /tmp/test_v135.py against a mocked Playwright (no real
  Chromium in the sandbox); the live proof is moon sending the
  StreamFile link to the bot.
- v1.34.0 is moon's picks from the "bigger hosting" list (1, 2, 4-partial,
  5; 3 download cache NOT picked, do not build unprompted):
  (1) zip caps raised — zip ≤2 GB (the real ceiling: Telegram's own
  cap for sent files, and link zips over 2 GB are split before they
  reach the unzipper, so a higher number would be dead config),
  total ≤20 GB, ≤1000 files (was 1 GB / 8 GB / 200);
  (2) MAX_JOBS default 2 → 4 (downloads are I/O-bound; FloodWait
  retry, 1 s pacing, BIG_FILE_LOCK and BROWSER_LOCK all still
  apply) — NOTE: the Space variable MAX_JOBS=2 overrides the code
  default until moon changes it to 4 in Space Settings;
  (4) /vidsplit total cap NOT raised (moon's call) but the part
  size is now a documented option — SEGMENT_MAX_MB was already
  env-overridable, now clamped 50–1900 so a part can never exceed
  Telegram's 2 GB cap; (5) parallel downloads for EVERY direct
  link ≥20 MB (download_file now routes through
  download_file_parallel, which falls back to single-stream on any
  doubt), with a PARALLEL_DOWNLOADS Space-variable toggle (1 = on,
  0 = off — honoured inside download_file_parallel, so Terabox /
  FileSnag's direct calls respect it too). Moon also decided the
  outbound guard stays at 100 GB (he does not believe HF has
  1000 GB of bandwidth) — .env.example + HF_DEPLOY.md now say 100;
  the code default stays 1000 as a runaway safety. aria2 /
  JDownloader were asked about and answered no: the parallel
  downloader covers aria2's speed win without a second process,
  and JDownloader is a heavy Java desktop app unsuited to a
  2-CPU Space. Verified: 26 checks in /tmp/test_v134.py (config
  defaults + env clamps, zip caps incl. 201-file pass / 1001-file
  refuse, parallel dispatch with mocks, byte-identical downloads
  against a local Range server incl. toggle-off and no-Range
  fallback).
- v1.33.0 renames four commands moon found confusing (his picks,
  no aliases — the old names stop working): `/sdl` →
  `/vidsplit`, `/upage` → `/fileuploadpage`, `/sendlink` →
  `/linkuploadpage`, `/phost` → `/imghost`. Handlers, menu
  (`BOT_COMMANDS`), help text, and every user-facing message
  updated. Deliberately UNCHANGED: the `/sendlink/{token}` web
  route (moon's permanent link-upload page link keeps working),
  module/file names (`plugins/sdl.py` etc.), and the internal
  stats key `"sdl"` (renaming it would split job history).
  Telegram caches the menu — moon may need to reopen the chat
  to see the new names. Verified: 25 checks in
  /tmp/test_v133.py (menu + handlers + no old command strings
  left + route intact).
- v1.32.0 adapts six picks from the WZML-X review (moon picked
  1, 2, 3, 5, 6, 7 of 8; 4 filename-cleaner/TMDB posters and 8
  ouo.io bypass were NOT picked — do not build them unprompted).
  Ideas only, reimplemented in our own code — WZML-X is AGPL-3.0,
  so nothing is copied from it, and torrent features are excluded
  entirely (moon: torrent may risk the HF account). (1) **Balanced
  split** (`core/splitter.py`): parts are near-equal
  (`ceil(size / parts)`, each at most `SPLIT_PART_BYTES`) instead
  of fixed 1.95 GB chunks, so a file barely over the cap becomes
  two even halves. (2) **FloodWait retry** (`core/sender.py`):
  every send rides out short Telegram FloodWaits (sleep + retry,
  max 5 waits, gives up past a 10-minute wait) instead of failing
  the job. (3) **yt-dlp hardening**: `retries` 3 → 10,
  `fragment_retries: 10`, `trim_file_name: 220`. (4) **Split
  parts as one media group**: consecutive `.001`/`.002` parts go
  out as a single album (chunked at 10). (5) **New host
  resolvers**: mediafire, gofile, hubcloud/hubdrive/gdflix
  (`core/extractors/mediafire.py`, `gofile.py`, `hubcloud.py`,
  registered after `filehosts`); hubcloud probes candidates
  with a 1-byte Range GET, never HEAD (R2 presigned URLs are
  GET-signed — HEAD 403s). Gdflix live flow + pack support are
  implemented but UNVERIFIED against the live site (gdflix
  file pages 500d during testing; no live pack link found).
  (6) **Richer captions**: uploads gain a size/duration/quality
  line (total size across all paths; duration + resolution from
  ffprobe). (7) **Terabox BDUSS**: `TERABOX_BDUSS` env var —
  either cookie alone enables the cookie route; both set means
  both sent. Verified: 60 checks in /tmp/test_v132.py + 31
  replay checks in /tmp/test_v132_replay.py (real curl-fetched
  pages through the modules' real code; sandbox aiohttp cannot
  reach live sites, so one live-bot retest per new host is
  still the final proof).
- v1.31.0 adds a **Reddit OAuth extractor**
  (`core/extractors/reddit_oauth.py`): Reddit posts go through
  Reddit's official API (app-only bearer token from a free "script"
  app) instead of the scrape Reddit blocks on datacenter IPs — no
  cookie jar needed, one API call for the post's media URLs. Video
  via `media.reddit_video.dash_url` (yt-dlp merges the DASH
  tracks), galleries via `gallery_data` + `media_metadata`, images
  direct, GIFs via the preview mp4 variant; crossposts fall back to
  the parent. Needs `REDDIT_CLIENT_ID` / `REDDIT_CLIENT_SECRET`
  (Space Secrets); when unset the extractor doesn't match and
  Reddit stays on gallery-dl + cookies exactly as before. Any
  failure before media is confirmed raises `FallThrough`
  (`player_scan.py`) — both dispatch sites catch it and continue
  the chain, so a Reddit link to a YouTube video still reaches
  yt-dlp. Live proof still needs moon's Reddit app + a device test
  (no credentials exist yet to test the API path from the host).
- v1.30.0 adds two HF-only features (both were impossible on Koyeb's
  2 GB disk / 512 MB RAM). (1) **Byte-split downloads**
  (`core/splitter.py`): a finished download over the 2 GB Telegram cap
  is chopped into ~1.95 GB `.001`/`.002` parts (7-Zip naming) and sent
  as documents, up to a 20 GB total (`SPLIT_MAX_TOTAL_BYTES`). Parts
  are NOT playable — they must be joined back (7-Zip, `cat`) before
  watching, unlike /sdl's time segments. `check_size(allow_split=True)`
  admits oversize files only when 2x the file fits on disk (the split
  briefly holds file + parts); `BIG_FILE_LOCK` serialises the
  download+split window of oversize jobs; `maybe_split` re-checks disk
  room for flows that never knew the size (gallery-dl, scrape).
  Wired into every uploader flow and sendlink (Check step + after
  download). `sender.send_file` never ffprobe-reclassifies a `.001`
  part as video — the first part still carries the video header.
  `OUTBOUND_CAP_GB` default is now 1000 (HF publishes no egress cap;
  the 100 GB number was Koyeb's — the guard stays as a runaway
  safety). NOTE: the HF Space still has the OLD `OUTBOUND_CAP_GB=100`
  variable set, which overrides the new default until moon updates it.
  (2) **Headless browser scraper** (`core/extractors/browser_scan.py`,
  Playwright + Chromium baked into the Docker image as root with
  `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright` so UID 1000 can read the
  binaries; `playwright==1.65.2` pinned in both Dockerfile and
  requirements.txt — keep them in sync): last resort after the static
  scrape and the data: playlist, in both the chat uploader and
  sendlink. Watches the page's own network requests (manifest first,
  then biggest file), falls back to DOM video/audio srcs, then
  `player_scan.find_media` on the rendered HTML. v1.35.0 adds
  click-to-play: when the first load finds no media, the browser
  clicks play controls (up to 3, play buttons only) and re-checks
  after each click — for placeholder players that load nothing until
  clicked. Fails fast and
  honestly on captcha markers — a headless browser on a datacenter IP
  does NOT beat Turnstile/Cloudflare. One browser at a time
  (`BROWSER_LOCK`), 75 s overall cap, `--no-sandbox` +
  `--disable-dev-shm-usage` (non-root container, tiny /dev/shm).
  Playwright is optional at import: without it the module reports
  `BROWSER_AVAILABLE = False` and the bot works as before.
- v1.29.1 adapts the bot for Hugging Face Spaces (moon accepted the
  account-risk and ordered the move on 2026-11-16; the Stremio bot's
  grandfathered Docker Space becomes this bot's home — see
  `HF_DEPLOY.md` for the full checklist). Changes: Dockerfile runs as
  UID 1000 (`useradd -m -u 1000 user`, `WORKDIR $HOME/app`,
  `COPY --chown=user`, `pip install --user` — HF runs containers as
  UID 1000, so a root-owned /app would leave the bot unable to write);
  `config.PORT` defaults to 7860 (HF's routed port; Koyeb sets
  PORT=8080 explicitly, so it is unaffected); README.md carries the HF
  YAML frontmatter (`sdk: docker`, `app_port: 7860`) — never remove it
  or the Space forgets it is a Docker Space; `.dockerignore` added
  (.git, caches, data/downloads/uploads). The same image still runs on
  Koyeb. Full HF rules (secrets, BASE_URL, pinger, stop-Koyeb-first)
  live in `HF_DEPLOY.md`, not here.
- v1.29.0 adds three static media-finding tricks adapted from the Ghost
  Downloader extension's CatCatch scripts (no browser needed): (1) a
  recursive JSON scan (`player_scan.scan_json_media`) — parses
  `application/json` / `ld+json` blocks and walks them for media URLs,
  including tokenised stream links with no file extension, identified
  by their key name (`file`, `hls`, `playbackUrl`, ...); a key-hint
  regex covers JS object literals that are not valid JSON. (2) Hidden
  `data:` HLS playlists (`extract_data_playlist` + `resolve_playlist_urls`)
  — decoded and handed to ffmpeg, which copies the segments into an
  mp4 (`scrape.download_playlist`); ffmpeg needs `-protocol_whitelist
  file,http,https,tcp,tls,crypto,data` because a local playlist may
  only reference file:// segments by default, and http `-headers` are
  REJECTED when the playlist input is a local file. (3) Player-iframe
  scanning (`iframe_srcs`, max 3 frames, ads/social/YouTube/Vimeo
  embeds skipped) — the video link often lives in the framed document,
  not the embedding page; wired into both the scrape fallback and the
  gate walker (after the captcha check, before the gate form).
  Also: `.mpd` now counts as a playlist in `filehosts._result`, and
  `_plausible` is images-aware (a "poster"/"thumb" URL is the prize
  itself on image hosts, not a skip signal).
- v1.28.4 fixes the gate walker against a REAL UpFiles link (anonymous
  upload https://upfiles.com/oe1RxuAu, sample.mp4): (1) `gate_form` scored
  forms on gate fields alone, so the locale-switcher form tied with the
  free-download form (both only carry `_token`) and won as first in the
  HTML — the walker would have submitted it and looped. It now scores
  download signals (form id, download field names like `download_type`,
  button text, posting back to the same page). (2) The free-download
  form leads to a Cloudflare Turnstile captcha, which a browser-free
  walker can never pass — the walk now detects captcha markers
  (Turnstile / reCAPTCHA / hCaptcha) and fails fast with an honest
  "needs a captcha, download it in your browser" error instead of
  looping to the step limit. UpFiles free downloads are NOT bypassable
  by the bot; the captcha is a hard wall. Verified by replaying the
  real saved pages through the walker locally (sandbox aiohttp cannot
  reach the live site — SSL interception — so the real HTML was
  fetched with curl and replayed).
- v1.28.3 adds live speed + ETA to the `/sendlink` job cards, both steps:
  download shows average MB/s since the step started and time left, upload
  shows the same via a new cumulative `progress_cb` on `sender.send_files`
  (optional, backward-compatible; media groups have no live hook, so photo
  sets report each finished group). The done card shows how long the job
  took. Speeds appear only after 1 s of data, so the card never shows a
  wild first-half-second number.
- v1.28.2 fixes a bug found in review of freebuff's branch: GET download
  gates sent their fields as a request body (which servers ignore) instead
  of the query string — a GET gate could never open. `player_scan.request`
  now takes `params` for query fields, and `filehosts._submit` uses it for
  GET forms. Verified against a local GET-form replica. Also fixes the
  AGENT.md version line, which the v1.28.1 commit left at v1.28.0.
- v1.28.1 fixes `/phost`: Catbox stays first, freeimage.host is the
  fallback when Catbox refuses the bot's datacenter IP, and the reply
  names the host that served the file. Both hosts verified live from a
  data-centre IP on 2026-11-11.
- v1.28.0 adds custom extractors for the video hosts and file hosts /
  shorteners moon uses: Streamtape (+ tapeadsenjoyer mirror), Vidara
  (+ its mirrored panels), and a generic browser-free "gate walker" for
  streamfile.net, luluvid.com, torupload.com, d.torupload.com,
  upfiles/upfilesgo, cloudfam.io, myupload.us, flash-files.com and
  imagetwist.com. New files: `player_scan.py`, `streamtape.py`,
  `vidara.py`, `filehosts.py`; one registry line each. Verified live:
  Streamtape page → get_video → tapecontent.net 302 (title + size), and
  Vidara's `/api/stream` JSON endpoint. Every template shape (XFileSharing
  gate, YetiShare `submitted` form, Laravel `_token` form, jwplayer page,
  meta-refresh shortlink, `<img>` image page) is covered by local-replica
  tests, not by live files — no public file code existed for those hosts,
  so moon should retest with a real link and send back the exact error if
  one fails.
- `/sendlink` one-tap rebuild (v1.27.0). Before it:
  v1.25.2 (unzip count cap 50→200), v1.25.3 (menu/convert failures show as
  popups instead of silent nothing), v1.26.0 (first `/sendlink` with a
  quality picker — superseded by v1.27.0's no-picker flow).
- **Live version on Koyeb is never directly confirmed.** Check it via
  `/status`'s version line when it matters.
- **Pending device retests from moon:** `/convert` on v1.25.3 (bot now shows
  the real error if it still fails — he should send the popup text back),
  a real 600/900 MB zip (file count inside still unknown vs the 1000 cap),
  `/linkuploadpage` one-tap flow on v1.27.0 (real video + image links), fileuploadpage from
  Windows, fileuploadpage Upload-to-admin from the page, a Terabox link via FileSnag,
  a luluvido page link, a real direct/HLS/DASH `/pipe`, fresh-link mpvRx
  seeks after v1.18.2.
- **Open decisions waiting on moon:** Terabox ndus route (A. Koyeb API token
  via secure entry / B. he pastes ndus into Koyeb himself / C. drop ndus,
  stay on FileSnag + parallel); `/pipe` split vs cancel pick (1/2/3);
  YouTube "Sign in to confirm you're not a bot" (fix order already given:
  `/updateytdlp` → fresh logged-in cookies → different Google account).
- UPage audit findings (pending_bytes undercount, no per-chunk space
  re-check, 1 h-from-creation sessions) — fixes NOT approved, do not fix
  unprompted.

## Do NOT build (unless moon reopens or picks)

- `/pipe` split (`.001` parts) and `/pipe` cancel — designs ready, pick open.
- `/pipe` video mode / pipe inside normal uploaders — shelved by moon.
- Mega support — moon said "leave mega now".
- Rename, send-as-document/video override as a standalone feature, remux,
  subscription tokens, aria2, JDownloader, HF migration (bot stays on
  Koyeb), per-account destination (bot-wide per feature stands).
- Old unpicked pitches (do not re-pitch as new): confirm-before-big-download,
  multi-link queue, remember-my-quality, retry button; playlist downloader,
  subtitles-only mode, clip maker, clean filenames, send-to-both-destinations,
  scheduled downloads; saved-links, link health check, Malayalam subtitle
  search via MalSub, send-to-other-account, link unshortener, per-link
  file-to-link expiry; `/history` + duplicate warning, `/speedtest`, weekly
  yt-dlp auto-update, per-user usage breakdown, `/setndus`.
- Parked topics, no nudges: TeleStremio, Lesson 2, Reddit bot, bot `/live`
  while the Ghost phone path is live, the file-to-link web-player route idea.

## Working with other agents

- There is no strict lane split on this repo (unlike MoonStream's
  TDLib/backend split). Any agent may work on any part — but it must follow
  this file, and it must not contradict a decision recorded here without
  asking moon first.
- Moon sometimes relays `.patch` files from another AI (Claude, freebuff,
  Antigravity). The receiving agent's job: compile-check the patch, test it
  (see Testing), fix what breaks, and only then commit/push. A patch is not
  verified until it is tested — never report it as done on the strength of
  the patch alone.
- If two agents disagree, moon decides. Do not rewrite this file to win an
  argument; propose the change to moon and update it only when he agrees.
- When you finish a change, update the "Current status" section above and
  the dated notes pattern the assistant keeps (`~/memory/<date>.md` is the
  assistant's own log, not repo content — repo history lives in git).
