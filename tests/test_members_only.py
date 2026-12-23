"""Members-only videos: recognised, never fetched again, shown nowhere."""
from unittest.mock import MagicMock

import pytest
from youtube_transcript_api import VideoUnplayable

import store
import transcripts as tr

REASON = ("Join this channel to get access to members-only content like this "
          "video, and other exclusive perks.")


def test_marker_is_the_same_string_in_both_modules():
    assert tr.MEMBERS_ONLY == store.MEMBERS_ONLY == "members_only"


@pytest.mark.parametrize("reason", [
    REASON,
    "This video is available to this channel's members on level: Members only",
    "Join this channel to get access",
])
def test_members_only_reasons_are_recognised(reason):
    assert tr.is_members_only_reason(reason)


@pytest.mark.parametrize("reason", [None, "", "Video unavailable", "This video is private"])
def test_other_reasons_are_not(reason):
    assert not tr.is_members_only_reason(reason)


def _raising(monkeypatch, reason):
    def boom(api, video_id):
        raise VideoUnplayable(video_id, reason=reason, sub_reasons=[])
    monkeypatch.setattr(tr, "_list_transcripts", boom)


def test_fetch_classifies_a_members_only_video(monkeypatch):
    _raising(monkeypatch, REASON)
    assert tr._fetch_original(MagicMock(), "vid") == (None, None, "members_only")


def test_country_block_still_wins_its_own_classification(monkeypatch):
    _raising(monkeypatch, "Video not available in your country")
    assert tr._fetch_original(MagicMock(), "vid")[2] == "country_blocked"


def test_without_members_only_drops_only_those():
    entries = [{"video_id": "a", "transcript_error": "members_only"},
               {"video_id": "b", "transcript_error": "unavailable"},
               {"video_id": "c", "transcript_error": None},
               {"video_id": "d"}]
    assert [e["video_id"] for e in store.without_members_only(entries)] == ["b", "c", "d"]


def test_repair_never_refetches_a_members_only_video():
    src = open("repair.py", encoding="utf-8").read()
    assert 't_error not in ("country_blocked", "members_only")' in src


def test_whisper_skips_members_only(monkeypatch):
    import whisper_collect
    entries = [{"video_id": "a", "channel_id": "C", "transcript_error": "members_only",
                "transcript": None, "duration": "PT10M"}]
    assert whisper_collect.select_videos(entries, channels=None,
                                         has_transcript=lambda vid: False) == []
