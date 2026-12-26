"""A video's chapter marks, as the uploader set them, for the summary prompt.

YouTube builds chapters from the timestamps in a video's description
("0:00 Intro", "4:12 ..."); yt-dlp reports them as ``chapters`` with
``start_time`` and ``title``. They are cached per video in
``data/chapters/<id>.json`` -- an empty list too, so a video without chapters
costs one yt-dlp run, not one per summary. ``ytdlp_meta.get_video_metadata()``
fills the cache whenever it runs anyway (durations, Ingest), so most videos
never need a run of their own.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import store

CHAPTERS_DIR = store.DATA_DIR / "chapters"

# More than this many chapters is a table of contents, not an outline the
# summary can follow; the prompt gets the first MAX_CHAPTERS.
MAX_CHAPTERS = 60
_MAX_TITLE = 120


def parse(info: dict | None) -> list[tuple[int, str]]:
    """[(start_seconds, title), ...] from a yt-dlp info dict, in time order.

    Entries without a usable start or title are dropped. Fewer than two
    chapters is no outline at all and yields [].
    """
    out = []
    for ch in (info or {}).get("chapters") or []:
        try:
            start = int(float(ch.get("start_time")))
        except (TypeError, ValueError):
            continue
        title = " ".join(str(ch.get("title") or "").split())[:_MAX_TITLE]
        if start >= 0 and title:
            out.append((start, title))
    out.sort(key=lambda c: c[0])
    return out[:MAX_CHAPTERS] if len(out) >= 2 else []


def _path(video_id: str) -> Path:
    return CHAPTERS_DIR / f"{video_id}.json"


def save(video_id: str, chapters: list[tuple[int, str]]) -> None:
    """Cache a video's chapters; [] records "has none". Never raises."""
    try:
        CHAPTERS_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _path(video_id).with_suffix(".tmp")
        tmp.write_text(json.dumps([[s, t] for s, t in chapters], ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, _path(video_id))
    except OSError as exc:
        print(f"    [chapters] Cache nicht geschrieben: {exc}", file=sys.stderr)


def load_cached(video_id: str) -> list[tuple[int, str]] | None:
    """The cached chapters, or None when nothing is cached (or it is unreadable)."""
    try:
        raw = json.loads(_path(video_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        return [(int(s), str(t)) for s, t in raw]
    except (TypeError, ValueError):
        return None


def for_video(video_id: str, no_proxy: bool = False) -> list[tuple[int, str]]:
    """The video's chapters, from the cache or one yt-dlp run; [] when none.

    A failed yt-dlp run is not cached, so the next summary asks again; it
    never stops a summary -- chapters are a hint, not a requirement.
    """
    cached = load_cached(video_id)
    if cached is not None:
        return cached
    info = _fetch_info(video_id, no_proxy)
    if info is None:
        return []
    chapters = parse(info)
    save(video_id, chapters)
    return chapters


def _fetch_info(video_id: str, no_proxy: bool) -> dict | None:
    """One yt-dlp run (a seam: tests replace it, so no test ever spawns yt-dlp)."""
    import ytdlp_meta  # late: ytdlp_meta imports this module
    return ytdlp_meta.get_video_info(video_id, no_proxy=no_proxy)


def delete(video_id: str) -> None:
    """Remove a video's cached chapters, if any."""
    try:
        _path(video_id).unlink()
    except OSError:
        pass
