#!/usr/bin/env python3
"""A running record of how big the personal export was, run after run.

Every ``export.py --user`` run appends one line to ``data/export_stats.jsonl``
naming how many videos survived the personal filter. Read back, those lines
answer the only question the number in the header cannot: is the backlog
growing or shrinking? The archive shows it as a tooltip on its video count --
today, seven days ago, thirty, ninety.

A line is only comparable to lines produced under the same rules, so each one
carries its own fingerprint: the user, ``--read-days`` and the time window. A
run with a different ``--read-days`` starts a separate series rather than
bending the old one -- changing the filter must not look like the backlog
moved. Older series stay in the file; they are simply not what the current
page asks for.

Deliberately JSON Lines and not a table in ``videos.db``: the file is appended
to from a cron job, read by eye when something looks odd, and survives a
half-written line (a killed write) without a migration -- ``load()`` skips
what it cannot parse instead of failing the export that follows.
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import store

STATS_PATH = store.DATA_DIR / "export_stats.jsonl"

# The tooltip's columns, in days. 90 is spoken of as "3 Monate" in the UI.
BACKLOG_WINDOWS = (7, 30, 90)
# How far back the panel's chart of daily datapoints reaches -- the longest
# tooltip window, so the chart never shows less history than the text names.
DAILY_DAYS = 90


def window_label(all_videos: bool, hours: int | None) -> str:
    """The time window as one comparable string ("all" or "hours:48").

    Part of the fingerprint: the same store yields a different count under
    ``--all`` than under ``--hours 48``, and plotting the two as one line
    would invent a drop that never happened.
    """
    if all_videos or hours is None:
        return "all"
    return f"hours:{hours}"


def fingerprint(user: str, read_days: int, window: str) -> dict:
    """What makes two records comparable. Everything else is measurement."""
    return {"user": user, "read_days": read_days, "window": window}


def record(entry: dict, path: Path | None = None) -> bool:
    """Append one measurement. Never raises -- an export must not fail on it.

    The write is the least important thing this process does: the statistic is
    a convenience, the archive is the product. A full disk or a read-only
    data/ therefore costs a warning on stderr, not the export.

    `path` defaults to STATS_PATH at call time, not at import time, so a test
    can point the module somewhere else.
    """
    path = path or STATS_PATH
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return True
    except OSError as e:
        print(f"Warning: could not write {path}: {e}", file=sys.stderr)
        return False


def load(path: Path | None = None) -> list[dict]:
    """Every readable record, oldest first. A missing file means no history.

    A line that does not parse is skipped rather than fatal: a run killed
    mid-write leaves a partial line behind, and one truncated measurement must
    not cost the whole history.
    """
    path = path or STATS_PATH
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return []
    entries = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("ts"):
            entries.append(obj)
    return entries


def series(entries: list[dict], fp: dict) -> list[dict]:
    """The records that share `fp`, oldest first.

    Sorted here rather than trusted in file order, because two exports can
    finish out of order (the personal pair writes twice) and a lookup that
    walks backwards has to walk a sorted list.
    """
    matching = [
        e for e in entries
        if all(e.get(key) == value for key, value in fp.items())
    ]
    return sorted(matching, key=lambda e: e.get("ts") or "")


def _parse_ts(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _count_at(entries: list[dict], moment: datetime) -> int | None:
    """The last count recorded at or before `moment`, or None.

    At-or-before, never the nearest record: a history that starts after the
    asked-for day has no answer for it, and the honest answer is "no data"
    (the tooltip shows a dash). Reaching forward for the earliest record
    instead would report today's backlog as if it were last month's.
    """
    best = None
    for entry in entries:
        ts = _parse_ts(entry.get("ts"))
        if ts is None or ts > moment:
            continue
        count = entry.get("personal_count")
        if isinstance(count, int):
            best = count
    return best


def backlog(entries: list[dict], now: datetime, windows=BACKLOG_WINDOWS) -> dict | None:
    """The tooltip's numbers: the current count and one per window.

    `entries` is one series (see series()). Returns None when the series is
    empty -- a first-ever run has nothing to show and the page then renders no
    tooltip at all, rather than a row of dashes.
    """
    ordered = sorted(entries, key=lambda e: e.get("ts") or "")
    current = _count_at(ordered, now)
    if current is None:
        return None
    result = {"now": current}
    for days in windows:
        result[f"d{days}"] = _count_at(ordered, now - timedelta(days=days))
    return result


def _int_or_none(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def daily(entries: list[dict], now: datetime, days: int = DAILY_DAYS) -> list[list]:
    """One datapoint per UTC day for the panel's chart: ``[[day, personal, unread, total], ...]``.

    E.g. ``["2026-09-24", 2559, 2100, 6112]``. A day's values come from the
    last record of that day, the same at-or-before rule as _count_at(): the
    backlog at the end of that day. Oldest first, today included, nothing
    after `now`. A day without a run has no entry at all -- the chart spaces
    points by date, so a gap stays visible as a gap instead of being filled
    with an invented number.

    ``unread`` (the record's ``unread_count``) and ``total`` (its
    ``total_count``, the whole archive) are the chart's second and third
    line. Either is None when the record lacks it -- records written before
    ``unread_count`` existed and were not backfilled -- and the line then
    breaks there rather than bridging with an invented value.
    """
    first_day = (now - timedelta(days=days - 1)).astimezone(timezone.utc).date()
    by_day = {}
    for entry in sorted(entries, key=lambda e: e.get("ts") or ""):
        ts = _parse_ts(entry.get("ts"))
        count = entry.get("personal_count")
        if ts is None or ts > now or not isinstance(count, int):
            continue
        day = ts.astimezone(timezone.utc).date()
        if day >= first_day:
            by_day[day.isoformat()] = [
                day.isoformat(), count,
                _int_or_none(entry.get("unread_count")),
                _int_or_none(entry.get("total_count")),
            ]
    return [point for _, point in sorted(by_day.items())]
