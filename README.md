# youtube-abo-summarizer

Fetches new videos from your YouTube subscriptions (or an explicit channel list), retrieves their transcripts, summarizes them with an LLM, and renders a self-contained HTML report — optionally delivered by email. Supports [OpenRouter](https://openrouter.ai) (default) and local [Ollama](https://ollama.com) instances (or any OpenAI-compatible endpoint).

![youtube-abo-summarizer](youtube-abo-summarizer.png)

## Features

- **Two-phase pipeline**: Separate collection (fetch + summarize) from reporting (render + send), so transcripts and LLM calls only happen when new videos arrive — not on every digest
- **Two source modes**: OAuth-based subscription list or explicit channel IDs/handles
- **Incremental runs**: Tracks the last-checked timestamp per channel in `last_run.json`; only fetches videos published since the last run
- **Transcript fetching**: Configurable language priority (`TRANSCRIPT_LANGS`, default: `de,en`); falls back to any available language
- **Named presenters**: Summaries call the person by the channel name ("SpeckObst erklärt…", "Alex Ziskind zeigt…"), or by a more specific name the transcript gives, instead of "der Creator"
- **Current model names stay current**: the model is told the publication date and that the video postdates its training data, so a name it has never heard of ("Qwen 3.8", "Claude Fable 5.2") is kept as said rather than "corrected" into an older one; garbled caption spellings ("Quen 38") are fixed without changing a number
- **German only**: a summary into which the model slipped words in another script (Chinese, Arabic/Persian, Cyrillic, Korean, ...) that are not in the transcript is generated once more and, if it slips again, handed to the fallback model
- **No advertising**: sponsor reads, ad segments, discount codes, affiliate links and the channel's own promotion (Patreon, merch, "like and subscribe") are left out of the summary entirely, without a timestamp link into them; a product the video actually reviews stays
- **AI summarization**: Generates structured HTML summaries written as flowing prose (bullet points only for genuine enumerations); concise by design — at most 220 words for a video under 15 minutes, 300 up to 45 minutes, 450 up to two hours and 900 beyond, in chronological sections scaled to video length (1–2 for short videos, up to 6–8 for videos over two hours); when the video has chapters (timestamps in its description), they are handed to the model as the outline (`video_chapters.py`, cached in `data/chapters/`); each section contains clickable timestamp links placed inline after the relevant sentence; output language configurable via `SUMMARY_LANG` (default: German). The same LLM call also extracts 2–3 tags from a fixed German vocabulary (`tags.py`, 161 entries in ten groups), enforced by `tags.canonicalize()` and stored alongside the summary
- **Transcript and summary storage**: Transcripts and summaries are cached to `data/`. On subsequent runs, videos that already have both a transcript and a summary are skipped entirely — no redundant YouTube or LLM calls. If only the transcript is missing it is fetched; if only the summary is missing the stored transcript is re-used and only the LLM call is made
- **Dark-theme HTML report**: Self-contained, mobile-responsive, with per-channel sections and video cards
- **Browsable archive export**: Single portable HTML file with client-side search, date range filter (published from / to), channel filter, tag filter, read/bookmark filter, sort (publish date, date added, channel, title), and pagination — works fully offline; each filter and sort control has a visible label; tag chips and channel names on cards are clickable and toggle their respective filters directly
- **Read/bookmark tracking**: Each video card has read and bookmark buttons; state is persisted in browser cookies (365 days) and shared between the report and export views. In the export, the read/bookmark/share buttons repeat at the foot of an expanded summary — together with a collapse button — so a long text does not have to be scrolled back up to be marked or closed
- **Multi-language UI**: Report and export templates support German (`de`, default) and English (`en`); select via `--lang` on the CLI; the export additionally shows an in-page language selector that persists the choice in a cookie and falls back to the browser's preferred language
- **Repair tool**: Re-fetches missing transcripts and re-summarizes missing or broken summaries; supports targeting specific videos
- **Email delivery**: Sends the report via SMTP
- **Cron-ready**: Includes shell scripts for frequent collection and daily/6-hour/12-hour digest delivery

## Requirements

- Python 3.8+
- A [Google Cloud project](https://console.cloud.google.com/) with the YouTube Data API v3 enabled and OAuth 2.0 credentials — required for fetching your subscription list via `--auth`; explicit channel IDs, handles, or a channel file can be used as an alternative
- An LLM backend: [OpenRouter](https://openrouter.ai) API key (default) **or** a local [Ollama](https://ollama.com) instance
- An SMTP server for email delivery (optional)

## Setup

```bash
git clone https://github.com/AlainBla/youtube-abo-summarizer.git
cd youtube-abo-summarizer

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env and fill in your credentials
```

Place your Google OAuth credentials in `client_secrets.json` (downloaded from the Google Cloud Console).

### `.env` variables

**LLM backend** — `LLM_*` variables take precedence over `OPENROUTER_*` when both are set.

| Variable | Required | Description |
|---|---|---|
| `OPENROUTER_API_KEY` | OpenRouter only | Your OpenRouter API key |
| `OPENROUTER_MODEL` | No | Model ID for OpenRouter (default: `gpt-oss-20b`) |
| `LLM_BASE_URL` | Ollama / custom | API base URL, e.g. `http://localhost:11434/v1` |
| `LLM_MODEL` | No | Overrides `OPENROUTER_MODEL` when set |
| `LLM_API_KEY` | No | Overrides `OPENROUTER_API_KEY` when set; omit for Ollama |
| `LLM_REASONING_EFFORT` | No | `reasoning.effort` for the primary model (`minimal`/`low`/`medium`/`high`); required for reasoning models such as `mistralai/mistral-5-nano`, which otherwise spend the whole output budget thinking |
| `LLM_FALLBACK_MODEL` | No | Model asked when the primary one fails (no content, rejected summary, API error); the stored `summary_model` names whichever answered |
| `LLM_BATCH_MODEL` | No | Batch mode: scheduled collection leaves summaries to `batch_summarize.py`, which sends them through OpenRouter's Batch API (about half the price, answers within hours); `--video`/Ingest stays synchronous |
| `SMTP_HOST` | For email | SMTP server hostname |
| `SMTP_PORT` | For email | `465` (SSL) or `587` (STARTTLS) |
| `SMTP_USER` | For email | SMTP username |
| `SMTP_PASS` | For email | SMTP password |
| `SMTP_FROM` | No | Sender address (defaults to `SMTP_USER`) |
| `SUMMARY_LANG` | No | Language for LLM-generated summaries (default: `German`); any name the model understands, e.g. `English` |
| `TRANSCRIPT_LANGS` | No | Comma-separated transcript language priority list (default: `de,en`); falls back to any available language |
| `VIDEO_TITLE_FILTERS` | No | Title blacklist for `collect.py`: comma-separated regex patterns, matched case-insensitively anywhere in the title, e.g. `Letsplay,Let.?s ?Play`. A match is skipped before the transcript and the LLM |
| `SOCKS_PROXY_URL` | No | Local SOCKS proxy (Tor, an `ssh -D` tunnel, a VPN listener), e.g. `socks5h://127.0.0.1:9050`; a bare `host:port` is read as `socks5h://`. Tried **before** `WEBSHARE_PROXY_URL`, but only when the port answers a SOCKS handshake — a configured tunnel that is not running is skipped. Needs `PySocks` |
| `SOCKS_PROBE_TIMEOUT` | No | Seconds to wait for that probe (default: `2`) |
| `WEBSHARE_PROXY_URL` | No | Residential proxy URL for transcript fetching |
| `PROXY_FALLBACK_COUNTRY` | No | Country code used for the geo-block retry (default: `DE`); appended to the Webshare username, e.g. `US`, `GB` |

**Sync server** (`sync-server/.env`) — in addition to the SMTP vars above:

| Variable | Required | Description |
|---|---|---|
| `SECRET_KEY` | Yes | Long random string for signing magic-link tokens |
| `BASE_URL` | Yes | Public URL of the sync server, e.g. `https://sync.example.com` |
| `ALLOWED_EMAILS` | No | Comma-separated allowlist for magic-link login (empty = any email) |
| `INGEST_EMAILS` | No | Comma-separated emails allowed to trigger on-demand video ingest (empty = nobody) |
| `INGEST_QUEUE` | No | Absolute path to the ingest queue file (required for ingest), e.g. `/path/to/data/ingest_queue.txt` |
| `PORT` | No | Port for `python sync_server.py` (default: `5000`); the systemd unit binds gunicorn to `127.0.0.1:5000` itself |
| `TRUSTED_PROXIES` | No | Number of reverse proxies in front (`1` behind Apache/Nginx); default `0`. Needed for per-client rate limits behind a proxy |

## Usage — two-phase pipeline (recommended)

The pipeline is split into a **collect** phase and a **report** phase. Run collection frequently so new videos are picked up quickly; run report on whatever digest schedule you want. Transcript fetching and LLM summarization only happen during collection.

### 1. Collect — fetch new videos, transcripts, and summaries

```bash
# Use your YouTube OAuth subscriptions
python collect.py --auth

# Look back N hours instead of using persisted state
python collect.py --auth --hours 2

# Explicit channels (IDs, handles, or URLs)
python collect.py UC123abc @SomeHandle

# Read channels from a file (one per line)
python collect.py --file channels.txt
```

New videos are discovered through each channel's public RSS feed, which costs no API quota and needs no token; durations come from yt-dlp. The YouTube API is only consulted for your subscription list (`--auth`), for handles and URLs that have to be resolved to channel IDs, and as a per-channel fallback when a feed cannot answer — it holds only ~15 entries, so a channel that posted more between two runs is fetched through the API for that run. `--no-rss` forces the API path for everything.

Results are written to `data/` (SQLite metadata + individual transcript and summary files). Videos already in the store are handled incrementally: if both transcript and summary exist they are skipped entirely; if only one is missing, only the missing piece is fetched or generated. Pass `--prune-days N` to remove entries older than N days; by default nothing is pruned.

#### Blacklisting videos by title

`VIDEO_TITLE_FILTERS` in `.env` keeps whole categories of video out of the pipeline:

```
VIDEO_TITLE_FILTERS=Letsplay,Let.?s ?Play,\(Werbung\)
```

Comma-separated regex patterns, matched case-insensitively anywhere in the title, so `Letsplay` catches "Mein Letsplay #3" and "LETSPLAY Finale" — but not "Let's Play", which is why the second pattern is there. A match is dropped **before** the transcript fetch and the LLM call, so it costs nothing and never enters the store; the run logs `→ Titel ignoriert (Filter match: 'Letsplay')`. Two things to know: the comma is the separator, so a pattern cannot contain one, and an invalid regex aborts the run with exit 1 instead of quietly filtering the wrong thing. The filter also applies to `collect.py --video`, i.e. to the archive's Ingest button — a blacklisted video cannot be queued by hand either.

Patterns only affect videos on their way in. To remove what is already stored:

```bash
python collect.py --prune-filtered --dry-run   # list the matches, write nothing
python collect.py --prune-filtered             # delete them
```

The clean-up reads the store's titles through the same filter, prints each match with the pattern that caught it, and deletes the entries together with their transcript and summary files. It needs no OAuth token and no API quota. Back up `data/` first — the deletion is irreversible and `data/` is not in version control.

### 2. Report — render and optionally send a digest

```bash
# Render a 24-hour digest (default)
python report.py --output summary.html

# Custom time window
python report.py --hours 6 --output summary_6h.html

# Skip channels with no new videos and send via email
python report.py --hours 24 --skip-empty --send-to you@example.com

# Show the LLM model badge on each card
python report.py --show-model

# Render the report in English
python report.py --lang en
```

No YouTube API calls or LLM calls happen here — it reads only from `data/`.

## Tags

Tags come from a fixed German vocabulary in `tags.py` — 161 entries in ten
groups. The summarize prompt carries the list, and `tags.canonicalize()`
enforces it: what is not on the list is not stored, but counted in
`data/tag_candidates.json`.

```bash
python tags.py --list                    # the vocabulary by group
python tags.py --candidates --min 3      # rejected suggestions seen 3+ times
python tags.py --build-aliases --dry-run # what the alias builder would map
python repair.py --remap-tags --dry-run  # what a store migration would change
```

The vocabulary grows deliberately: `--candidates` shows what the model keeps
asking for, and adding an entry is a commit in `tags.py`. Nothing at runtime can
extend it — that is what produced 10 700 distinct tags before.

`tag_aliases.json` maps old or off-list tags onto the vocabulary. It was built
once by `--build-aliases` for the English tag history and stays in service as a
net for the model's misses. `repair.py --remap-tags` applies vocabulary and
aliases to the whole store; back up `data/videos.db` first, the write is in
place and `data/` is gitignored.

## Usage — export archive

`export.py` renders all (or a subset of) stored videos into a single self-contained HTML file for offline browsing. It includes client-side search across titles and summaries, a "published from / to" date range (two calendars, both ends inclusive, either optional), channel/tag/read/bookmark filter dropdowns and a length filter (under 5/10/20/30/60 minutes), each with a descriptive label, sorting by publish date / date added / channel / title, and pagination (20 items per page) with a "back to top" button at its end. A "Zufällig" ("Random") button beside the reset button shows up to one page of randomly drawn unread videos from the current selection; pressing it again draws anew, and changing any filter or pressing reset returns to the normal view. The "Zuletzt hinzugefügt" ("Recently added") sort uses the store's `collected_at` timestamp, so videos queued through the Ingest button appear at the top regardless of when they were published. Tag chips on each video card are clickable and set the tag filter directly. The channel dropdown lists channels with at least five videos in the archive by name; the rest share one last entry, "Andere (N)" / "Other (N)". Clicking a channel name on a card still filters to exactly that channel, folded or not. The length filter cuts strictly — "< 5 Min" leaves out a video of exactly 5:00 — and videos whose duration was never recorded stay out of it, visible only under "Alle". Read and bookmark state is tracked in browser `localStorage` and persists across sessions. No server required.

**As an app on the phone.** Served over https, the archive installs like an app ("Add to Home Screen" / "Install app") and opens full screen with its own icon; it also reads offline, showing the last version it loaded. `export.py` writes the files for that next to the HTML — `<output>.webmanifest`, `<output>.sw.js` and `archive-app-icon-*.png` — so copy them along when deploying elsewhere; `--no-app` leaves them out. The personal view and `yt.full.html` install as two separate apps. To log in inside the installed app use a passkey (register it once in the browser after a magic-link login) or type the six-digit code from the login mail: on iOS the app's storage is separate from Safari, and a magic link always opens in the browser.

The first page of cards (20, matching the page size) is pre-rendered as static HTML directly in the file, so it paints immediately — before any embedded data is decoded. The rest of the UI (search, filters, sorting, later pages) becomes interactive once the page's own script has decoded the lightweight metadata index in the background.

A language selector in the page header lets you switch between German and English at any time. The choice is stored in a cookie (`yt_lang`) and automatically applied when you open any export file. If no cookie is set, the browser's preferred language is used; if that language is not supported, the embedded default (set via `--lang`) is used.

```bash
# Last 7 days (default)
python export.py

# All videos in the store
python export.py --all

# Custom time window
python export.py --hours 48

# Custom output filename
python export.py --all --output full_archive.html

# Show the LLM model badge on each card
python export.py --show-model

# Embed English as the fallback language (overridden by cookie/browser)
python export.py --lang en

# Static thumbnails instead of embedded YouTube players
python export.py --thumbnail

# Embed data uncompressed (for browsers without DecompressionStream)
python export.py --no-compress

# Embed sync server URL (enables cross-browser read/bookmark sync)
python export.py --all --sync-url https://sync.example.com --output archive.html

# Personal view for one sync user, with the full archive beside it
python export.py --all --user you@example.com --output yt.html
```

`--hours` and `--all` are mutually exclusive. The default output filename is `export_YYYY-MM-DD_HH-MM.html`.

### Personal export (`--user`)

`--user EMAIL` narrows the archive to what that sync-server account still has reason to look at:

- everything **unread**,
- **read** videos that entered the store within the last `--read-days` days (default 30),
- everything **bookmarked**, however old.

Put differently, a video is left out only when it is read, not bookmarked, and was collected more than
`--read-days` days ago. "Collected" is the store's `collected_at` timestamp — the same one the
"Recently added" sort uses — so a video published years ago but backfilled last week counts as recent
here too.

Read and bookmark flags are read straight out of the sync server's database (`--sync-db`, default
`sync-server/sync.db`); no network call is involved, and an email that has never logged in is an error
rather than an empty result.

The unfiltered archive is written alongside the filtered page, with `.full` before the extension:

```
python export.py --all --user you@example.com --output yt.html
  → yt.html            the personal view
    yt.html.meta.json
    yt.full.html       the same selection without the per-user filter
    yt.full.html.meta.json
```

The sidecar is "full" only relative to the filtered page: it carries the same `--hours`/`--all` window
and the same `--channel`/`--videos` restrictions, minus the read/bookmark filter. Use `--all` if the
link is to lead to the whole archive.

The filtered page carries a **"Vollständiges Archiv" / "Full archive"** link in its header, and its
share buttons copy links into `yt.full.html` instead of into the filtered page — a link into a
filtered page can dead-end for whoever receives it. Opening `yt.html?v=ID` for a video the filter left
out offers the same video in the full archive.

Both files must be deployed together (each has its own `.meta.json` update sidecar), and the link
between them is a plain relative filename, so it works over http(s) and from `file://` alike.

#### Backlog history

Every `--user` run writes one line to `data/export_stats.jsonl` saying how many videos the personal
view held: timestamp, user, `--read-days`, the time window, the personal count and the size of the
whole archive. The personal page hangs that history on its video count — the number is dotted-underlined; hover it
with a mouse, or tap/click it on a phone or tablet, where there is no hover at all:

```
Bestand heute: 389
vor 7 Tagen: 412 (−23)
vor 30 Tagen: 350 (+39)
vor 3 Monaten: —
```

The panel (not the hover tooltip) also draws the last 90 days as a small line chart, one dot per
day — each day's value is the last count recorded on it (UTC day). A day without an export has no
dot, and the points are spaced by date, so a gap shows as a gap. Hover or drag across the chart to
read a single day; otherwise the readout names the latest one. With fewer than two days recorded
there is no chart.

Below it a stacked bar chart counts the page's videos by publication month: one bar for each of
the last 12 months (the current one included) and one bar, "älter", for everything before them,
shown only when there is anything that old. Each bar is split into unread (blue), read (grey) and
bookmarked (gold); a bookmark wins over read/unread, so the segments add up to the video count. It
is computed in the browser from the index and the local read/bookmark state, so it follows every
toggle and sync without a re-export, and appears once the data blob is decoded. Hover or tap a bar
for its numbers; otherwise the readout names the current month.

The panel closes on a second tap, on a tap anywhere else, or with Escape.

A measurement is only comparable to measurements taken under the same rules, so each line carries
user, `--read-days` and the window, and only lines matching the current run are plotted. Raising
`--read-days` from 30 to 60 therefore starts a fresh series rather than showing a jump that was really
a settings change; the old series stays in the file for the day the old setting comes back. A window
the history does not reach back to shows a dash, never the oldest number there is. (`--channel` and
`--videos` are *not* part of that key — a personal export restricted to one channel lands in the same
series and will look like a collapse.)

Nothing to configure, and nothing to clean up: the file is a few hundred bytes per week, lives in the
gitignored `data/` directory, and a failed write costs the statistic, never the export. A plain export
without `--user` writes nothing and shows no tooltip.

To have cron produce this pair, set `EXPORT_USER` (and optionally `EXPORT_READ_DAYS`) in `cron.env`;
`collect.sh` then passes them to its post-collection export. Note that this export still only runs
when a collect run actually stored something — marking videos read does not, by itself, refresh the
personal page.

`--sort` picks the order: `added-desc` (default, most recently added to the store first), `date-desc` (newest publish date first) or `date-asc` (chronological). Under `added-desc` a video ingested on demand today ranks first even if it was published months ago). Weeks stay the grouping level in every mode; under `added-desc` a week is placed by its freshest arrival. The sort runs before `--limit`, so `--sort added-desc --limit 50` gives the 50 most recently added videos.

`--exclude-channel` leaves a channel out of the book — give its ID or its exact name (case-insensitive), comma-separated and repeatable, e.g. `--exclude-channel "The Daily Show" --exclude-channel UCskip,Musikloops`. The exclusion runs before `--limit`, so the limit counts the chapters that remain, and a run that excludes everything exits without writing a book. A standing list can live in `cron.env` as `EBOOK_EXCLUDE_CHANNELS="The Daily Show,UCskip"` instead of in every cron line — it is read by `ebook.py` only, so the HTML export and the mail digests keep showing every channel, and `--exclude-channel` adds to it rather than replacing it. An `EBOOK_EXCLUDE_CHANNELS` variable already present in the environment wins over the file.

Videos whose transcript could not be fetched have no summary, so their chapter would be nothing but a notice — they are **left out by default**. Pass `--include-untranscribed` to keep them.
The LLM model badge is hidden by default; use `--show-model` to display it.

The embedded video data is split into a lightweight metadata index (everything needed for filtering,
sorting, and dropdowns) and a series of summary "chunks" — each covering 50 videos in the sorted (newest
first) order. The index and every chunk are gzip-compressed and base64-embedded separately; the browser
decompresses the index immediately via the native `DecompressionStream` API (Chrome 80+, Firefox 113+,
Safari 16.4+), then decodes only the chunk(s) a rendered page actually needs, fetching further chunks
in the background as you page through the archive. A full-text search waits for every chunk to be
decoded first, so a search never misses a match hiding in a page that hasn't loaded yet. For older
browsers, `--no-compress` embeds one plain `{index, summaries}` JavaScript object instead — no chunking,
no `DecompressionStream` required, but the whole archive loads up front.

### Sharing a single video

Append `?v=VIDEO_ID` to the archive URL — e.g. `https://example.com/yt.html?v=dQw4w9WgXcQ` — and the page
shows only that one video, with its summary fully expanded and a bar offering "Alle Videos anzeigen" to
return to the whole archive (this only rewrites the URL, no reload). Each card carries a "Link kopieren"
button that puts exactly this URL on the clipboard; where the clipboard API is unavailable (a `file://`
archive, or plain http) the URL is offered in a prompt to copy by hand.

Because a large archive loads its summaries in chunks, the shared video is usually neither pre-rendered
nor decoded when the page paints. The view therefore shows a "Video … wird geladen" note from the very
first paint, and only reports "ist nicht in diesem Archiv" once the metadata index has been decoded and
the ID is genuinely absent.

### Filters survive a reload

Search, channel, tag, read, bookmark, date, length, sort and the current page are mirrored into the
query string as you change them (`?tag=Rust&read=unread&page=2`), via `history.replaceState`, so the
back button is not flooded. A reload — including the one the update banner offers — comes back to the
same selection, and the URL can be bookmarked. Defaults are left out, so an unfiltered archive keeps a
bare URL; a value that no longer exists (a channel gone from the archive) is ignored. Share links still
carry only `?v=ID`, never your filters.

### "New videos" banner

Every export also writes a small manifest next to the HTML file — `full_archive.html` gets
`full_archive.html.meta.json` — containing the generation timestamp, the video count, the newest
video ID, how many videos carry a summary, a short fingerprint over all summary texts, and the IDs of
the 100 most recently collected videos. When the
archive is served over HTTP(S), the open page re-fetches that manifest every five
minutes (skipped while the tab is in the background, plus one immediate check when you return to the
tab) and compares it against the values embedded at export time. If a newer export has been deployed,
a banner appears at the top of the page — with a reload button and an "×" that dismisses it until the
next export. Its wording says what actually happened: "3 neue Videos verfügbar" when
videos arrived, with ", 5 entfernt" appended when videos left in the same export;
"2 neue Zusammenfassungen verfügbar" when the same videos gained summaries (a repaired transcript, a
re-run summarization); "Zusammenfassungen aktualisiert" when summary texts changed without their number
changing; "Archiv aktualisiert" for anything else.

Arrivals and departures are counted separately, which is what the list of recently collected IDs is
for: a personal export (`--user`) drops every video that has been read long enough, so the video count
alone nets the two out — three new videos against five departed ones used to look like a shrinking
archive and read as the bare "Archiv aktualisiert". The summary wordings, by contrast, are only used
when nothing came or went at all: an export that shrank (`--prune-days`, a narrower `--hours`) reports
the generic text rather than blaming the departed videos on summaries.

Nothing to configure: upload or serve the `.meta.json` file alongside the HTML and the banner works.
If the manifest is missing (or the archive is opened as a local `file://` document) the page simply
never polls, exactly as before.

## Usage — ebook export

`ebook.py` renders stored videos into a single EPUB 3 file for reading offline on an e-reader or the Kindle app — one chapter per video, most recently added first, grouped by ISO calendar week in the table of contents. Each chapter's meta line names the channel, the release date **and time** (HH:MM, converted from the store's UTC stamp to the local zone of the machine building the book) and the running time, each with its summary, thumbnail (optional) and transcript (optional). Every video is its own document, so the reader's next-chapter jump moves video by video and each one starts on a fresh page; a small line above the title names the calendar week it belongs to. Like `export.py`, it only reads from `data/`: no YouTube API calls and no LLM calls. The title page shows the book's covered date range (earliest to latest video) alongside the video counts and generation date; a video whose transcript couldn't be fetched shows the matching localized notice instead of an empty section.

