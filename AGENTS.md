# AGENTS.md

Guidance for AI coding agents (Codex, Gemini CLI, etc.) working in this repository. See CLAUDE.md for the full reference; this file covers the key conventions and gotchas most relevant for automated tasks.

## What this project does

Two-phase pipeline: `collect.py` fetches new YouTube videos, transcripts, and LLM summaries into `data/`; `report.py` / `export.py` read that store and render HTML. An optional Flask sync server (`sync-server/`) lets users sync read/bookmark state across browsers and trigger on-demand ingestion.

## Directory layout

```
collect.py              # collect-phase CLI
report.py               # report-phase CLI
export.py               # export-archive CLI
ebook.py                # EPUB ebook CLI
epub_builder.py         # EPUB 3 archive builder (used by ebook.py)
repair.py               # gap-repair CLI (--days/--exclude-channel for backfill.sh)
backfill.sh             # nightly retry of missing transcripts (last 7 days)
whisper_collect.py      # Whisper loop for caption-less channels (WHISPER_CHANNELS)
whisper_transcribe.py   # audio download, ffmpeg split, OpenRouter speech-to-text
recover_from_export.py  # restore store entries from an exported HTML file
summarize.py            # legacy all-in-one CLI (no store)
store.py                # SQLite + file store (data/)
userscript/             # YouTube "Zusammenfassen" button (Violentmonkey)
sync_state.py           # read-only per-user read/bookmark flags from the sync DB
tags.py                 # controlled German tag vocabulary + canonicalize() gate
transcripts.py          # youtube-transcript-api wrapper
proxies.py              # proxy selection: probed SOCKS proxy first, Webshare second
openrouter.py           # LLM client (OpenRouter / Ollama)
renderer.py             # Jinja2 HTML renderer
i18n.py                 # de/en UI string dicts
state.py                # last_run.json helpers
send_mail.py            # standalone SMTP sender
youtube_client.py       # YouTube Data API v3 wrapper
ytdlp_meta.py           # quota-free single-video metadata via yt-dlp (ingest path)
video_chapters.py       # chapter marks (yt-dlp) for the summary prompt, cached in data/chapters/
feeds.py                # quota-free channel discovery via the YouTube RSS feed
template.html.j2        # report template
export.html.j2          # export archive template
ebook/                  # EPUB templates + stylesheet (book.css, chapter/nav/opf/ncx/title/transcript .j2)
ingest_worker.sh        # cron script: drains INGEST_QUEUE via collect.py
sync-server/
  sync_server.py        # Flask sync service
  .env.example
```

Generated at runtime (gitignored): `data/`, `last_run.json`, `*.html` output files.

## Key conventions

### Store
- `data/videos.db` — SQLite; schema in `store.py`; `tags` column is a JSON array (`TEXT`)
- `store.get_video(video_id)` returns a dict with `has_transcript` and `has_summary` flags (file-existence checks)
- `store.add_video()` and `store.update_video_with_summary()` accept a `tags=` list kwarg; `store.update_tags()` writes only the tags column (`update_video_with_summary()` would also overwrite `transcript_error`/`summary_model`)
- All store read helpers deserialise `tags` to `list[str]` (empty list when `NULL`)

### LLM client
- `openrouter.summarize_video()` returns `(summary_html: str, tags: list[str])`
- Tags come from a `<!-- tags: ... -->` HTML comment appended by the model; `_parse_tags()` strips it
- Tags are not free-form: `tags.py` holds a fixed German vocabulary (161 entries, 10 groups), the prompt carries it via `tags.prompt_block()` and asks for 2–3, and `summarize_video()` runs every suggestion through `tags.canonicalize()` — exact hit, case-only difference, or a `tag_aliases.json` alias, everything else rejected; results are deduplicated and capped at `tags.MAX_TAGS` (3). Rejected suggestions are counted in `data/tag_candidates.json` via `tags.record_candidates()`, not stored
- `repair.py --remap-tags` re-applies the vocabulary and aliases to the whole store (no LLM calls); `tags.py --build-aliases` is what built `tag_aliases.json` in the first place
- `max_tokens=16384`; raises `ValueError` if the model returns `null` content

