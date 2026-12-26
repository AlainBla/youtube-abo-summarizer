"""Persistent video store backed by SQLite + individual files.

Layout:
  data/
    videos.db               — SQLite: video metadata and status
    transcripts/<id>.<lang>.txt  — raw transcript (original language)
    transcripts/<id>.de.txt      — manual German transcript (when available)
    transcripts/<id>.en.txt      — manual English transcript (when available)
    transcripts/<id>.txt         — legacy format (still recognised)
    summaries/<id>.html     — HTML-fragment summary (one file per video)
"""

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
DB_PATH = DATA_DIR / "videos.db"
TRANSCRIPTS_DIR = DATA_DIR / "transcripts"
SUMMARIES_DIR = DATA_DIR / "summaries"

# transcript_error of a video only the channel's members can watch
# (transcripts.MEMBERS_ONLY). The row stays, so no run fetches it again, but
# no export, report or book shows it: there is nothing to read and never will be.
MEMBERS_ONLY = "members_only"


def without_members_only(entries: list[dict]) -> list[dict]:
    """The entries minus members-only videos."""
    return [e for e in entries if e.get("transcript_error") != MEMBERS_ONLY]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    video_id        TEXT PRIMARY KEY,
    channel_id      TEXT NOT NULL,
    channel_title   TEXT NOT NULL,
    title           TEXT NOT NULL,
    published_at    TEXT NOT NULL,
    thumbnail_url   TEXT NOT NULL,
    duration        TEXT,
    summary_model   TEXT,
    transcript_error TEXT,
    collected_at    TEXT NOT NULL
);
"""

# One row per video submitted to the Batch API. A row stays after its batch is
# done ("done"/"failed"): batch_summarize.py submits a video only once, so a
# video whose summary keeps failing is not paid for again every hour.
_BATCH_SCHEMA = """
CREATE TABLE IF NOT EXISTS batch_jobs (
    video_id      TEXT NOT NULL,
    batch_id      TEXT NOT NULL,
    custom_id     TEXT NOT NULL,
    model         TEXT NOT NULL,
    submitted_at  TEXT NOT NULL,
    state         TEXT NOT NULL DEFAULT 'pending',
    PRIMARY KEY (video_id, batch_id)
);
"""

_MIGRATIONS = [
    ("duration",         "ALTER TABLE videos ADD COLUMN duration TEXT"),
    ("summary_model",    "ALTER TABLE videos ADD COLUMN summary_model TEXT"),
    ("tags",             "ALTER TABLE videos ADD COLUMN tags TEXT"),
    ("transcript_lang",  "ALTER TABLE videos ADD COLUMN transcript_lang TEXT"),
]


def _conn() -> sqlite3.Connection:
    DATA_DIR.mkdir(exist_ok=True)
    TRANSCRIPTS_DIR.mkdir(exist_ok=True)
    SUMMARIES_DIR.mkdir(exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute(_SCHEMA)
    c.execute(_BATCH_SCHEMA)
    cols = {row[1] for row in c.execute("PRAGMA table_info(videos)")}
    for col, stmt in _MIGRATIONS:
        if col not in cols:
            c.execute(stmt)
    c.commit()
    return c


def _resolve_transcript_path(video_id: str, transcript_lang: str | None) -> Path | None:
    """Return the path to the original-language transcript file, or None if not found.

    Checks <id>.<lang>.txt first, then falls back to legacy <id>.txt.
    """
    if transcript_lang:
        p = TRANSCRIPTS_DIR / f"{video_id}.{transcript_lang}.txt"
        if p.exists():
            return p
    legacy = TRANSCRIPTS_DIR / f"{video_id}.txt"
    return legacy if legacy.exists() else None


def get_llm_transcript_path(video_id: str) -> Path | None:
    """Return the best transcript path for LLM input.

    Priority: <id>.de.txt → <id>.en.txt → <id>.<transcript_lang>.txt → <id>.txt.
    Returns None if no transcript file exists.
    """
    row = _conn().execute(
        "SELECT transcript_lang FROM videos WHERE video_id = ?", (video_id,)
    ).fetchone()
    transcript_lang = row["transcript_lang"] if row else None

    for lang in ["de", "en"]:
        p = TRANSCRIPTS_DIR / f"{video_id}.{lang}.txt"
        if p.exists():
            return p
    return _resolve_transcript_path(video_id, transcript_lang)


def get_video(video_id: str) -> dict | None:
    """Return stored video metadata with has_transcript and has_summary flags, or None if not found."""
    row = _conn().execute(
        "SELECT * FROM videos WHERE video_id = ?", (video_id,)
    ).fetchone()
    if row is None:
        return None
    d = dict(row)
    t_path = _resolve_transcript_path(video_id, d.get("transcript_lang"))
    d["has_transcript"] = t_path is not None
    d["has_manual_transcript"] = any(
        (TRANSCRIPTS_DIR / f"{video_id}.{lang}.txt").exists()
        for lang in ["de", "en"]
    )
    d["has_summary"] = (SUMMARIES_DIR / f"{video_id}.html").exists()
    d["tags"] = json.loads(d["tags"]) if d.get("tags") else []
    return d


def add_video(entry: dict) -> bool:
    """Insert one video entry. Returns True if inserted, False if already present.

    entry keys:
        video_id, channel_id, channel_title, title, published_at (ISO str),
        thumbnail_url, duration (ISO 8601 str|None), summary_model (str|None),
        transcript (str|None), summary (str|None), transcript_error (str|None),
        tags (list[str]|None), collected_at (ISO str).
    """
    tags = entry.get("tags")
    tags_json = json.dumps(tags, ensure_ascii=False) if tags else None
    with _conn() as c:
        try:
            c.execute(
                """INSERT INTO videos
                   (video_id, channel_id, channel_title, title, published_at,
                    thumbnail_url, duration, summary_model, transcript_error, tags,
                    transcript_lang, collected_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    entry["video_id"], entry["channel_id"], entry["channel_title"],
                    entry["title"], entry["published_at"], entry["thumbnail_url"],
                    entry.get("duration"), entry.get("summary_model"),
                    entry.get("transcript_error"), tags_json,
                    entry.get("transcript_lang"), entry["collected_at"],
                ),
            )
        except sqlite3.IntegrityError:
            return False  # duplicate video_id

    if entry.get("transcript"):
        lang = entry.get("transcript_lang")
        fname = f"{entry['video_id']}.{lang}.txt" if lang else f"{entry['video_id']}.txt"
        (TRANSCRIPTS_DIR / fname).write_text(entry["transcript"], encoding="utf-8")
    if entry.get("summary"):
        (SUMMARIES_DIR / f"{entry['video_id']}.html").write_text(
            entry["summary"], encoding="utf-8"
        )
    return True