```bash
# Last 100 videos in the store (the default)
python ebook.py --all

# All videos, no limit
python ebook.py --all --limit 0

# Only the last 48 hours
python ebook.py --hours 48

# Restrict to one channel, one tag, or an explicit list of video IDs
python ebook.py --all --channel UC123abc
python ebook.py --all --tag Rust
python ebook.py --all --videos abc,def,ghi

# Custom output filename
python ebook.py --all --output my_book.epub

# Skip thumbnails and/or transcripts to keep the file small
python ebook.py --all --no-thumbnails --no-transcripts

# Embedded language (chapter titles, nav labels, etc.)
python ebook.py --all --lang en
```

`--hours` and `--all` are mutually exclusive. Neither is required — running `python ebook.py` with no window flag behaves exactly like `--all` (all videos in the store), still capped by `--limit`. `--limit` keeps only the N newest videos that survive **every** filter including `--read` (`0` = no limit); it defaults to `100` so an unqualified run still produces a reasonably sized book. That order matters with `--read drop`: `--limit 50 --read drop` gives you the 50 newest *unread* videos, not the unread remainder of the 50 newest — on a mostly-read store the latter would quietly produce a nearly empty book. The default output filename is `ebook_YYYY-MM-DD_HH-MM.epub`.

### Read/unread split

