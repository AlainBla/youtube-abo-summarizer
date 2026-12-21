"""repair.py --days / --exclude-channel, and the whisper_failed guard.

backfill.sh runs `repair.py --days 7 --exclude-channel ...` every night. A
bare run must not re-fetch captions for a whisper_failed video: the failed
fetch would overwrite the marker with "unavailable", and whisper_collect.py
would pay for the same hopeless audio again.
"""
import os
import sys
import types
from datetime import datetime, timezone

REPO = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, REPO)

import repair
import store

NOW = datetime(2026, 12, 21, 3, 0, tzinfo=timezone.utc)


def _e(vid, published, channel="UCa", **kw):
    return {"video_id": vid, "channel_id": channel, "published_at": published, **kw}


def test_days_keeps_only_the_window():
    entries = [_e("new", "2026-12-20T10:00:00Z"), _e("edge", "2026-12-14T03:00:00+00:00"),
               _e("old", "2026-12-13T10:00:00Z")]
    kept = repair.select_entries(entries, days=7, now=NOW)
    assert [e["video_id"] for e in kept] == ["new", "edge"]


def test_unreadable_date_is_kept():
    kept = repair.select_entries([_e("x", None), _e("y", "garbage")], days=7, now=NOW)
    assert [e["video_id"] for e in kept] == ["x", "y"]


def test_excluded_channels_are_dropped():
    entries = [_e("a", "2026-12-20T10:00:00Z", "UCtaz"), _e("b", "2026-12-20T10:00:00Z", "UCok")]
    kept = repair.select_entries(entries, exclude_channels=["UCtaz", " ", ""])
    assert [e["video_id"] for e in kept] == ["b"]


def test_no_filters_keep_everything():
    entries = [_e("a", "2010-01-01T00:00:00Z")]
    assert repair.select_entries(entries, exclude_channels=[""]) == entries


def _run(monkeypatch, entries, video=None, days=None, exclude=None):
    fetched = []
    monkeypatch.setattr(repair, "parse_args", lambda: types.SimpleNamespace(
        dry_run=False, video=video, force_summarize=False, no_proxy=False, model="m",
        fix_links=False, remap_tags=False, fill_durations=False,
        days=days, exclude_channel=exclude))
    monkeypatch.setattr(repair.tr, "log_proxy_config", lambda **kw: None)
    monkeypatch.setattr(repair.tr, "get_transcript",
                        lambda vid: (fetched.append(vid), (None, None, "unavailable"))[1])
    monkeypatch.setattr(repair.time, "sleep", lambda s: None)
    monkeypatch.setattr(store, "get_all_videos", lambda **kw: entries)
    monkeypatch.setattr(store, "batch_video_ids", lambda **kw: set())
    monkeypatch.setattr(store, "update_video_with_summary", lambda *a, **kw: None)
    repair.main()
    return fetched


def _missing(vid, error=None, channel="UCa", published="2026-12-20T10:00:00Z"):
    return _e(vid, published, channel, title="T", channel_title="C", transcript=None,
              summary=None, transcript_error=error, summary_model=None, tags=None)


def test_bare_run_skips_whisper_failed_and_country_blocked(monkeypatch):
    entries = [_missing("a"), _missing("w", "whisper_failed"), _missing("c", "country_blocked")]
    assert _run(monkeypatch, entries) == ["a"]


def test_named_whisper_failed_video_is_retried(monkeypatch):
    assert _run(monkeypatch, [_missing("w", "whisper_failed")], video="w") == ["w"]


def test_main_applies_window_and_exclusion(monkeypatch):
    now = datetime.now(timezone.utc)
    recent = now.isoformat()
    entries = [_missing("keep", published=recent), _missing("taz", channel="UCtaz", published=recent),
               _missing("old", published="2020-01-01T00:00:00Z")]
    assert _run(monkeypatch, entries, days=7, exclude="UCtaz") == ["keep"]