def update_video_with_summary(
    video_id: str,
    transcript: str | None,
    summary: str | None,
    transcript_error: str | None,
    summary_model: str | None = None,
    tags: list[str] | None = None,
    transcript_lang: str | None = None,
) -> None:
    """Update transcript_error, summary_model, tags, and transcript_lang in DB; write transcript/summary files if provided.

    When transcript_lang is None, the transcript is written to the legacy <id>.txt path.
    Callers that have a lang_code should always pass transcript_lang= to ensure the
    lang-suffixed file is written and _resolve_transcript_path returns fresh content.
    """
    tags_json = json.dumps(tags, ensure_ascii=False) if tags else None
    with _conn() as c:
        c.execute(
            """UPDATE videos
               SET transcript_error = ?, summary_model = ?, tags = ?,
                   transcript_lang = COALESCE(?, transcript_lang)
               WHERE video_id = ?""",
            (transcript_error, summary_model, tags_json, transcript_lang, video_id),
        )
    if transcript is not None:
        lang = transcript_lang
        fname = f"{video_id}.{lang}.txt" if lang else f"{video_id}.txt"
        (TRANSCRIPTS_DIR / fname).write_text(transcript, encoding="utf-8")
    if summary is not None:
        (SUMMARIES_DIR / f"{video_id}.html").write_text(summary, encoding="utf-8")


def add_batch_jobs(batch_id: str, model: str, jobs: list[tuple[str, str]],
                   submitted_at: str) -> None:
    """Record a submitted batch: jobs is [(custom_id, video_id), ...]."""
    with _conn() as c:
        c.executemany(
            """INSERT OR REPLACE INTO batch_jobs
               (video_id, batch_id, custom_id, model, submitted_at, state)
               VALUES (?, ?, ?, ?, ?, 'pending')""",
            [(vid, batch_id, cid, model, submitted_at) for cid, vid in jobs],
        )


def videos_awaiting_summary(collected_since: str) -> list[dict]:
    """Rows collected at or after collected_since that have a transcript but no summary.

    Metadata only, newest first; no transcript or summary is read, so the
    hourly batch run costs one query plus a stat per recent video.
    """
    rows = _conn().execute(
        "SELECT * FROM videos WHERE collected_at >= ? ORDER BY collected_at DESC",
        (collected_since,),
    ).fetchall()
    out = []
    for row in rows:
        d = dict(row)
        if (SUMMARIES_DIR / f"{d['video_id']}.html").exists():
            continue
        if _resolve_transcript_path(d["video_id"], d.get("transcript_lang")) is None:
            continue
        out.append(d)
    return out


def pending_batch_jobs() -> list[dict]:
    """Every job still waiting for its batch, oldest batch first."""
    rows = _conn().execute(
        "SELECT * FROM batch_jobs WHERE state = 'pending' ORDER BY submitted_at, batch_id"
    ).fetchall()
    return [dict(r) for r in rows]


def batch_video_ids(pending_only: bool = False) -> set[str]:
    """Videos that have (pending_only: still have) a job in some batch."""
    q = "SELECT video_id FROM batch_jobs" + (" WHERE state = 'pending'" if pending_only else "")
    return {r[0] for r in _conn().execute(q)}


def finish_batch_job(video_id: str, batch_id: str, state: str) -> None:
    """Close one job: state is 'done' or 'failed'."""
    with _conn() as c:
        c.execute("UPDATE batch_jobs SET state = ? WHERE video_id = ? AND batch_id = ?",
                  (state, video_id, batch_id))