Pass `--user EMAIL` to split the book by a user's read state, read from the sync server's database (`sync-server/sync.db` by default, override with `--sync-db`):

```bash
python ebook.py --all --user you@example.com
python ebook.py --all --user you@example.com --read drop     # omit read videos entirely
python ebook.py --all --user you@example.com --read ignore   # single part, read state not applied
```

`--read` only takes effect together with `--user` — without `--user` the book is always one undivided "Videos" part, since there is no read state to split by. With `--user` set: `--read split` (the default) produces two parts, "Unread" first and "Read" second — the natural reading order; `--read drop` keeps only unread videos; `--read ignore` puts everything in a single part despite `--user` being given. An email with no matching sync user is an error; if every video ends up filtered out (e.g. `--read drop` with nothing unread), `ebook.py` exits 0 with a message instead of writing an unreadable, empty book.

### Reading on a Kindle

The generated `.epub` can be delivered to a Kindle via Amazon's [Send to Kindle](https://www.amazon.com/sendtokindle) — email the file as an attachment to your device's `@kindle.com` address (registered senders only), or use the Send to Kindle app/website. No conversion needed; the file is a standard, spec-valid EPUB 3 archive.

## Sync server (optional)

`sync-server/` is a standalone Flask service for syncing read/bookmark state across browsers.

