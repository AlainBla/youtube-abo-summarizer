"""Fetch and clean YouTube video transcripts."""

import os
from collections import Counter
from urllib.parse import urlparse, urlunparse

from dotenv import load_dotenv
import requests.exceptions
from youtube_transcript_api import (
    YouTubeTranscriptApi, NoTranscriptFound, TranscriptsDisabled,
    IpBlocked, RequestBlocked, VideoUnplayable, CouldNotRetrieveTranscript,
)
from youtube_transcript_api._transcripts import TranscriptList
from youtube_transcript_api.proxies import GenericProxyConfig

import proxies

load_dotenv()

_langs_env = os.getenv("TRANSCRIPT_LANGS", "de,en")
PREFERRED_LANGS = [l.strip() for l in _langs_env.split(",") if l.strip()]

_FALLBACK_COUNTRY = os.getenv("PROXY_FALLBACK_COUNTRY", "DE").upper()

# One API object per proxy URL. Building them lazily rather than at import time
# is what lets proxies.socks_proxy_url() probe the tunnel: a probe is a network
# syscall, and `import transcripts` happens in repair.py --fix-links and in the
# test suite, neither of which fetches anything.
_api_cache: dict[str | None, YouTubeTranscriptApi] = {}


def _make_api(proxy_url: str | None) -> YouTubeTranscriptApi:
    cfg = GenericProxyConfig(http_url=proxy_url, https_url=proxy_url) if proxy_url else None
    return YouTubeTranscriptApi(proxy_config=cfg)


def _api_for(proxy_url: str | None) -> YouTubeTranscriptApi:
    if proxy_url not in _api_cache:
        _api_cache[proxy_url] = _make_api(proxy_url)
    return _api_cache[proxy_url]


def _primary_api() -> YouTubeTranscriptApi:
    """The API object the first attempt uses: the best proxy, or direct.

    Unlike feeds.py and ytdlp_meta.py this module has never tried a direct
    connection first -- YouTube blocks a server's own IP for transcript
    requests far more readily than for a watch page or a feed, so the proxy is
    the primary path here, not the retry.
    """
    chain = proxies.proxy_chain()
    return _api_for(chain[0] if chain else None)


def _country_proxy_url(proxy_url: str, country: str) -> str | None:
    """Derive a country-pinned Webshare proxy URL by appending -COUNTRY to the username.

    Webshare-specific, hence the scheme guard: a SOCKS tunnel has no such
    convention, and rewriting its credentials would produce a URL that only
    fails.
    """
    try:
        p = urlparse(proxy_url)
        if not p.scheme.lower().startswith("http"):
            return None
        if not p.username or f"-{country}" in p.username.upper():
            return None
        netloc = f"{p.username}-{country}:{p.password}@{p.hostname}:{p.port}"
        return urlunparse(p._replace(netloc=netloc))
    except Exception:
        return None


def log_proxy_config(no_proxy: bool = False) -> None:
    lines = proxies.describe(no_proxy=no_proxy)
    if not lines:
        print("[transcripts] Kein Proxy konfiguriert — direkte Verbindung.", flush=True)
        return
    for line in lines:
        print(f"[transcripts] {line}", flush=True)


def _original_language(captions_json: dict) -> str | None:
    """The original spoken language according to YouTube's audio-track data.

    A video with AI dubbing carries one audio track per language and an
    auto-generated caption track for each of them, listed alphabetically by
    language *name* -- so "Arabic (auto-generated)" comes first and used to be
    taken for the original. Every audio track lists its caption tracks, and the
    first one it lists is the original speech (the manual track if there is
    one, else the original ASR) for all of them alike; that index is used, by
    majority, so it does not depend on which dub YouTube picks as the default
    for this request. None when the data is missing.
    """
    tracks = captions_json.get("captionTracks") or []
    firsts = [
        a["captionTrackIndices"][0]
        for a in captions_json.get("audioTracks") or []
        if a.get("captionTrackIndices")
    ]
    if not firsts:
        return None
    idx = Counter(firsts).most_common(1)[0][0]
    if not 0 <= idx < len(tracks):
        return None
    return tracks[idx].get("languageCode") or None


