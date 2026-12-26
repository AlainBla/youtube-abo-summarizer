"""batch_summarize.py: submit once, store batch answers, fall back to sync.

The Batch API is replaced by a fake _http(); nothing touches the network.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import batch_summarize as bs
import openrouter
import store as store_module

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
TRANSCRIPT = "[0:00] Hallo und willkommen. [1:00] Thema eins. [2:00] Thema zwei. [3:00] Ende."
GOOD_HTML = ('<p>SpeckObst erklärt etwas. <a href="https://www.youtube.com/watch?v=ID&t=60" '
             'class="ts-link">1:00</a></p>\n<!-- tags: Künstliche Intelligenz -->')


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "DATA_DIR", tmp_path)
    monkeypatch.setattr(store_module, "DB_PATH", tmp_path / "videos.db")
    monkeypatch.setattr(store_module, "TRANSCRIPTS_DIR", tmp_path / "transcripts")
    monkeypatch.setattr(store_module, "SUMMARIES_DIR", tmp_path / "summaries")
    monkeypatch.setattr(openrouter.tag_vocab, "record_candidates", lambda r: None)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setenv("OPENROUTER_MODEL", "sync/model")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_REASONING_EFFORT", raising=False)
    return store_module


def _add(vid, collected=NOW - timedelta(hours=1), transcript=TRANSCRIPT, summary=None):
    store_module.add_video({
        "video_id": vid, "channel_id": "c", "channel_title": "SpeckObst", "title": f"Titel {vid}",
        "published_at": "2026-12-19T10:00:00Z", "thumbnail_url": "https://example.com/t.jpg",
        "duration": "PT4M", "transcript": transcript, "summary": summary,
        "collected_at": collected.isoformat(),
    })


class FakeAPI:
    """Records submits; answers GETs from self.batches / self.results."""

    def __init__(self):
        self.submitted = []
        self.batches = {}
        self.results = {}
        self.submit_status = 202

    def __call__(self, method, url, **kw):
        if method == "POST":
            body = json.loads(kw["data"])
            self.submitted.append(body)
            bid = f"batch-{len(self.submitted)}"
            self.batches[bid] = {"id": bid, "status": "validating", "provider": "P"}
            return Resp(self.submit_status, {"id": bid, "status": "validating", "provider": "P"})
        bid = url.split("/batches/")[1].split("/")[0]
        if url.endswith("/results"):
            return Resp(200, {"data": self.results.get(bid, []), "has_more": False,
                              "next_cursor": None})
        return Resp(200, self.batches[bid])


class Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


def _row(cid, content, finish="stop"):
    return {"custom_id": cid, "response": {"status_code": 200, "body": {
        "choices": [{"message": {"content": content}, "finish_reason": finish}]}}, "error": None}


@pytest.fixture
def api(monkeypatch):
    fake = FakeAPI()
    monkeypatch.setattr(bs, "_http", fake)
    return fake


def test_batch_model_drops_the_batch_suffix(monkeypatch):
    monkeypatch.setenv("LLM_BATCH_MODEL", "deepseek/deepseek-v4.1-flash-1214:batch")
    assert openrouter.batch_model() == "deepseek/deepseek-v4.1-flash-1214"
    monkeypatch.setenv("LLM_BATCH_MODEL", "")
    assert openrouter.batch_model() is None


def test_requests_is_the_last_key_and_custom_ids_are_lowercase(store, api):
    _add("AbC-dEf_123")
    bs.submit_new("m/x", NOW)
    body = api.submitted[0]
    assert list(body)[-1] == "requests"
    assert body["endpoint"] == "/v1/chat/completions" and body["model"] == "m/x"
    cid = body["requests"][0]["custom_id"]
    assert cid == cid.lower()
    assert store.pending_batch_jobs()[0]["video_id"] == "AbC-dEf_123"


def test_the_request_carries_the_same_prompt_as_the_sync_path(store, api, monkeypatch):
    monkeypatch.setenv("LLM_REASONING_EFFORT", "low")
    _add("vid1")
    bs.submit_new("m/x", NOW)
    req = api.submitted[0]["requests"][0]["body"]
    assert req["messages"][0]["content"] == openrouter.SYSTEM_PROMPT
    assert "Video ID: vid1" in req["messages"][1]["content"]
    assert req["reasoning"] == {"effort": "low"}
    assert req["max_tokens"] == openrouter._MAX_OUTPUT


def test_a_video_is_submitted_only_once(store, api):
    _add("vid1")
    bs.submit_new("m/x", NOW)
    bs.submit_new("m/x", NOW)
    assert len(api.submitted) == 1


def test_old_and_summarized_videos_are_not_submitted(store, api):
    _add("old", collected=NOW - timedelta(days=bs.BATCH_WINDOW_DAYS + 1))
    _add("done", summary="<p>da</p>")
    _add("notranscript", transcript=None)
    assert bs.submit_new("m/x", NOW) == 0
    assert api.submitted == []


def test_a_finished_batch_is_stored_through_the_repair_passes(store, api):
    _add("vid1")
    bs.submit_new("m/x", NOW)
    api.batches["batch-1"]["status"] = "completed"
    api.results["batch-1"] = [_row("v0", GOOD_HTML)]
    assert bs.collect_finished(NOW) == 1
    v = store.get_video("vid1")
    assert v["has_summary"] and v["summary_model"] == "m/x"
    assert v["tags"] == ["Künstliche Intelligenz"]
    html = (store.SUMMARIES_DIR / "vid1.html").read_text()
    assert "watch?v=vid1&t=60" in html          # _fix_video_ids() ran
    assert store.pending_batch_jobs() == []


def test_a_running_batch_is_left_alone(store, api):
    _add("vid1")
    bs.submit_new("m/x", NOW)
    api.batches["batch-1"]["status"] = "in_progress"
    assert bs.collect_finished(NOW) == 0
    assert len(store.pending_batch_jobs()) == 1


def _sync_ok(monkeypatch, calls):
    def fake(vid, title, transcript, model, channel=None, published_at=None, chapters=None):
        calls.append((vid, model))
        return "<p>sync</p>", ["Politik"], "fallback/model"
    monkeypatch.setattr(openrouter, "summarize_with_fallback", fake)


def test_a_rejected_answer_falls_back_to_sync(store, api, monkeypatch):
    calls = []
    _sync_ok(monkeypatch, calls)
    _add("vid1")
    bs.submit_new("m/x", NOW)
    api.batches["batch-1"]["status"] = "completed"
    api.results["batch-1"] = [_row("v0", "<p>abgeschnitten mitten im", finish="length")]
    assert bs.collect_finished(NOW) == 1
    assert calls == [("vid1", "sync/model")]
    assert store.get_video("vid1")["summary_model"] == "fallback/model"


def test_a_failed_batch_falls_back_to_sync(store, api, monkeypatch):
    calls = []
    _sync_ok(monkeypatch, calls)
    _add("vid1")
    _add("vid2")
    bs.submit_new("m/x", NOW)
    api.batches["batch-1"].update(status="failed", error={"message": "Failed to submit batch to provider."})
    assert bs.collect_finished(NOW) == 2
    assert sorted(c[0] for c in calls) == ["vid1", "vid2"]


def test_a_stale_batch_is_given_up(store, api, monkeypatch):
    calls = []
    _sync_ok(monkeypatch, calls)
    _add("vid1")
    bs.submit_new("m/x", NOW - bs.STALE_AFTER - timedelta(minutes=1))
    api.batches["batch-1"]["status"] = "in_progress"
    assert bs.collect_finished(NOW) == 1
    assert calls and store.pending_batch_jobs() == []


def test_a_video_summarized_meanwhile_is_not_overwritten(store, api):
    _add("vid1")
    bs.submit_new("m/x", NOW)
    (store.SUMMARIES_DIR / "vid1.html").write_text("<p>per Ingest</p>")
    api.batches["batch-1"]["status"] = "completed"
    api.results["batch-1"] = [_row("v0", GOOD_HTML)]
    assert bs.collect_finished(NOW) == 0
    assert (store.SUMMARIES_DIR / "vid1.html").read_text() == "<p>per Ingest</p>"


def test_a_refused_submit_summarizes_synchronously(store, api, monkeypatch):
    calls = []
    _sync_ok(monkeypatch, calls)
    api.submit_status = 422
    _add("vid1")
    assert bs.submit_new("m/x", NOW) == 1
    assert calls == [("vid1", "sync/model")]
    assert store.pending_batch_jobs() == []


def test_a_too_long_transcript_goes_sync(store, api, monkeypatch):
    calls = []
    _sync_ok(monkeypatch, calls)
    monkeypatch.setattr(openrouter, "_CHUNK_MAX_CHARS", 40)
    _add("vid1", transcript=TRANSCRIPT.replace(" [", "\n["))
    assert bs.submit_new("m/x", NOW) == 1
    assert api.submitted == [] and calls == [("vid1", "sync/model")]


def test_dry_run_writes_and_submits_nothing(store, api):
    _add("vid1")
    bs.submit_new("m/x", NOW, dry_run=True)
    assert api.submitted == [] and store.pending_batch_jobs() == []


def test_main_is_off_without_a_batch_model(store, monkeypatch):
    monkeypatch.delenv("LLM_BATCH_MODEL", raising=False)
    assert bs.main([]) == 0


def test_main_exits_10_when_it_wrote(store, api, monkeypatch):
    monkeypatch.setenv("LLM_BATCH_MODEL", "m/x:batch")
    _add("vid1")
    assert bs.main([]) == 0                       # submitted only
    api.batches["batch-1"]["status"] = "completed"
    api.results["batch-1"] = [_row("v0", GOOD_HTML)]
    assert bs.main([]) == bs.EXIT_CONTENT_CHANGED


def test_exit_code_matches_collect():
    src = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "collect.py")).read()
    assert f"EXIT_NEW_VIDEOS = {bs.EXIT_CONTENT_CHANGED}" in src


def test_collect_sh_runs_the_batch_step():
    src = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "collect.sh")).read()
    assert "python3 batch_summarize.py" in src