```bash
cd sync-server
cp .env.example .env   # fill in SECRET_KEY, BASE_URL, SMTP_*
pip install -r requirements.txt
python sync_server.py
```

Pass `--sync-url` to `export.py` to embed the server URL in generated HTML:

```bash
python export.py --all --sync-url https://sync.example.com --output archive.html
```

Users log in via magic link (email → click link → session stored in browser localStorage). The same mail carries a six-digit code that can be typed into the page instead — the way to log in inside an installed web app, where the link would open the browser. The code is valid for 15 minutes, once, and dies after five wrong guesses.
State syncs automatically on page load and on each read/bookmark toggle.

Changes made while logged out are kept with a timestamp and uploaded on the next login. To force a full resync by hand, click the sync status text in the sync bar (e.g. "Synchronisiert — 12:34"); it also uploads read/bookmark marks set before this behaviour existed.

The server only accepts magic-link redirect URIs whose origin matches its own
`BASE_URL`, or any `file://` URI. The export page mirrors that rule client-side
and shows a single `alert()` on load when login cannot work from where the page
is being viewed:

| Page opened from | Warning |
|---|---|
| Same origin as `--sync-url` | none |
| `file://` (Chrome/Safari — `location.origin` is `file://`) | none |
| Plain `http://` while the sync server is `https://` | "no HTTPS" warning |
| Any other origin, incl. `file://` in Firefox (`location.origin` is `null`) | "not served by the sync server" warning, naming the expected origin |