def _list_transcripts(api: YouTubeTranscriptApi, video_id: str):
    """(TranscriptList, original-language hint) from a single request.

    api.list() discards the audio-track data the hint is read from, so the
    captions JSON is fetched through the same internal call list() makes and
    the list built from it with the library's own factory. Anything that is
    not the real class (a test double), or a library whose internals moved,
    takes the plain api.list() path without a hint.
    """
    fetcher = getattr(api, "_fetcher", None) if isinstance(api, YouTubeTranscriptApi) else None
    if fetcher is not None and hasattr(fetcher, "_fetch_captions_json"):
        captions_json = fetcher._fetch_captions_json(video_id)
        return (
            TranscriptList.build(fetcher._http_client, video_id, captions_json),
            _original_language(captions_json),
        )
    return api.list(video_id), None


def _base_lang(code: str) -> str:
    return code.split("-")[0].lower()


def _fetch_original(api: YouTubeTranscriptApi, video_id: str) -> tuple[str | None, str | None, str | None]:
    """Fetch transcript in the video's original language. Returns (text, lang_code, error)."""
    try:
        transcript_list, hint = _list_transcripts(api, video_id)
        # Convert to list once so we can iterate multiple times safely
        all_transcripts = list(transcript_list)

        # YouTube said which language is spoken: take that language's manual
        # track, else its ASR track ("en-US" manual and "en" ASR are one language).
        if hint:
            for generated in (False, True):
                for t in all_transcripts:
                    if t.is_generated == generated and _base_lang(t.language_code) == _base_lang(hint):
                        return _to_text(t.fetch()), t.language_code, None

        # Find original language via the first auto-generated transcript
        orig_lang = None
        for t in all_transcripts:
            if t.is_generated:
                orig_lang = t.language_code
                break

        if orig_lang is None:
            # No auto-generated transcript — take first available
            if not all_transcripts:
                return None, None, "unavailable"
            t = all_transcripts[0]
            return _to_text(t.fetch()), t.language_code, None

        # Prefer manually created transcript in original language (higher quality)
        try:
            t = transcript_list.find_manually_created_transcript([orig_lang])
            return _to_text(t.fetch()), t.language_code, None
        except NoTranscriptFound:
            pass

        # Fall back to auto-generated
        t = transcript_list.find_generated_transcript([orig_lang])
        return _to_text(t.fetch()), t.language_code, None

    except IpBlocked:
        print(f"    [BLOCKED] YouTube blockiert diese IP für Transkript-Anfragen (video_id={video_id}).")
        return None, None, "ip_blocked"
    except RequestBlocked:
        print(f"    [BLOCKED] Anfrage von YouTube abgelehnt (Rate Limit?) für video_id={video_id}.")
        return None, None, "rate_limited"
    except (NoTranscriptFound, TranscriptsDisabled):
        return None, None, "unavailable"
    except VideoUnplayable as e:
        reason_lower = (e.reason or "").lower()
        if any(kw in reason_lower for kw in ("country", "region")):
            return None, None, "country_blocked"
        if is_members_only_reason(reason_lower):
            print(f"    [INFO] Nur für Kanalmitglieder (members_only) für video_id={video_id}.")
            return None, None, MEMBERS_ONLY
        print(f"    [INFO] Video nicht abspielbar für video_id={video_id}: {e}")
        return None, None, "unavailable"
    except CouldNotRetrieveTranscript as e:
        print(f"    [ERROR] {type(e).__name__} für video_id={video_id}: {e}")
        return None, None, "unavailable"
    except (requests.exceptions.ProxyError, requests.exceptions.ConnectionError) as e:
        print(f"    [ERROR] Proxy/Netzwerkfehler für video_id={video_id}: {e}")
        return None, None, "unavailable"


# A video only the channel's paying members can watch: no caption track and no
# audio is reachable for us, now or later. Such a video is stored with this
# marker so no later run asks again, and every view of the store leaves it out
# (store.without_members_only(); the same string as store.MEMBERS_ONLY).
MEMBERS_ONLY = "members_only"
_MEMBERS_ONLY_KEYWORDS = ("members-only", "members only", "join this channel")


def is_members_only_reason(reason: str | None) -> bool:
    """True when YouTube's "unplayable" reason says the video is members-only."""
    reason_lower = (reason or "").lower()
    return any(kw in reason_lower for kw in _MEMBERS_ONLY_KEYWORDS)


def _fetch_manual(api: YouTubeTranscriptApi, video_id: str, preferred_langs: list[str]) -> tuple[str | None, str | None]:
    """Fetch the best available manually created transcript in preferred_langs.
    Returns (text, lang_code) or (None, None) if none found.
    Errors treated as not found.
    """
    try:
        transcript_list = api.list(video_id)
        for lang in preferred_langs:
            try:
                t = transcript_list.find_manually_created_transcript([lang])
                return _to_text(t.fetch()), t.language_code
            except NoTranscriptFound:
                continue
    except IpBlocked:
        print(f"    [WARN] IP geblockt beim Abrufen manueller Transkripte für video_id={video_id}.")
    except RequestBlocked:
        print(f"    [WARN] Rate limit beim Abrufen manueller Transkripte für video_id={video_id}.")
    except Exception:
        pass
    return None, None