### Transcripts
- `get_transcript()` returns `(text: str | None, status: str | None)`
- Status values: `None` (success), `"ip_blocked"`, `"rate_limited"`, `"country_blocked"`, `"members_only"`, `"unavailable"`
- `country_blocked` only when the `VideoUnplayable` reason mentions "country"/"region"; `members_only` when it says "members-only"/"join this channel" (never re-fetched, filtered out of export/report/ebook via `store.without_members_only()`); other `VideoUnplayable` causes → `unavailable`
- `requests.exceptions.ProxyError` / `ConnectionError` → `unavailable`
- Proxy order: one chain from `proxies.proxy_chain()` — SOCKS (`SOCKS_PROXY_URL`) first, Webshare second. `SOCKS_PROXY_URL` is probed before use (TCP connect + SOCKS5 greeting, cached per process), so a configured-but-dead tunnel is skipped rather than tried. A missing PySocks is part of the same verdict — `requests` would raise `InvalidSchema` (a `ValueError`, uncaught in `_fetch_original`) on the first transcript fetch
- `transcripts.py` has **no** direct-first step (unlike `feeds.py`/`ytdlp_meta.py`): the chain's first entry is the first attempt. On `ip_blocked` it works down the rest of the chain, then the country-pinned Webshare URL; on `country_blocked`, the country-pinned Webshare URL (`PROXY_FALLBACK_COUNTRY`, default `DE`). `_country_proxy_url()` refuses non-http schemes, so a SOCKS URL is never rewritten
- `feeds.py` cannot use `urllib` for a SOCKS proxy (`ProxyHandler` only speaks HTTP) — `_fetch_socks()` goes through `requests` + PySocks. yt-dlp takes `socks5h://` on `--proxy` natively