This assumes `--sync-url` and the server's `BASE_URL` point at the same origin;
if they differ, the page warns based on `--sync-url`.

#### Passkeys

Once logged in by magic link, a user can add a passkey and log in with it from
then on; the magic link stays as the fallback (lost device, new browser).

- **Add:** "Passkeys" in the sync bar (shown while logged in) opens the sync
  server's `/auth/passkey/manage` page, which lists, adds and removes the
  account's passkeys.
- **Log in:** "Passkey" next to "Link senden" opens `/auth/passkey`; after the
  device confirms, the server redirects back to the archive with `#session=`,
  exactly like the magic link.

Both ceremonies run on pages served by the sync server itself, because WebAuthn
binds a passkey to the origin that created it — a `file://` archive or one
hosted elsewhere could not run them. Consequences:

- The relying party ID is the host of `BASE_URL`, and the expected origin is
  its scheme and host (a path such as `/sync` is fine). Changing `BASE_URL` to another host invalidates every
  registered passkey (log in by link, add a new one).
- Passkeys need HTTPS (`http://localhost` excepted) — the production setup with
  Nginx and TLS already provides that.
- Passkeys are discoverable (no email to type) and require user verification
  (PIN, fingerprint, face). Each challenge is single-use and expires after
  5 minutes; `ALLOWED_EMAILS` is checked again on every passkey login.

An existing deployment needs `pip install -r requirements.txt` (new dependency:
`webauthn`); the new tables are created on the next start. Until then the
server runs as before and the passkey pages answer 503.

### On-demand video ingest

`POST /api/ingest` lets authorised users queue a video for fetching and summarisation without waiting for the next scheduled collection run. The endpoint appends the video ID to a queue file and returns 202 immediately; processing happens asynchronously via a cron job.

Configure in `sync-server/.env` (or the systemd unit):

| Variable | Description |
|---|---|
| `INGEST_EMAILS` | Comma-separated emails allowed to trigger ingest (empty = nobody) |
| `INGEST_QUEUE` | Absolute path to the queue file, e.g. `/path/to/data/ingest_queue.txt` |

`GET /api/whoami` returns `can_ingest: true` when the logged-in user is in `INGEST_EMAILS` and `INGEST_QUEUE` is set. The export page shows an "Ingest" button in the sync bar only when `can_ingest` is true.

Schedule `ingest_worker.sh` to run every minute. Edit the `PYTHON` variable at the top of the script to point to the virtualenv interpreter that has the project dependencies:

```
* * * * * /path/to/youtube-abo-summarizer/ingest_worker.sh
```

The worker drains the queue by running `collect.py --video=<id>` for each entry and logs output to `data/ingest_worker.log`. (The `=` form matters: a video ID starting with `-` is read as a flag otherwise.)

Ingest does not spend YouTube API quota. Metadata for a single video comes from yt-dlp (`ytdlp_meta.get_video_metadata()`), which reads the watch page without a token or key; the Data API is only the fallback. This keeps the ingest button working after the scheduled collect runs have used up the day's quota. `yt-dlp` is listed in `requirements.txt`.

### YouTube button (userscript)

`userscript/yt-ingest.user.js` adds a **"Zusammenfassen"** button to YouTube watch pages (also Shorts,
`/live/` and `youtu.be` links). Pressing it queues that video for transcript fetching and
summarisation, without waiting for the next scheduled collect run.

Install it in Violentmonkey or Tampermonkey, then edit two lines at the top:

```js
// @match        https://sync.example.com/yt.html*      <- your archive URL, with a trailing *
const ARCHIVE_URL = 'https://sync.example.com/yt.html'; // <- the same URL
```

Where the button ends up is measured, not assumed: it wants to sit beside the like/dislike pill, and
a spot that renders it at zero size, scrolls it out of the sideways-scrolling action row (a tablet in
portrait), or is not part of that row at all is discarded in favour of the next one — down to a
floating button in the bottom right corner, placed above the mobile layout's fixed pivot bar. On
mobile (`m.youtube.com`) and often on a tablet that corner is where it lands.

(A `@match` cannot read a variable, hence twice. `userscript/*.local.user.js` is gitignored if you
want to keep a filled-in copy in the repo.)

The script stores no API token. The button opens your archive in a background tab with
`#ingest=<VIDEO_ID>`; there the script fills the page's own Ingest field and presses its button, so
the request is made by the archive under the login you already have. It therefore works only when:

- the archive really is at the configured URL,
- you are logged in there (magic link), and
- your address is in `INGEST_EMAILS` on the sync server — otherwise the Ingest field is not even shown.

If those do not hold, the tab shows "Nicht angemeldet" instead of failing silently. On success the YouTube button
confirms with "In die Warteschlange gestellt" and the archive tab tries to close itself — Chrome
refuses that for tabs it did not open by script, so it may simply stay open with its green banner. The video appears
in the archive after `ingest_worker.sh` has processed the queue (it runs every minute) and the
re-export that follows it.

On the archive page itself, a successful ingest offers a **"Auf Zusammenfassung warten"** button in
the sync bar. Pressing it makes the page check for a new export every 15 seconds (up to 10 minutes)
and reload straight to that video once it is there. The wait survives the reload, and if the new
export happened to be about a different video it simply keeps waiting. Submitting a video that is
already in the archive with a summary queues nothing — the page jumps to it right away, and the
YouTube button says "Schon im Archiv" and opens it instead of claiming to have queued anything.
A `file://` archive gets no wait button: there is no manifest there to poll.

### Production deployment

`python sync_server.py` starts Flask's development server — not suitable for production, and it dies with the terminal it was started in. Use **Gunicorn + a systemd user service + a reverse proxy**:

**1. Install** (Gunicorn is in `requirements.txt`)