def get_transcript_no_proxy(video_id: str) -> tuple[str | None, str | None, str | None]:
    """Like get_transcript() but always uses a direct connection, ignoring every proxy."""
    return _fetch_original(_api_for(None), video_id)


def _blocked_retry_urls(chain: list[str]) -> list[str]:
    """The URLs to try after the primary one answered "blocked", in order.

    Whatever is left of the chain first -- with a SOCKS tunnel in front, that
    is the Webshare proxy, which is exactly the point of the ordering -- and
    the country-pinned Webshare URL last, because it was the only retry this
    module had before and a Webshare-only setup must keep it.
    """
    urls = list(chain[1:])
    for url in chain:
        pinned = _country_proxy_url(url, _FALLBACK_COUNTRY)
        if pinned and pinned not in urls:
            urls.append(pinned)
    return urls


def get_transcript(video_id: str) -> tuple[str | None, str | None, str | None]:
    """Return (transcript_text, lang_code, error_reason).

    Always returns the transcript in the video's original language.
    error_reason is None on success, otherwise one of:
      "ip_blocked", "rate_limited", "unavailable", "country_blocked", "members_only"
    """
    chain = proxies.proxy_chain()
    text, lang, reason = _fetch_original(_api_for(chain[0] if chain else None), video_id)

    if reason == "ip_blocked":
        for url in _blocked_retry_urls(chain):
            print(f"    [RETRY] IP geblockt, versuche {proxies.redact(url)} für video_id={video_id}.")
            text, lang, reason = _fetch_original(_api_for(url), video_id)
            if reason != "ip_blocked":
                break

    if reason == "country_blocked":
        for url in chain:
            pinned = _country_proxy_url(url, _FALLBACK_COUNTRY)
            if not pinned:
                continue
            print(f"    [RETRY] Video geo-gesperrt, versuche {_FALLBACK_COUNTRY}-Proxy für video_id={video_id}.")
            text, lang, reason = _fetch_original(_api_for(pinned), video_id)
            if reason != "country_blocked":
                return text, lang, reason
        print(f"    [BLOCKED] Video in dieser Region gesperrt (country_blocked) für video_id={video_id}.")

    return text, lang, reason


def get_manual_transcript(video_id: str, preferred_langs: list[str] = PREFERRED_LANGS) -> tuple[str | None, str | None]:
    """Return (transcript_text, lang_code) for the best manually created DE/EN transcript.
    Returns (None, None) if no manual transcript is available in preferred_langs.
    """
    return _fetch_manual(_primary_api(), video_id, preferred_langs)


def _marker(seconds: int) -> str:
    """A segment marker: [M:SS], or [H:MM:SS] from the first hour on.

    Same shape as the summary's link labels (renderer._seconds_to_label). A
    minute count past 59 ("[220:13]") is a form models do not read as a time:
    on a 3:44 h video one stopped using the markers at 22:00 and invented
    round labels up to 6:30:00 (znzYWHPv1WY).
    """
    h, m, s = seconds // 3600, (seconds % 3600) // 60, seconds % 60
    return f"[{h}:{m:02d}:{s:02d}]" if h else f"[{m}:{s:02d}]"


def _to_text(entries) -> str:
    """Format transcript with [M:SS] / [H:MM:SS] timestamp markers.

    The marker interval scales with video length to keep token count manageable:
      < 30 min  → every 30 s
      30–120 min → every 60 s
      > 120 min  → every 120 s
    """
    entries = list(entries)
    if not entries:
        return ""

    total_seconds = entries[-1].start
    if total_seconds < 1800:
        INTERVAL = 30
    elif total_seconds < 7200:
        INTERVAL = 60
    else:
        INTERVAL = 120

    result = []
    current_start = None
    current_texts = []

    for entry in entries:
        if current_start is None or entry.start >= current_start + INTERVAL:
            if current_texts:
                s = int(current_start)
                result.append(f"{_marker(s)} {' '.join(current_texts)}")
            current_start = entry.start
            current_texts = [entry.text]
        else:
            current_texts.append(entry.text)

    if current_texts and current_start is not None:
        s = int(current_start)
        result.append(f"{_marker(s)} {' '.join(current_texts)}")

    return "\n".join(result)