### Collect / cron wiring
- `build_service()` is not safe to call blindly: it raises on a missing `client_secrets.json` (`FileNotFoundError`) or a refused refresh (`RefreshError`), and it **hangs** — browser prompt, no exception — when the token is missing or expired without a refresh token. Ask `youtube_client.has_usable_token()` first; `_lazy_service(require_token=True)` does that for every run that was not meant to authorise anything (`--file`, `--video`, explicit channels). `--auth` deliberately does not set it, so the first interactive authorisation still works in a terminal
- `_is_auth_failure()` is narrow on purpose: `RefreshError` (unless `retryable`), `FileNotFoundError`, `PermissionError`, HTTP 401. **Not** 403 (quota and rate limits are 403) and **not** bare `OSError` (`socket.gaierror`, `ConnectionRefusedError` are subclasses). Widening it means a network blip triggers a second full collection pass
- `_process_single_video()` checks `store.get_video()` **before** fetching metadata: a complete entry returns immediately, an incomplete one reuses its stored columns. Never reorder that — the ingest queue re-offers IDs that were collected long ago, and a metadata fetch first means a yt-dlp run plus a proxy retry for nothing
- Discovery is quota-free by default: `_discover_videos()` reads the channel's RSS feed (`feeds.py`) and only falls back to `youtube_client.get_new_videos()` when the feed returns `None`. `None` and `[]` are different answers — `[]` means "read it, nothing new" (the common case), `None` means "cannot answer, pay for the API". Never collapse the two, and never return a partial list from the feed: it holds ~15 entries, so when all of them lie inside the window older ones may have been cut off
- The feed carries no duration, and the shorts filter runs before transcript and LLM work, so `_fill_feed_durations()` supplies them: store first (the feed re-lists a video for ~8 runs of `collect.sh`), then `ytdlp_meta`, then one batched `get_video_durations()` for the rest. Keep that last fallback — `_is_short(None)` is `False`, so a broken or blocked yt-dlp would otherwise push every short through the LLM
- What still costs quota: `subscriptions.list` under `--auth`, `resolve_channel_id()` for handles/URLs (100 units via `search.list`; a `UC…` ID is resolved from the feed instead), and per-channel fallbacks. `--no-rss` forces the old API path for debugging
- `collect.py` exits with `EXIT_NEW_VIDEOS` (10) when a run changed what the archive shows: a new video stored, or a summary written for a video the store already had (an entry whose transcript fetch failed earlier). `_process_single_video()` returns `(added, summarized)`, the channel loop counts both, `main()` returns `(added, summarized, removed)` (the third being `--prune-filtered`'s deletions, which change the archive too), and `_exit_code(added, summarized, removed)` is the only place they merge — keep them separate everywhere else or a cron log can no longer say which happened. A summary the LLM rejected (`SummaryRejected` → `summary is None`) must not count; `0` when the run was fine but changed nothing
- `repair.py` mirrors that with `EXIT_CONTENT_CHANGED` (10, pinned equal to `collect.EXIT_NEW_VIDEOS` by a test, defined locally because importing `collect` pulls in googleapiclient/google.auth). `_exit_code(dry_run, changed)` returns 0 for every `--dry-run`, however much it reports
- `repair.py --fill-durations` looks up missing durations (yt-dlp, then batched API); a zero length (`P0D`, a stream still live) is never stored, here or in `collect._fill_feed_durations()`, because `_is_short("P0D")` is `True`
- `whisper_collect.py` transcribes caption-less channels from audio; it must download the original track (`language_preference>=10`, not an AI dub), always calls OpenRouter regardless of `LLM_BASE_URL`, and marks hopeless videos `whisper_failed` so they cannot starve the queue; `--any-channel` (only together with `--video`) transcribes videos of unlisted channels one-off; `ingest_worker.sh` uses exactly that (plus `--wait-lock`, which blocks on `data/whisper.lock` rather than skipping, and `--retry`, since a re-queue is an explicit request) for every queued video, so a hand-added video without captions is transcribed from audio at once
- `renderer._export_manifest(index, chunks)` carries `summary_count`, `summary_digest` and `recent_ids` besides the counts; the page's `updateBannerKey(current, pending)` may only read the summary fields when nothing came or went and *both* manifests carry them — a shrinking export changes the digest because videos left, and an archive predating the fields would otherwise be told its summaries changed
- The banner's "N neue Videos" never comes from the `video_count` delta: that is a net figure, and a personal export (`--user`) drops read videos on every run, so arrivals and departures cancel out. `arrivedVideos()` counts the leading IDs of `pending.recent_ids` the current page does not know — a prefix count, because removals slide older IDs into the window that a set difference would report as new — and the departures are `added - netVideos`. Either manifest lacking `recent_ids` falls back to the net figure
- `VIDEO_TITLE_FILTERS` (in `.env`, not `cron.env`) is the title blacklist, checked by `_should_filter_title()` before transcript and LLM on **both** entry paths — the channel loop and `_process_single_video()`, i.e. `--video`. That second one is the trap: a blacklisted video queued through the Ingest button is dropped in silence, the worker reports success, and the archive's wait times out. `--prune-filtered` reverses the filter over the existing store through that same function (never a second pattern source), and `store.delete_videos()` is the only code that deletes rows and their files
- Anything that shells out to `collect.py` must treat 10 as success — `ingest_worker.sh` would otherwise re-queue every video it just ingested. Exit `11` (`EXIT_AUTH_FAILED`) is `--auth`-only and means "repeat with `--file`", never "retry later": `collect.sh` answers it by collecting from `$CHANNELS_FILE`. `collect.sh` gates the archive re-export on exactly this code; a plain `&&` would re-export every run and keep the export's update banner permanently lit (the banner triggers on a changed `generated_at`, not on new rows)

- The repository is **public**. No sync URL, output path or mail address belongs in a tracked `*.sh`; they come from `cron.env` (gitignored, template `cron.env.example`), which every cron script sources. `tests/test_collect_shell_wiring.py` guards this
- An unset `SYNC_URL` is a silent feature amputation, not a degraded mode: `export.py` without `--sync-url` renders no sync bar at all, so login, account display and ingest vanish from the archive. Both cron scripts log a warning when it is missing; keep that warning whenever you touch the export invocation
- `export.py --user` also appends one line to `data/export_stats.jsonl` (`export_stats.py`) and hands the resulting history to the *personal* page only, as `const BACKLOG` behind the video count's tooltip. Record first, read the series back second — the tooltip's "today" is that very run. Series are keyed by user + `--read-days` + window, so a settings change starts a new line instead of faking a jump; `_count_at()` answers at-or-before and never reaches forward. `#page-meta` is three spans because the count must survive `applyLang()` as its own node, or the tooltip goes with it
- `export.py --user` writes **two** files: the filtered page at `--output` and the whole archive at `full_sidecar_path()` (`.full` before the extension), full archive first so the link out of the filtered page never dangles. Both carry their own `.meta.json`; a deploy step must copy all four. The selection is one exclusion — read, not bookmarked, collected more than `--read-days` ago — in `export.filter_personal()`; keep it there rather than reconstructing the union at a call site
- `cron.env` is sourced by the shell scripts *and* parsed directly by `ebook.py` (`configured_exclusions()`): sourcing sets shell variables, not environment variables, so a Python child would never see `EBOOK_EXCLUDE_CHANNELS` otherwise. Keep that variable ebook-only — the export and the digests must keep showing every channel

### Renderer / templates
- `renderer.render_html()` accepts `lang="de"|"en"`
- `renderer.render_export_html()` accepts `lang=`, `sync_url=`, `show_embed=` (default `True`; pass `False` for `--thumbnail` mode which renders static `<img>` instead of YouTube `<iframe>`) and `full_url=` (set only for `export.py --user`: it adds the header link `#full-link`, points `singleVideoUrl()` — and therefore every share button — at the full archive, and gives the `singleNotFound` state a link into it. A plain export renders `FULL_URL = null` and is unchanged)
- `_sanitize_summary()` strips trailing incomplete HTML tags (guards against LLM truncation)
- `renderer._split_export_data()` is the single source of truth for both sort order and chunk boundaries: videos are sorted `published_at` descending (`video_id` descending as tie-break), then split into a summary-free `index` plus a list of summary chunks of `EXPORT_CHUNK_SIZE` (50) videos each — chunk `k` covers index positions `[k*50, (k+1)*50)`. Anything that reorders or re-chunks export data must go through this function, not reimplement the sort/slice logic
- `renderer.EXPORT_FIRST_PAGE` (20) drives both the number of statically pre-rendered cards and the JS `PAGE_SIZE` (rendered into the template from the same constant) — they cannot drift apart because one is derived from the other
- The Jinja macro `card(v)` in `export.html.j2` pre-renders the first page into the document and **must stay markup-identical** to the JS `buildCard()` — `tests/test_export_prerender.py` enforces this by diffing their output; if you change one, change the other in the same commit
- Summary HTML is never in a flat `SUMMARIES` map — always go through `getSummary(v)`, which looks up `CHUNKS[v._c]` (the chunk index stamped onto each video during `bootstrap()`). Direct chunk access bypasses the on-demand decode and will read `undefined` for chunks not yet fetched
- The data-blob `<script>` (embedding `INDEX_B64`/`SUM_B64` or `DATA_OBJ`) must stay the last element before `</body>`, so the shell and pre-rendered grid parse and paint before the browser has to handle the base64 payload. `bootstrap()` is scheduled via `requestAnimationFrame` from *inside* that same script rather than from the earlier UI script — scheduling it earlier could fire the callback while the parser hasn't reached `INDEX_B64`/`SUM_B64` yet (temporal dead zone)
- `export.html.j2`: the `added-desc` sort orders by `collected_at` (when the video entered the store, so on-demand ingests surface at the top), tie-broken by `published_at` descending because `collect.py` stamps one timestamp per run; it falls back to `published_at` for records without the field. `export.py` must keep passing `collected_at` through into the video dicts or the option silently degrades to publish order
- `renderer._export_manifest()` + `render_export_html()`: every export writes `<output_path>.meta.json` **after** the HTML (never before — a manifest ahead of its archive announces videos the served page does not have yet) and embeds the same object as `const MANIFEST`. `export.html.j2` polls it (`checkForUpdate()`, `MANIFEST_URL` = the sidecar's basename, resolved relative to the page) every `UPDATE_POLL_MS` and shows `#update-banner`. Only `generated_at` decides whether something changed; the count difference decides only the wording, so a shrinking filtered export still reports correctly. Any deploy step that copies the export must copy the sidecar too
- A new `<option>` in any controls-bar `<select>` needs three matching edits: the markup, the index `applyLang()` writes its label at, and `__optionCounts` in `tests/dom_stub.js` (whose proxy throws on an out-of-range read — that is how the drift is caught). `#length-filter` labels its buckets from the `LENGTH_BUCKETS` list instead, so there only markup and the list have to agree
- `tests/dom_stub.js` wraps `setInterval` and unrefs the timer: the page schedules 5-minute intervals (update poll, sync pull) that would otherwise keep every Node test process alive until the first tick. Snippets may still call `process.exit(0)` after logging; both mechanisms are fine
- `export.html.j2`: the `?v=ID` deep link enters its view from a parse-time hook, *before* the data blob is parsed — a large archive would otherwise show 20 wrong cards or an empty grid while the index decodes. Keep the three states apart: loading (set by `enterSingleVideoView()`), found, and `singleNotFound`; the not-found verdict is only valid against the decoded index, never against what happens to be rendered
- `export.html.j2`: filter controls and page are mirrored into the query string (`writeFiltersToUrl()`, replaceState) and restored in `bootstrap()` by `restoreFiltersFromUrl()` before the first render. A new filter control needs its param in `FILTER_PARAMS`, `filterStateToSearch()`/`filterStateFromSearch()`, `currentFilterState()` and `restoreFiltersFromUrl()`; `tests/test_export_url_filters.py` pins the round trip
- `export.html.j2`: the card share button lives in the Jinja macro *and* in `buildCard()`; its label comes from `i18n.py` (`share_btn`) on one side and the JS `I18N` (`shareBtn`) on the other. Both strings must match or `tests/test_export_prerender.py` fails
- `export.html.j2`: the read/bookmark/share row is rendered **twice** per card — above the title and, as `.video-actions-bottom`, as the last element inside `.summary-details`, so a long summary can be marked where the reading ends. Being inside the details block is what makes it appear only while the summary is expanded; do not lift it out and toggle it separately. Every reader of the button state must therefore use `querySelectorAll` (`updateCardInPlace()`, the pre-render hydration IIFE) — a `querySelector` there silently paints only the top row
- `export.html.j2`: the bottom row's `collapse-btn` must go through `collapseSummary()` → `toggleSummary()` on the card's own `.summary-toggle`, never set `details.hidden` directly — that toggle owns the state *and* its label, which would otherwise read "weniger" over a collapsed summary and eat the next click. `tests/test_export_prerender.py` pins both the label and the scroll-back-into-view
- `export.html.j2`: tag chips and channel names on cards are both clickable — they call `setTagFilter()` / `setChannelFilter()` to toggle the corresponding filter
- `export.html.j2`: with `sync_url` set, `warnIfInsecure()` shows one localized `alert()` on load when `loginRedirectAccepted()` is false. That check mirrors the server's `_valid_redirect_uri()`: any `file://` URI passes, otherwise `window.location.origin` must equal the `SYNC_URL` origin. `loginRedirectUri()` is the single source of the redirect URI — `syncRequestLink()` sends exactly what the check evaluates, so keep them together
- `export.html.j2`: toggling read/bookmark only re-renders the affected card (via `updateCardInPlace()`) unless the current read/bookmark filter would exclude it, in which case `applyFiltersAndSort()` is called instead

### Ebook export (`ebook.py`, `epub_builder.py`, `ebook/`)

Two traps that will produce a book that looks fine in a permissive reader but fails validation or refuses to open elsewhere:

- **Every generated file must parse as XML.** Stored summaries and transcripts are HTML, not XML — an unclosed tag or a bare `&` that would be tolerated by a browser is a fatal parse error for a strict EPUB reader. `epub_builder.xhtmlify()` is the guard: every fragment that goes into a chapter or transcript page passes through it first. It rewrites named entities to numeric references, then escapes any remaining bare `&` (real summaries are full of these — every `&t=` timestamp-link href has one — and a single stray `&` used to make the *entire* fragment fail to parse and fall back to plain text, silently discarding every heading, list, and link in it). Only after that does it try a real XML parse (`ET.fromstring()`), falling back to stripping tags and HTML-escaping the plain text if that still fails (e.g. a genuinely mismatched tag) — so the guarantee ("this fragment parses as XML") holds even for garbage input, and the fallback is reserved for markup that's actually broken rather than firing on every summary. Any new template or code path that emits summary/transcript text into the EPUB must route it through `xhtmlify()` (or a filter that already does, like the `xhtml` Jinja filter registered in `epub_builder._env()`) — writing raw HTML directly breaks the guarantee.
- **Summaries must go through `renderer.sanitize_summary()` before `xhtmlify()`.** Raw stored summaries nest lists inside paragraphs in about one summary in ten — well-formed XML, but invalid XHTML content that epubcheck rejects with RSC-005. nh3's HTML5 tree builder re-nests them, and it also repairs mismatched tags that would otherwise cost a summary all its markup via the escape fallback (155 of 4784 real summaries before, 0 after). The ebook path must not bypass the sanitizer the HTML render path uses.
- **One document per video** (`video-<video_id>.xhtml`), weeks only group them in nav and NCX. Two NCX rules bite here: a week navPoint points at its first video and must repeat that video's `playOrder` (differing values for one target fail epubcheck), and every navPoint id must be unique. `tests/test_epub_structure.py` guards both plus the spine order.
- **Well-formed XML is not enough — epubcheck checks the content model.** Three repairs sit on top of the sanitizer, all driven by real store data: `epub_builder._normalize_lists()` wraps non-`li` children of a list (the model writes `<ul><a ...>`), `_hoist_blocks_out_of_headings()` moves a paragraph out of a heading the model never closed (an HTML5 parser nests it there, and it would render heading-sized), and `renderer._drop_broken_hrefs()` removes hrefs containing whitespace (a video ID broken in half is invalid per RSC-020 and 404s in a browser too). Validated over the whole store (4933 videos): 0 errors, 0 warnings.
- **`mimetype` must be the first ZIP entry and stored uncompressed.** `epub_builder.build_epub()` writes it first via `zipfile.ZipInfo("mimetype")` + `zipfile.ZIP_STORED`, before `META-INF/container.xml` or anything else. This is how e-readers cheaply recognise a `.zip` as an EPUB without parsing the whole archive; a compressed or reordered `mimetype` entry makes some readers reject the file outright even though it is still a well-formed ZIP. Never build the archive by iterating a dict/list of files first and writing `mimetype` as "just another entry" — it has to be the literal first `writestr()` call, with `ZIP_STORED` passed explicitly (the ZipFile-level default is `ZIP_DEFLATED`, which would compress it).

### Sync server (`sync-server/sync_server.py`)
| Endpoint | Method | Description |
|---|---|---|
| `/auth/request-link` | POST | Send magic-link email |
| `/auth/verify` | GET | Validate token, create session, redirect |
| `/auth/verify-code` | POST | Exchange `{email, code}` (the six-digit code from the login mail) for `{session}`; single use, 15 min, 5 wrong guesses kill it |
| `/auth/passkey` | GET | Passkey login page (`?redirect_uri=`, validated like the magic link) |
| `/auth/passkey/manage` | GET | Passkey management page; session arrives in the URL fragment |
| `/auth/passkey/login/options` | POST | WebAuthn assertion options (discoverable, UV required); 20/10 min per IP |
| `/auth/passkey/login/verify` | POST | Verify assertion, create session, return `{redirect}` with `#session=` |
| `/auth/passkey/register/options` | POST | WebAuthn creation options (Bearer session required) |
| `/auth/passkey/register/verify` | POST | Verify attestation, store passkey; 201 |
| `/api/passkeys` | GET | List own passkeys |
| `/api/passkeys/<id>` | DELETE | Remove own passkey (404 for someone else's) |
| `/api/whoami` | GET | Returns `{email, can_ingest}` |
| `/api/state` | GET / POST | Read or merge video read/bookmark state (last-write-wins) |
| `/api/session` | DELETE | Log out (delete session token) |
| `/api/ingest` | POST | Append video ID to `INGEST_QUEUE` file; returns 202 |

Passkeys are an addition to the magic link, never a replacement: registration needs an existing session. Ceremonies run only on the server's own `templates/passkey.html` (RP ID = host of `BASE_URL`, origin = its scheme and host — `BASE_URL` may carry a `/sync` path), because the archive may be `file://`. Challenges are single-use rows in `webauthn_challenges`, deleted before they are checked. Tests in `sync-server/tests/test_passkeys.py` use a software authenticator with real signatures — keep it that way rather than mocking `verify_*_response`.

`POST /api/ingest` requires:
- Bearer token belonging to a user whose email is in `INGEST_EMAILS`
- `INGEST_QUEUE` env var set to an absolute path for the queue file
- Body: `{"video_id": "<11-char YouTube ID>"}`
- Appends the ID to the queue file and returns `{"queued": true}` with HTTP 202. Processing is async via `ingest_worker.sh`.

`can_ingest` in `/api/whoami` is `true` only when both conditions above are configured.

The worker calls `collect.py --video=<id>` (the `=` form: a leading-dash video ID is otherwise parsed as a flag). That path takes its metadata from `ytdlp_meta.get_video_metadata()` — yt-dlp, no token, no quota — and only falls back to the Data API, whose service is built lazily and behind `require_token=True` — so a dead token makes the ingest fail fast instead of hanging in `build_service()`'s browser flow.

**Production**: Gunicorn behind a reverse proxy, never `python sync_server.py`. `sync-server/yt-sync.service` is a systemd **user** unit (runs as the repo owner, `loginctl enable-linger`, `systemctl --user enable --now yt-sync`). Set `TRUSTED_PROXIES=1` behind one proxy, or the per-IP rate limits become a single global one. See README for setup.

## Environment variables

### Main pipeline (`.env` in project root)

| Variable | Notes |
|---|---|
| `OPENROUTER_API_KEY` | Required for OpenRouter |
| `OPENROUTER_MODEL` | Default: `gpt-oss-20b` |
| `LLM_BASE_URL` / `LLM_MODEL` / `LLM_API_KEY` | Override OpenRouter; use for Ollama |
| `LLM_REASONING_EFFORT` | `reasoning.effort` for the primary model; needed for reasoning models (Mistral 5 Nano) |
| `LLM_FALLBACK_MODEL` | Asked when the primary model fails; stored as `summary_model` when it answers |
| `LLM_BATCH_MODEL` | Batch mode: `batch_summarize.py` summarizes the channel loop's videos through OpenRouter's Batch API; `--video` stays synchronous |
| `SUMMARY_LANG` | Language name for LLM output (default: `German`) |
| `TRANSCRIPT_LANGS` | BCP-47 priority list (default: `de,en`) |
| `SOCKS_PROXY_URL` | Local SOCKS proxy, tried before Webshare; probed, skipped when unreachable |
| `SOCKS_PROBE_TIMEOUT` | Seconds to wait for that probe (default: `2`) |
| `WEBSHARE_PROXY_URL` | Residential proxy URL |
| `PROXY_FALLBACK_COUNTRY` | Country code for geo-block retry (default: `DE`) |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASS` / `SMTP_FROM` | Email delivery |
| `WHISPER_CHANNELS` | Channel IDs transcribed from audio by `whisper_collect.py` (unset = step does nothing) |
| `WHISPER_MODEL` | Speech-to-text model (default: `openai/whisper-large-v3-turbo`) |

### Sync server (`sync-server/.env`)

| Variable | Notes |
|---|---|
| `SECRET_KEY` | Required; signs magic-link tokens |
| `BASE_URL` | Required; public server URL |
| `ALLOWED_EMAILS` | Login allowlist (empty = any email) |
| `INGEST_EMAILS` | Who may call `POST /api/ingest` (empty = nobody) |
| `INGEST_QUEUE` | Absolute path to the queue file (required for ingest) |
| `PORT` | Default: `5000` |
| `SMTP_*` | Same as above |

## What never to commit

`client_secrets.json`, `token.pickle`, `.env`, `last_run.json`, `data/`, HTML output files — all gitignored.

## Running tests

```bash
pytest
```

Tests live under `tests/` (and `sync-server/tests/` for the sync server). There are no mocked database layers — integration tests use real SQLite.

### Web app (`webapp.py`)
Every export writes `<output>.webmanifest`, a service worker `<output>.sw.js` (scope: exactly that page) and shared icons next to the HTML. The worker is **network first** and handles only the page, its manifest and icons — never `.meta.json` or the sync API; a cache-first worker would hide every re-export behind a stale page. `--no-app` skips it all. Tests in `tests/test_webapp.py` run the worker in Node against a fake fetch/Cache API.