```bash
cd sync-server
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

**2. systemd user service** — `sync-server/yt-sync.service` ships with the repository. It runs as the account that owns the checkout, `sync.db` and the ingest queue, so no root is needed:

```bash
mkdir -p ~/.config/systemd/user
cp sync-server/yt-sync.service ~/.config/systemd/user/
loginctl enable-linger "$USER"        # start at boot, keep running after logout
systemctl --user daemon-reload
systemctl --user enable --now yt-sync
journalctl --user -u yt-sync -f       # logs (access log included)
```

The unit assumes the checkout at `~/repos/youtube-abo-summarizer`; edit the two paths in it otherwise. Configuration stays in `sync-server/.env`. Gunicorn runs two workers on `127.0.0.1:5000` and is restarted 5 s after any exit.

**3. Nginx reverse proxy** — `/etc/nginx/sites-available/yt-sync`:

```nginx
server {
    listen 443 ssl;
    server_name sync.example.com;

    ssl_certificate     /etc/letsencrypt/live/sync.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/sync.example.com/privkey.pem;

    location / {
        proxy_pass         http://127.0.0.1:5000;
        proxy_set_header   Host $host;
        proxy_set_header   X-Real-IP $remote_addr;
        proxy_set_header   X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto $scheme;
    }
}

server {
    listen 80;
    server_name sync.example.com;
    return 301 https://$host$request_uri;
}
```

```bash
sudo ln -s /etc/nginx/sites-available/yt-sync /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
# TLS certificate:
sudo certbot --nginx -d sync.example.com
```

An Apache front works the same way, including under a path prefix — then `BASE_URL` carries the path too (`BASE_URL=https://example.com/sync`):

```apache
ProxyPreserveHost On
ProxyPass        /sync/ http://127.0.0.1:5000/
ProxyPassReverse /sync/ http://127.0.0.1:5000/
```

