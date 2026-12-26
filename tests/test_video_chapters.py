"""Chapter marks: parsed from yt-dlp, cached per video, handed to the prompt."""
import video_chapters as vc
import openrouter


INFO = {"chapters": [
    {"start_time": 145.0, "title": "Second  part", "end_time": 600},
    {"start_time": 0, "title": "Intro", "end_time": 145},
    {"start_time": 600, "title": "", "end_time": 700},
    {"start_time": None, "title": "broken"},
]}


def test_parse_sorts_cleans_and_drops_unusable_entries():
    assert vc.parse(INFO) == [(0, "Intro"), (145, "Second part")]


def test_a_single_chapter_is_no_outline():
    assert vc.parse({"chapters": [{"start_time": 0, "title": "Video"}]}) == []
    assert vc.parse({}) == [] and vc.parse(None) == []


def test_parse_caps_the_number_of_chapters():
    info = {"chapters": [{"start_time": i, "title": "c%d" % i} for i in range(100)]}
    assert len(vc.parse(info)) == vc.MAX_CHAPTERS


def test_save_and_load_round_trip_including_none():
    vc.save("a", [(0, "Intro"), (60, "Mehr")])
    vc.save("b", [])
    assert vc.load_cached("a") == [(0, "Intro"), (60, "Mehr")]
    assert vc.load_cached("b") == []
    assert vc.load_cached("c") is None


def test_for_video_fetches_once_and_caches(monkeypatch):
    calls = []
    monkeypatch.setattr(vc, "_fetch_info", lambda vid, no_proxy: calls.append(vid) or INFO)
    assert vc.for_video("x") == [(0, "Intro"), (145, "Second part")]
    assert vc.for_video("x") == [(0, "Intro"), (145, "Second part")]
    assert calls == ["x"]


def test_a_video_without_chapters_is_cached_as_empty(monkeypatch):
    calls = []
    monkeypatch.setattr(vc, "_fetch_info", lambda vid, no_proxy: calls.append(vid) or {})
    assert vc.for_video("y") == [] and vc.for_video("y") == []
    assert calls == ["y"]


def test_a_failed_fetch_is_not_cached(monkeypatch):
    monkeypatch.setattr(vc, "_fetch_info", lambda vid, no_proxy: None)
    assert vc.for_video("z") == []
    assert vc.load_cached("z") is None


def test_metadata_run_fills_the_cache(monkeypatch):
    import ytdlp_meta
    info = dict(INFO, channel_id="UC1", title="T", timestamp=1766000000, duration=700)
    monkeypatch.setattr(ytdlp_meta, "_run", lambda url, proxy: info)
    assert ytdlp_meta.get_video_metadata("m1") is not None
    assert vc.load_cached("m1") == [(0, "Intro"), (145, "Second part")]


def test_the_user_message_carries_the_chapters():
    msg = openrouter._build_user_message(
        "v", "T", "[0:00] a\n[1:05:00] b", chapters=[(0, "Intro"), (3725, "Fazit <b>")])
    assert "<chapters>\n[0:00] Intro\n[1:02:05] Fazit b\n</chapters>" in msg
    assert msg.index("<chapters>") < msg.index("<transcript>")


def test_no_chapters_no_block():
    assert "<chapters>" not in openrouter._build_user_message("v", "T", "[0:00] a")
    assert "<chapters>" not in openrouter._build_user_message(
        "v", "T", "[0:00] a", chapters=[(0, "Only one")])


def test_the_synthesis_message_carries_them_too():
    msg = openrouter._build_synthesis_message("v", "T", "[0:00] a", ["x"],
                                              chapters=[(0, "A"), (60, "B")])
    assert "[1:00] B" in msg


def test_the_prompt_explains_chapters():
    p = openrouter.SYSTEM_PROMPT
    assert "<chapters>" in p and "use them as the outline" in p
