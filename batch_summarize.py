#!/usr/bin/env python3
"""Summarize collected videos through OpenRouter's Batch API.

Batch endpoints cost about half the sync price and answer within hours, not
seconds. With LLM_BATCH_MODEL set, collect.py's channel loop stores a new
video with its transcript but without a summary, and this script -- run after
it by collect.sh -- does the rest in two steps per run:

1. Collect: every submitted batch that reached a terminal status has its
   results read; each answer goes through the same validation and repair as a
   sync summary (openrouter.finish_batch_summary()) and is stored. A video
   whose row failed, was rejected, or whose batch failed or expired is
   summarized synchronously right there (summarize_with_fallback()), so
   nothing is left waiting for a batch that will never answer.
2. Submit: every video collected in the last BATCH_WINDOW_DAYS with a
   transcript, no summary and no earlier batch job goes into one new batch.
   A transcript too long for a single pass is summarized synchronously
   instead -- its map-reduce chunks would each need a round trip.

A video is submitted at most once (store.batch_jobs keeps finished jobs), so
one whose summary keeps failing costs one batch request plus one sync
attempt, not one per hour; repair.py is the tool for those.

Exit 10 when a summary was written (collect.sh then re-exports), else 0 --
also when LLM_BATCH_MODEL is unset, under --dry-run, and when another run
holds data/batch.lock.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

import openrouter  # noqa: E402
import video_chapters  # noqa: E402
import store  # noqa: E402

EXIT_CONTENT_CHANGED = 10
BATCH_API = "https://openrouter.ai/api/v1/batches"
BATCH_WINDOW_DAYS = 7
# Requests per submitted batch; the rest waits for the next run.
MAX_BATCH_REQUESTS = 500
# A batch still unfinished after this long is given up on and its videos are
# summarized synchronously. Some providers report no expires_at at all.
STALE_AFTER = timedelta(hours=48)
TERMINAL = {"completed", "failed", "expired", "cancelled"}


class BatchAPIError(RuntimeError):
    pass


# ── HTTP ─────────────────────────────────────────────────────────────────────

def _headers() -> dict:
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise BatchAPIError("OPENROUTER_API_KEY is not set")
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _http(method: str, url: str, **kw) -> requests.Response:
    """The one network call, so tests can replace it."""
    return requests.request(method, url, headers=_headers(), timeout=120, **kw)


def submit_batch(model: str, requests_: list[dict]) -> dict:
    """POST one batch; returns the batch object (status "validating")."""
    # "requests" must be the last key of the body, or the API answers 400.
    body = {"endpoint": "/v1/chat/completions", "model": model,
            "completion_window": "24h", "requests": requests_}
    r = _http("POST", BATCH_API, data=json.dumps(body, ensure_ascii=False))
    if r.status_code != 202:
        raise BatchAPIError(f"submit answered {r.status_code}: {r.text[:300]}")
    return r.json()


def get_batch(batch_id: str) -> dict | None:
    """The batch object, or None when it cannot be read right now."""
    r = _http("GET", f"{BATCH_API}/{batch_id}")
    if r.status_code == 200:
        return r.json()
    if r.status_code in (404, 410):
        # Deleted or past retention: there is nothing left to wait for.
        return {"id": batch_id, "status": "failed", "error": {"message": f"HTTP {r.status_code}"}}
    print(f"  [warn] batch {batch_id}: GET answered {r.status_code}, retrying next run",
          file=sys.stderr)
    return None


def get_results(batch_id: str) -> list[dict] | None:
    """Every result row of a terminal batch, or None when not readable yet."""
    rows, cursor = [], None
    while True:
        params = {"limit": 1000}
        if cursor:
            params["cursor"] = cursor
        r = _http("GET", f"{BATCH_API}/{batch_id}/results", params=params)
        if r.status_code in (409, 429, 503):
            return None
        if r.status_code in (404, 410):
            return []
        if r.status_code != 200:
            raise BatchAPIError(f"results answered {r.status_code}: {r.text[:300]}")
        page = r.json()
        rows.extend(page.get("data") or [])
        cursor = page.get("next_cursor")
        if not page.get("has_more") or not cursor:
            return rows


# ── Results ──────────────────────────────────────────────────────────────────

def _row_completion(row: dict) -> tuple[str | None, str | None]:
    """(content, finish_reason) of one result row; raises ValueError on a failed row."""
    resp = row.get("response")
    if row.get("error") or not resp or resp.get("status_code") != 200:
        err = row.get("error") or {}
        raise ValueError(f"batch row failed: {err.get('message') or resp}")
    choices = (resp.get("body") or {}).get("choices") or []
    if not choices:
        raise ValueError("batch row has no choices")
    choice = choices[0]
    return (choice.get("message") or {}).get("content"), choice.get("finish_reason")


def _sync_model() -> str:
    return os.environ.get("LLM_MODEL") or os.environ.get("OPENROUTER_MODEL", "gpt-oss-20b")


def _store_summary(video: dict, html: str, tags: list[str], model: str) -> None:
    store.update_video_with_summary(
        video["video_id"], None, html, video.get("transcript_error"), model, tags=tags,
    )


def summarize_sync(video: dict, transcript: str) -> bool:
    """The sync path with its fallback model; True when a summary was stored."""
    try:
        html, tags, used = openrouter.summarize_with_fallback(
            video["video_id"], video["title"], transcript, _sync_model(),
            channel=video.get("channel_title"), published_at=video.get("published_at"),
            chapters=video_chapters.for_video(video["video_id"]))
    except Exception as exc:  # noqa: BLE001 -- one video must not stop the run
        print(f"  [warn] {video['video_id']}: sync summary failed too ({exc})", file=sys.stderr)
        return False
    _store_summary(video, html, tags, used)
    print(f"  {video['video_id']}: summarized synchronously via {used}")
    return True


def _transcript(video_id: str) -> str | None:
    path = store.get_llm_transcript_path(video_id)
    return path.read_text(encoding="utf-8") if path else None


def collect_finished(now: datetime, dry_run: bool = False) -> int:
    """Store the answers of every finished batch; returns summaries written."""
    jobs_by_batch: dict[str, list[dict]] = {}
    for job in store.pending_batch_jobs():
        jobs_by_batch.setdefault(job["batch_id"], []).append(job)
    written = 0
    for batch_id, jobs in jobs_by_batch.items():
        batch = get_batch(batch_id)
        if batch is None:
            continue
        status = batch.get("status")
        submitted = datetime.fromisoformat(jobs[0]["submitted_at"])
        stale = now - submitted > STALE_AFTER
        if status not in TERMINAL and not stale:
            counts = batch.get("request_counts") or {}
            print(f"Batch {batch_id}: {status} ({counts.get('completed', 0)}/"
                  f"{counts.get('total', len(jobs))} done)")
            continue
        rows: list[dict] = []
        if status in TERMINAL:
            got = get_results(batch_id)
            if got is None:
                print(f"Batch {batch_id}: {status}, results not readable yet")
                continue
            rows = got
        by_cid = {r.get("custom_id"): r for r in rows}
        err = (batch.get("error") or {}).get("message")
        label = status if status in TERMINAL else f"{status}, given up after {STALE_AFTER}"
        print(f"Batch {batch_id}: {label}"
              f"{f' ({err})' if err else ''}, {len(rows)} result(s) for {len(jobs)} video(s)")
        for job in jobs:
            vid = job["video_id"]
            video = store.get_video(vid)
            if video is None or video["has_summary"]:
                # Deleted meanwhile, or summarized another way (Ingest button).
                if not dry_run:
                    store.finish_batch_job(vid, batch_id, "done")
                continue
            transcript = _transcript(vid)
            if transcript is None:
                if not dry_run:
                    store.finish_batch_job(vid, batch_id, "failed")
                continue
            if dry_run:
                print(f"  {vid}: would store {'result' if job['custom_id'] in by_cid else 'sync summary'}")
                continue
            row = by_cid.get(job["custom_id"])
            try:
                if row is None:
                    raise ValueError("no result for this request")
                content, finish = _row_completion(row)
                html, tags = openrouter.finish_batch_summary(vid, transcript, content, finish,
                                                             title=video["title"])
            except (openrouter.SummaryRejected, ValueError) as exc:
                print(f"  [warn] {vid}: batch answer unusable ({exc}), summarizing synchronously",
                      file=sys.stderr)
                ok = summarize_sync(video, transcript)
                store.finish_batch_job(vid, batch_id, "done" if ok else "failed")
                written += ok
                continue
            _store_summary(video, html, tags, job["model"])
            store.finish_batch_job(vid, batch_id, "done")
            written += 1
            print(f"  {vid}: summary stored ({job['model']}, batch)")
    return written


# ── Submit ───────────────────────────────────────────────────────────────────

def submit_new(model: str, now: datetime, dry_run: bool = False) -> int:
    """Submit every video still waiting; returns summaries written synchronously."""
    since = (now - timedelta(days=BATCH_WINDOW_DAYS)).isoformat()
    seen = store.batch_video_ids()
    waiting = [v for v in store.videos_awaiting_summary(since) if v["video_id"] not in seen]
    if not waiting:
        print("No video waiting for a summary.")
        return 0
    effort = openrouter.reasoning_effort()
    requests_, jobs, written = [], [], 0
    for video in waiting:
        if len(requests_) >= MAX_BATCH_REQUESTS:
            break
        vid = video["video_id"]
        transcript = _transcript(vid)
        if transcript is None:
            continue
        body = openrouter.batch_request_body(
            vid, video["title"], transcript, channel=video.get("channel_title"),
            published_at=video.get("published_at"), reasoning_effort=effort,
            chapters=video_chapters.for_video(vid))
        if body is None:
            print(f"  {vid}: transcript too long for one pass, summarizing synchronously")
            if not dry_run:
                written += summarize_sync(video, transcript)
            continue
        # Some providers accept only [a-z0-9_-] here; video IDs carry capitals.
        cid = f"v{len(requests_)}"
        requests_.append({"custom_id": cid, "body": body})
        jobs.append((cid, vid))
    if not requests_:
        return written
    if dry_run:
        print(f"Would submit {len(requests_)} video(s) to {model}: "
              + ", ".join(v for _, v in jobs))
        return written
    try:
        batch = submit_batch(model, requests_)
    except (BatchAPIError, requests.RequestException) as exc:
        # A batch that cannot even be submitted must not strand the videos.
        print(f"[warn] batch submit failed ({exc}), summarizing synchronously", file=sys.stderr)
        by_id = {v["video_id"]: v for v in waiting}
        for _, vid in jobs:
            written += summarize_sync(by_id[vid], _transcript(vid))
        return written
    store.add_batch_jobs(batch["id"], model, jobs, now.isoformat())
    print(f"Submitted batch {batch['id']}: {len(jobs)} video(s) to {model} "
          f"via {batch.get('provider')}")
    return written


# ── CLI ──────────────────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="report, submit and store nothing")
    args = ap.parse_args(argv)

    model = openrouter.batch_model()
    if not model:
        print("LLM_BATCH_MODEL is not set -- batch mode is off.")
        return 0

    store.DATA_DIR.mkdir(exist_ok=True)
    lock = open(store.DATA_DIR / "batch.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("Another batch run holds data/batch.lock -- skipping.")
        return 0

    now = datetime.now(timezone.utc)
    written = collect_finished(now, dry_run=args.dry_run)
    written += submit_new(model, now, dry_run=args.dry_run)
    if args.dry_run:
        return 0
    print(f"Done. {written} summary(s) written.")
    return EXIT_CONTENT_CHANGED if written else 0


if __name__ == "__main__":
    sys.exit(main())