**4. Real client IP** — set `TRUSTED_PROXIES=1` in `sync-server/.env` when one proxy sits in front. The app then reads the client address from `X-Forwarded-For` (Werkzeug's `ProxyFix`). Without it every request appears to come from `127.0.0.1` and the per-IP rate limits act as one global limit — a stranger reloading the login page would lock everybody out. Leave it at `0` when clients connect directly, or anyone could dodge the limit with an invented header.

After code changes: `systemctl --user restart yt-sync`

## Usage — Whisper for caption-less channels

Some channels offer no captions at all, not even automatic ones, so their videos are stored without transcript. List them in `.env` and `collect.sh` transcribes them from the audio after each collection — a few per run, through OpenRouter's speech-to-text endpoint:

```
WHISPER_CHANNELS=UCxmyVr1rPn-SIH0GbyV4jkg
#WHISPER_MODEL=openai/whisper-large-v3-turbo    # default; ~$0.012 per hour of audio
#WHISPER_MODEL=openai/whisper-large-v3          # about three times the price
```

```bash
python whisper_collect.py --dry-run      # what the next run would take
python whisper_collect.py --limit 0      # work off the whole backlog now
python whisper_collect.py --retry        # retry videos marked whisper_failed
python whisper_collect.py --video ID,ID --any-channel   # one-off: videos of any channel
```

A video queued through the Ingest button (or the userscript) that has no captions is sent to Whisper by `ingest_worker.sh` right away, whatever its channel — no `WHISPER_CHANNELS` entry needed. Queueing it again is a full second attempt (captions fetched anew, then Whisper, even after an earlier `whisper_failed`). In the archive, a card without a summary shows an "Erneut versuchen" button to readers with ingest rights once the video is 24 hours old; it goes through the same Ingest path. Until then the card reads "Zusammenfassung folgt." rather than "Kein Transkript" (decided in the browser, so a page left open switches over by itself on its next render).

The original audio track is downloaded (not an AI dub), cut into ten-minute pieces, transcribed with segment timestamps and summarized like any other video, timestamp links included. Needs ffmpeg — on PATH, or the static binary from `imageio-ffmpeg`, which `requirements.txt` installs. `WHISPER_TIMEOUT` in `cron.env` bounds the step (default `20m`).

## Usage — repair

`repair.py` scans the store and fixes missing or broken transcripts and summaries. The most common use case is re-summarizing specific videos after finding bad model output.

```bash
# Re-summarize two specific videos
python repair.py --force-summarize --video abc123xyz,def456uvw

# Preview what would be repaired without making any changes
python repair.py --dry-run

# Repair all missing transcripts and summaries
python repair.py

# Re-summarize everything (e.g. after switching to a better model)
python repair.py --force-summarize

# Repair broken timestamp links in stored summaries (no LLM calls)
python repair.py --fix-links --dry-run
python repair.py --fix-links
```

| Flag | Description |
|---|---|
| `--video ID,ID,...` | Restrict to specific video IDs (comma-separated) |
| `--days N` | Only videos published within the last N days |
| `--exclude-channel ID,...` | Leave these channels out (comma-separated channel IDs) |
| `--force-summarize` | Re-summarize even if a summary already exists; also re-generates tags |
| `--fix-links` | Repair broken markup in stored summaries: tags written with a space after `<` (shown as raw text), summaries stored as a JSON object, unclosed hrefs and tags that swallow whole sentences, anchors left open so a sentence renders as a link, links showing a period instead of their timestamp, wrong `t=` offsets, anchors the model left open, missing `ts-link` class, headings left open (closed with `</p>` or a garbled tag, so the next paragraph renders inside the heading, in capitals), running text left outside any paragraph (and a Markdown title on top), `</p>` tags closed mid-sentence, links pointing past the end of the stored transcript. No LLM calls — back up `data/summaries/` first, the rewrite is in place |
| `--model MODEL_ID` | Override the model from `LLM_MODEL` / `OPENROUTER_MODEL` |
| `--dry-run` | Print what would be done without writing anything |
| `--fill-durations` | Look up the duration of every stored video that has none (rows restored from an export, live streams collected while running): yt-dlp first, then one batched YouTube API call per 50. No LLM calls |
| `--remap-tags` | Rewrite stored tags through the controlled vocabulary in `tags.py` and `tag_aliases.json`. No LLM calls — back up `data/videos.db` first, the rewrite is in place |

`country_blocked` and `members_only` videos are never re-fetched (permanent restrictions; members-only videos are also left out of every export, report and ebook), and `whisper_failed` ones only when named with `--video`, so the marker that keeps the Whisper loop off them survives.

To backfill tags on videos summarized before tag support was added, run `python repair.py --force-summarize`.

## Usage — all-in-one mode (for ad-hoc runs)

`summarize.py` fetches, summarizes, and renders in a single pass without using the store. Useful for one-off runs or testing.

```bash
python summarize.py --auth
python summarize.py --auth --hours 12
python summarize.py UC123abc @SomeHandle
python summarize.py --file channels.txt --output report.html --skip-empty --lang en
```

## Email delivery (standalone)

```bash
python3 send_mail.py "YouTube Summary 2026-02-23" recipient@example.com summary_2026-02-23.html
```

## Scheduled runs (cron)

Recommended crontab setup:

```
# Collect every 30 minutes
*/30 * * * *  /path/to/collect.sh >> /path/to/cron.log 2>&1

# Retry missing transcripts of the last 7 days, once a night
17 3 * * *    /path/to/backfill.sh

# Send a 6-hour digest
0 */6 * * *   /path/to/run_6hours.sh >> /path/to/cron.log 2>&1

# Send a daily digest at 07:00
0 7   * * *   /path/to/run_daily.sh  >> /path/to/cron.log 2>&1
```

| Script | Purpose |
|---|---|
| `collect.sh` | Runs `collect.py --auth`, then `whisper_collect.py`, then `batch_summarize.py`; re-exports the archive as soon as new videos were stored (the personal pair when `EXPORT_USER` is set in `cron.env`); schedule this frequently |
| `backfill.sh` | Once a night: retries missing transcripts of videos published within `BACKFILL_DAYS` (default 7) through `repair.py --days`, leaving out the channels in `BACKFILL_EXCLUDE_CHANNELS`, and re-exports the archive when a summary was written; logs to `backfill.log`. Captions often appear hours or days after the release |
| `run_6hours.sh` | Renders and emails a 6-hour digest via `report.py` |
| `run_12hours.sh` | Renders and emails a 12-hour digest via `report.py` |
| `run_daily.sh` | Renders and emails a 24-hour digest via `report.py` |

Each report script activates the virtual environment, renders the HTML, sends the email, and cleans up HTML files older than 7 days.

`collect.sh` regenerates the export archive as soon as a run has changed what the archive shows: `collect.py`
exits with code `10` both when it stored a new video and when it wrote the summary a stored-but-incomplete
entry was missing (`0` when it ran fine but changed nothing), and the script chains the export onto that code.
`repair.py` uses the same code, so a repair run can be chained the same way:
`python repair.py --fix-links; [ $? -eq 10 ] && python export.py --all --output yt.html` — a `--dry-run` always
exits `0`.

It also survives a broken OAuth setup. Every run is bounded by `timeout -k 30s $COLLECT_TIMEOUT` (default 30 minutes), and when `token.pickle` is missing the subscription run is skipped outright — without a usable token `build_service()` opens a browser prompt that under cron blocks forever instead of failing. On exit code `11` (`EXIT_AUTH_FAILED`: no usable token, a refused refresh, a 401 on `subscriptions.list`, or an account with no subscriptions) — and on a timeout of the subscription run — the collection is repeated from `$CHANNELS_FILE`, one `UC...` ID per line, which needs neither token nor quota. A missing channel file is logged as an error and leaves the run failed rather than silently doing nothing. Exhausted API quota (403) does **not** trigger the fallback, and neither does a network failure: those stay exit `1`, because a blip must not cost a second full pass over every channel.

Host-specific settings do not live in the scripts — copy `cron.env.example` to `cron.env` (gitignored)
next to them and fill it in:

| Variable | Used by | Meaning |
|---|---|---|
| `EXPORT_OUTPUT` | `collect.sh`, `ingest_worker.sh`, `backfill.sh` | Where the archive is written; must be the file the web server serves, because the export bakes its basename into the page as the update-manifest URL. Default: `<repo>/yt.html` |
| `SYNC_URL` | `collect.sh`, `ingest_worker.sh`, `backfill.sh` | Sync server base URL embedded into the archive. Leave it unset and the export drops the sync UI entirely — no login, no account display, no ingest button; the scripts log a warning in that case |
| `EXPORT_USER` | `collect.sh`, `ingest_worker.sh`, `backfill.sh` | Sync account whose personal view `EXPORT_OUTPUT` becomes (unread + recently added read + bookmarked), with the unfiltered archive written beside it as `<name>.full.html`. Unset: one unfiltered archive, as before |
| `EXPORT_READ_DAYS` | `collect.sh`, `ingest_worker.sh`, `backfill.sh` | How long a read video stays in that personal view after it entered the store; bookmarks ignore it. Default: `30` |
| `DIGEST_TO` | `run_*.sh` | Recipient of the digest mails; the scripts abort when it is unset |
| `CHANNELS_FILE` | `collect.sh` | Channel list used when OAuth is unusable: one `UC...` ID per line, `#` comments at column 0 only. Default: `<repo>/channels.txt`, which is gitignored — put it on the host by hand |
| `COLLECT_TIMEOUT` | `collect.sh` | Upper bound per collect run, any `timeout` duration. Default: `30m`. Raise it while a large backlog is being worked off |
| `BACKFILL_DAYS` | `backfill.sh` | How many days back missing transcripts are retried. Default: `7` |
| `BACKFILL_EXCLUDE_CHANNELS` | `backfill.sh` | Channel IDs (comma-separated) the nightly retry leaves out. Default: none |
| `BACKFILL_TIMEOUT` | `backfill.sh` | Upper bound for the nightly retry. Default: `60m` |

The scripts source `cron.env`, so an assignment there wins over a variable set in the crontab line.

Chaining the export with a plain `&&` instead would re-export on every run — each export stamps a fresh
timestamp, so the archive's "new videos" banner would be permanently lit for every open browser tab.

## Architecture

| File | Role |
|---|---|
| `collect.py` | Collect-phase CLI: resolves channels, fetches videos/transcripts/summaries, writes to `data/` |
| `report.py` | Report-phase CLI: reads `data/`, renders HTML, optional SMTP send |
| `export.py` | Export CLI: renders a self-contained HTML archive with client-side search, channel/tag/read/bookmark filters, sort (publish date, date added, channel, title), and pagination; `--user` renders a personal view plus the full archive beside it |
| `export_stats.py` | Appends one line per personal export to `data/export_stats.jsonl` and reads the series back for the backlog tooltip; series are keyed by user, `--read-days` and time window |
| `sync_state.py` | Read-only access to the sync server's per-user read and bookmark flags; shared by `export.py --user` and `ebook.py --user` |
| `batch_summarize.py` | Batch mode (`LLM_BATCH_MODEL`): stores the answers of finished batches, falls back to a sync summary for failed ones, and submits newly collected videos as one batch |
| `whisper_collect.py` / `whisper_transcribe.py` | Transcribe videos of caption-less channels (`WHISPER_CHANNELS`) from their audio via OpenRouter speech-to-text, then summarize |
| `repair.py` | Repair CLI: re-fetches missing transcripts and re-summarizes missing/broken summaries (also re-generates tags with `--force-summarize`); `--remap-tags` rewrites stored tags through the controlled vocabulary and `tag_aliases.json`, no LLM calls; `--fill-durations` looks up missing video durations |
| `recover_from_export.py` | Restores store entries from a previously exported HTML file; inserts missing DB rows and summary files; leaves existing entries untouched; supports `--dry-run` |
| `store.py` | SQLite + file store: `data/videos.db` (metadata + tags as JSON array), `data/transcripts/<id>.txt`, `data/summaries/<id>.html`; `update_tags()` writes only the tags column |
| `tags.py` | Controlled German tag vocabulary (161 tags in ten groups) and the gate that enforces it: `canonicalize()` accepts an exact hit, a case-only difference, or a `tag_aliases.json` alias, rejects everything else, deduplicates and caps at `MAX_TAGS` (3); CLI: `--list`, `--candidates [--min N]`, `--build-aliases [--limit N] [--model M] [--dry-run]` |
| `summarize.py` | All-in-one CLI: fetch + render in a single pass (no store involvement) |
| `proxies.py` | Proxy selection shared by `transcripts.py`, `feeds.py` and `ytdlp_meta.py`: `proxy_chain()` returns a probed `SOCKS_PROXY_URL` first and `WEBSHARE_PROXY_URL` second, empty under `--no-proxy`; the SOCKS probe (TCP connect + SOCKS5 greeting, cached per process) is what keeps a configured-but-dead tunnel from being used |
| `feeds.py` | Quota-free video discovery through the channel RSS feed; returns `None` when the ~15-entry feed cannot cover the window, so the caller falls back to the API for that channel |
| `youtube_client.py` | YouTube Data API v3 wrapper (OAuth, subscriptions, video search, channel resolution); derives a channel's uploads playlist ID (`UC…` → `UU…`) instead of spending a quota unit per channel per run on `channels().list` |
| `video_chapters.py` | A video's chapter marks for the summary prompt, from yt-dlp, cached in `data/chapters/<id>.json` |
| `ytdlp_meta.py` | Quota-free single-video metadata via yt-dlp, used by `collect.py --video`; also caches the run's chapter marks; same dict shape as the API path, `None` on failure, retried through each proxy in turn (SOCKS before Webshare) |
| `transcripts.py` | `youtube-transcript-api` wrapper; language selection, timestamp formatting, error handling; the first request already goes through the best proxy available (SOCKS before Webshare, no direct-first step); on `ip_blocked` it works down the rest of the chain, on `country_blocked` it retries with a country-pinned Webshare proxy; `requests.exceptions.ProxyError` / `ConnectionError` caught and mapped to `unavailable`; logs proxy config on startup |
| `openrouter.py` | LLM client (OpenRouter by default, or any OpenAI-compatible endpoint); returns `(summary_html, tags)` tuple — structured HTML with chronological sections, proportional depth, and timestamp links, plus 2–3 tags extracted from a `<!-- tags: ... -->` comment appended by the model and run through `tags.canonicalize()`, so only entries from the controlled vocabulary are ever stored; `max_tokens=16384`; rejects unusable output (`SummaryRejected`) when the response was truncated at the output cap or degenerated into a repetition loop, so the video is stored without a summary instead of with garbage; repairs timestamp links whose `t=` offset does not match the visible `MM:SS` label and anchors the model closed with the wrong tag |
| `renderer.py` | Jinja2 renderer; writes the final HTML report; accepts `lang=` kwarg; sanitizes summaries at render time to strip any trailing incomplete HTML tag (guards against LLM output truncated mid-tag) |
| `i18n.py` | UI string dicts for `de` (default) and `en`; `get_strings()` and `resolve_lang()` helpers used by the renderer |
| `template.html.j2` | Self-contained dark-theme HTML report template; read/bookmark buttons with state persisted in browser `localStorage`; all UI strings sourced from `i18n.py` via `{{ t.xxx }}` |
| `export.html.j2` | Export template: dark-theme CSS, controls bar, JS-rendered cards, search/date/channel/tag/read/bookmark/length filters (each with a visible label), sort, pagination; the header shows the archive's total runtime and the results count that of the current selection, both as `dd:hh:mm` behind the video count; channel name on each card is clickable and toggles the channel filter; in-page language selector with flag emoji (cookie `yt_lang`, browser fallback); full `de`/`en` string set in the embedded `I18N` object; sync bar shows "Ingest" button when `can_ingest` is true |
| `state.py` | Reads/writes `last_run.json` (per-channel ISO timestamps) |
| `send_mail.py` | SMTP email sender |
| `sync-server/sync_server.py` | Standalone Flask sync service: magic-link auth (STARTTLS port 587 or SSL port 465) plus passkey login (WebAuthn, pages in `sync-server/templates/passkey.html`), per-user read/bookmark state in SQLite, last-write-wins merge; `POST /api/ingest` appends video ID to `INGEST_QUEUE` and returns 202; `/api/whoami` returns `can_ingest` flag |
| `userscript/yt-ingest.user.js` | Browser userscript: a "Zusammenfassen" button on YouTube that queues the current video through your logged-in archive page |
| `ingest_worker.sh` | Cron script that drains `INGEST_QUEUE` by calling `collect.py --video <id>` for each entry; logs to `data/ingest_worker.log` |

## Limitations

### YouTube API quota
The YouTube Data API has a daily quota of **10,000 units**. Fetching videos from many channels in a single run can exhaust this quickly. The tool stops gracefully when the quota is exceeded, but remaining channels are skipped for that run.

### Transcript availability
- Transcript languages are requested in the order defined by `TRANSCRIPT_LANGS` (default: `de,en`). Videos without a matching transcript fall back to any available language; if no transcript exists at all a "no transcript" notice is shown.
- **Live streams**, **Shorts**, and some copyright-claimed videos may have no transcript.
- **Region-locked videos** are detected via `VideoUnplayable`. Only videos whose unplayable reason explicitly mentions "country" or "region" are treated as geo-blocked. When `WEBSHARE_PROXY_URL` is set, the tool automatically retries such videos once using a country-pinned proxy (default: `DE`, configurable via `PROXY_FALLBACK_COUNTRY`). The video is only marked `country_blocked` (permanent skip) if the retry also fails; other `VideoUnplayable` causes — including future live events — are marked `unavailable` and retried on the next run.

### IP blocking
YouTube actively blocks transcript requests from **datacenter IP addresses**. If the tool runs on a server or VPS, most transcript fetches will be blocked. Symptoms: the HTML report shows "IP blocked" notices for the majority of videos.

**Mitigation**: configure a proxy. Two kinds are supported and they are tried in a fixed order — SOCKS first, residential second:

1. `SOCKS_PROXY_URL` — a local SOCKS proxy: Tor, an `ssh -D 9050 user@host` tunnel, a VPN's own listener. It costs nothing per request, so it is used before the metered one. It is **probed** before each run's first use (a TCP connect plus, for SOCKS5, the greeting handshake): a tunnel that is configured but not currently running is skipped with a note on stderr instead of failing every fetch, and a port held by something that is not a proxy is rejected rather than trusted. Requires `PySocks` (in `requirements.txt`) — without it the proxy is skipped with a note rather than used, because `requests` cannot open a SOCKS connection at all. `socks5h://` keeps DNS resolution on the proxy side.
2. `WEBSHARE_PROXY_URL` — a residential proxy, used when no SOCKS proxy answers or when the SOCKS one is itself blocked. Full support for [Webshare](https://webshare.io) via `youtube-transcript-api`'s `GenericProxyConfig`. Geo-blocked videos are automatically retried via a country-pinned Webshare proxy (see `PROXY_FALLBACK_COUNTRY` above).

`--no-proxy` on `collect.py` and `repair.py` ignores both.

`transcripts.py` sends its **first** request through the best available proxy — a blocked datacenter IP is the normal case there. `feeds.py` and `ytdlp_meta.py` try a direct connection first and reach for the chain only when that fails.

### LLM cost and availability
When using OpenRouter, summarization costs money per token and depends on API availability. As an alternative, point the tool at a local [Ollama](https://ollama.com) instance (free, offline) by setting `LLM_BASE_URL=http://localhost:11434/v1` and `LLM_MODEL=<model>` in `.env`.

## Sensitive files (never commit)

| File/Dir | Contents |
|---|---|
| `client_secrets.json` | Google OAuth app credentials |
| `token.pickle` | Cached OAuth token |
| `.env` | API keys and SMTP credentials |
| `last_run.json` | Per-channel run state |
| `data/` | SQLite database, transcripts, and summaries |

All of the above are listed in `.gitignore`.

## License

MIT