def update_tags(video_id: str, tags: list[str]) -> None:
    """Replace a video's tags and nothing else.

    update_video_with_summary() cannot serve here: it writes transcript_error
    and summary_model unconditionally, so a tags-only call would reset both
    columns to NULL.
    """
    with _conn() as c:
        c.execute(
            "UPDATE videos SET tags = ? WHERE video_id = ?",
            (json.dumps(tags, ensure_ascii=False) if tags else None, video_id),
        )


def update_duration(video_id: str, duration: str) -> None:
    """Set a video's duration (ISO 8601) and nothing else."""
    with _conn() as c:
        c.execute("UPDATE videos SET duration = ? WHERE video_id = ?", (duration, video_id))


def get_videos_since(since: datetime, with_transcripts: bool = True) -> list[dict]:
    """Return all stored videos published at or after `since`, newest first.

    Loads summary from file; loads transcript from file too unless
    with_transcripts=False, in which case entry["transcript"] is always None.
    Skipping transcript reads matters when a caller (e.g. the ebook exporter)
    only needs metadata/summaries but the store holds thousands of videos.
    """
    rows = _conn().execute(
        "SELECT * FROM videos WHERE published_at >= ? ORDER BY published_at DESC",
        (since.astimezone(timezone.utc).isoformat(),),
    ).fetchall()

    result = []
    for row in rows:
        d = dict(row)
        if with_transcripts:
            t_path = _resolve_transcript_path(d["video_id"], d.get("transcript_lang"))
            d["transcript"] = t_path.read_text(encoding="utf-8") if t_path else None
        else:
            d["transcript"] = None
        s_path = SUMMARIES_DIR / f"{d['video_id']}.html"
        d["summary"] = s_path.read_text(encoding="utf-8") if s_path.exists() else None
        d["tags"] = json.loads(d["tags"]) if d.get("tags") else []
        result.append(d)
    return result


def get_all_videos(with_transcripts: bool = True) -> list[dict]:
    """Return all stored videos, newest first.

    Loads summary from file; loads transcript from file too unless
    with_transcripts=False, in which case entry["transcript"] is always None.
    Skipping transcript reads matters when a caller (e.g. the ebook exporter)
    only needs metadata/summaries but the store holds thousands of videos.
    """
    rows = _conn().execute(
        "SELECT * FROM videos ORDER BY published_at DESC"
    ).fetchall()

    result = []
    for row in rows:
        d = dict(row)
        if with_transcripts:
            t_path = _resolve_transcript_path(d["video_id"], d.get("transcript_lang"))
            d["transcript"] = t_path.read_text(encoding="utf-8") if t_path else None
        else:
            d["transcript"] = None
        s_path = SUMMARIES_DIR / f"{d['video_id']}.html"
        d["summary"] = s_path.read_text(encoding="utf-8") if s_path.exists() else None
        d["tags"] = json.loads(d["tags"]) if d.get("tags") else []
        result.append(d)
    return result


def _unlink_video_files(video_id: str) -> None:
    """Remove every file belonging to one video: transcripts and summary.

    Both the plain ``<id>.txt`` and the per-language ``<id>.<lang>.txt``
    variants, because either form may be the only one on disk (see
    ``_resolve_transcript_path()``); leaving one behind would make a later run
    read a transcript for a row that no longer exists.
    """
    for path in TRANSCRIPTS_DIR.glob(f"{video_id}.*.txt"):
        path.unlink(missing_ok=True)
    (TRANSCRIPTS_DIR / f"{video_id}.txt").unlink(missing_ok=True)
    (SUMMARIES_DIR / f"{video_id}.html").unlink(missing_ok=True)
    # The chapter cache (video_chapters.py, which imports this module).
    (DATA_DIR / "chapters" / f"{video_id}.json").unlink(missing_ok=True)


def delete_videos(video_ids) -> int:
    """Delete the given entries and their files. Returns how many rows went.

    An ID the store does not hold is silently skipped rather than an error:
    the callers work from a selection they made themselves, and a row that
    disappeared in between is the outcome they wanted anyway.
    """
    ids = list(dict.fromkeys(video_ids))
    if not ids:
        return 0
    with _conn() as c:
        placeholders = ",".join("?" * len(ids))
        rows = c.execute(
            f"SELECT video_id FROM videos WHERE video_id IN ({placeholders})", ids
        ).fetchall()
        present = [r["video_id"] for r in rows]
        for vid_id in present:
            _unlink_video_files(vid_id)
        if present:
            c.execute(
                f"DELETE FROM videos WHERE video_id IN ({','.join('?' * len(present))})",
                present,
            )
    return len(present)


def prune_older_than(days: int = 7) -> int:
    """Delete entries and their files older than `days` days by published_at.

    Returns the number of entries removed.
    """
    cutoff = (datetime.now(tz=timezone.utc) - timedelta(days=days)).isoformat()
    with _conn() as c:
        rows = c.execute(
            "SELECT video_id FROM videos WHERE published_at < ?", (cutoff,)
        ).fetchall()
    return delete_videos(r["video_id"] for r in rows)
