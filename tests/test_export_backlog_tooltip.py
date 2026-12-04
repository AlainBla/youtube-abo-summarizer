"""The personal archive offers its history as a tooltip on the video count.

Three halves have to agree: export.py writes the record and reads the series
back, renderer.py embeds the result as `const BACKLOG`, and the page turns it
into the title attribute. The wording itself comes out of a pure function, so
every branch is pinned in Node without a DOM.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import renderer
from export_harness import extract_script, node_available, render_export, run_node, video

BACKLOG = {"now": 389, "d7": 412, "d30": 350, "d90": None}


def _script(backlog=BACKLOG):
    return extract_script(render_export([video("v1", "2026-01-01T00:00:00Z")],
                                        backlog=backlog))


def _tooltip(lang, backlog=BACKLOG):
    snippet = "console.log(JSON.stringify(backlogTooltipText(%s, I18N['%s'])));" % (
        json.dumps(backlog), lang)
    return json.loads(run_node(_script(backlog), snippet).strip().splitlines()[-1])


# ── what the renderer embeds ─────────────────────────────────────────────────

def test_a_personal_export_embeds_its_history(tmp_path):
    out = str(tmp_path / "yt.html")
    renderer.render_export_html([video("v1", "2026-01-01T00:00:00Z")], out, backlog=BACKLOG)
    with open(out, encoding="utf-8") as f:
        html = f.read()
    assert "const BACKLOG = " in html
    assert json.dumps(BACKLOG) in html
    # The dotted underline is the only hint that there is anything to hover.
    assert '<span id="video-count" class="has-backlog">' in html


def test_a_plain_export_embeds_none_and_marks_nothing(tmp_path):
    out = str(tmp_path / "export.html")
    renderer.render_export_html([video("v1", "2026-01-01T00:00:00Z")], out)
    with open(out, encoding="utf-8") as f:
        html = f.read()
    assert "const BACKLOG = null;" in html
    # The class is what marks the count as hoverable; the CSS rule for it is
    # in every export, the class on the element is not.
    assert '<span id="video-count">' in html


# ── the wording ──────────────────────────────────────────────────────────────

@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_the_german_tooltip_names_every_window_and_its_delta():
    assert _tooltip("de") == (
        "Bestand heute: 389\n"
        "vor 7 Tagen: 412 (−23)\n"
        "vor 30 Tagen: 350 (+39)\n"
        "vor 3 Monaten: —"
    )


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_the_english_tooltip_reads_the_same_way():
    assert _tooltip("en") == (
        "Backlog today: 389\n"
        "7 days ago: 412 (−23)\n"
        "30 days ago: 350 (+39)\n"
        "3 months ago: —"
    )


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_an_unchanged_count_is_neither_a_gain_nor_a_loss():
    flat = {"now": 389, "d7": 389, "d30": None, "d90": None}
    assert _tooltip("de", flat).splitlines()[1] == "vor 7 Tagen: 389 (±0)"


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_no_history_yields_no_text_at_all():
    assert _tooltip("de", None) == ""


# ── what lands on the element ────────────────────────────────────────────────

@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_the_title_is_set_before_the_data_blob_is_decoded():
    # The count is pre-rendered; a tooltip that waits for bootstrap() would be
    # dead for the seconds a large archive spends decoding.
    snippet = """
    console.log(JSON.stringify(document.getElementById('video-count').getAttribute('title')));
    process.exit(0);
    """
    out = json.loads(run_node(_script(), snippet).strip().splitlines()[-1])
    assert out.startswith("Bestand heute: 389")


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_a_language_switch_rewrites_the_tooltip_and_keeps_the_count():
    snippet = """
    setTimeout(function () {
      applyLang('en');
      console.log(JSON.stringify({
        title: document.getElementById('video-count').getAttribute('title'),
        count: document.getElementById('video-count').textContent
      }));
      process.exit(0);
    }, 300);
    """
    out = json.loads(run_node(_script(), snippet))
    assert out["title"].startswith("Backlog today: 389")
    assert out["count"] == "1 video"


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_an_export_without_history_sets_no_title():
    snippet = """
    setTimeout(function () {
      applyLang('en');
      console.log(JSON.stringify(
        document.getElementById('video-count').getAttribute('title')));
      process.exit(0);
    }, 300);
    """
    out = json.loads(run_node(_script(None), snippet))
    assert out is None


# ── the panel: what a phone gets instead of a hover ──────────────────────────

@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_tapping_the_count_opens_a_panel_with_the_same_text():
    # A phone has no hover, so the title attribute alone would hide the whole
    # feature from every touch device.
    snippet = """
    var panel = document.getElementById('backlog-panel');
    var out = {before: panel.hidden};
    toggleBacklogPanel();
    out.open = panel.hidden;
    out.text = document.getElementById('backlog-text').textContent;
    out.expanded = document.getElementById('video-count').getAttribute('aria-expanded');
    toggleBacklogPanel();
    out.closedAgain = panel.hidden;
    console.log(JSON.stringify(out));
    process.exit(0);
    """
    out = json.loads(run_node(_script(), snippet).strip().splitlines()[-1])
    assert out["before"] is True
    assert out["open"] is False
    assert out["closedAgain"] is True
    assert out["expanded"] == "true"
    assert out["text"] == (
        "Bestand heute: 389\n"
        "vor 7 Tagen: 412 (\u221223)\n"
        "vor 30 Tagen: 350 (+39)\n"
        "vor 3 Monaten: \u2014"
    )


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_the_count_announces_itself_as_a_button_for_assistive_tech():
    snippet = """
    var el = document.getElementById('video-count');
    console.log(JSON.stringify({
      role: el.getAttribute('role'),
      tabindex: el.getAttribute('tabindex'),
      controls: el.getAttribute('aria-controls'),
      expanded: el.getAttribute('aria-expanded')
    }));
    process.exit(0);
    """
    out = json.loads(run_node(_script(), snippet).strip().splitlines()[-1])
    assert out == {"role": "button", "tabindex": "0",
                   "controls": "backlog-panel", "expanded": "false"}


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_an_open_panel_follows_a_language_switch():
    snippet = """
    setTimeout(function () {
      toggleBacklogPanel();
      applyLang('en');
      console.log(JSON.stringify(document.getElementById('backlog-text').textContent));
      process.exit(0);
    }, 300);
    """
    out = json.loads(run_node(_script(), snippet))
    assert out.startswith("Backlog today: 389")


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_an_export_without_history_has_no_panel_to_open():
    snippet = """
    toggleBacklogPanel();
    console.log(JSON.stringify(document.getElementById('backlog-panel').hidden));
    process.exit(0);
    """
    out = json.loads(run_node(_script(None), snippet).strip().splitlines()[-1])
    assert out is True


# ── the chart: one point per day ─────────────────────────────────────────────

DAILY = [["2026-09-01", 400], ["2026-09-02", 410], ["2026-09-05", 380]]


def _chart(expr, backlog=None):
    b = dict(BACKLOG, daily=DAILY) if backlog is None else backlog
    snippet = "console.log(JSON.stringify(%s));" % expr
    return json.loads(run_node(_script(b), snippet).strip().splitlines()[-1])


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_points_are_spaced_by_date_so_a_missing_day_stays_a_gap():
    g = _chart("backlogChartPoints(%s)" % json.dumps(DAILY))
    xs = [p["x"] for p in g["points"]]
    # 1 day, then 3 days: the second step is three times the first.
    assert abs((xs[2] - xs[1]) - 3 * (xs[1] - xs[0])) < 1e-6
    ys = {p["count"]: p["y"] for p in g["points"]}
    # Higher backlog is higher on screen, i.e. a smaller y.
    assert ys[410] < ys[400] < ys[380]
    # The axis starts at zero.
    assert (g["lo"], g["hi"]) == (0, 410)


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_one_day_is_not_a_trend_and_draws_no_chart():
    assert _chart("backlogChartPoints([['2026-09-01', 400]])") is None
    assert _chart("backlogChartSvg([['2026-09-01', 400]], I18N.de)") == ""
    assert _chart("backlogChartSvg(undefined, I18N.de)") == ""


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_a_flat_history_still_draws_a_line():
    g = _chart("backlogChartPoints([['2026-09-01', 400], ['2026-09-02', 400]])")
    assert g["points"][0]["y"] == g["points"][1]["y"]


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_the_svg_marks_every_day_and_labels_both_ends():
    svg = _chart("backlogChartSvg(%s, I18N.de)" % json.dumps(DAILY))
    # One dot per day, plus the (hidden) hover highlight.
    assert svg.count("<circle") == len(DAILY) + 1
    assert "01.09." in svg and "05.09." in svg
    assert 'aria-label="Bestand pro Tag, 3 Tage"' in svg
    en = _chart("backlogChartSvg(%s, I18N.en)" % json.dumps(DAILY))
    assert "Sep 1" in en and "Sep 5" in en


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_opening_the_panel_draws_the_chart():
    snippet = """
    toggleBacklogPanel();
    console.log(JSON.stringify(document.getElementById('backlog-chart').innerHTML));
    process.exit(0);
    """
    out = json.loads(run_node(_script(dict(BACKLOG, daily=DAILY)), snippet)
                     .strip().splitlines()[-1])
    assert out.count("<circle") == len(DAILY) + 1


DAILY_UNREAD = [["2026-09-01", 400, None, 900], ["2026-09-02", 410, 300, 910],
                ["2026-09-05", 380, 250, 950]]


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_all_lines_share_one_scale_and_start_where_their_data_does():
    g = _chart("backlogChartPoints(%s)" % json.dumps(DAILY_UNREAD))
    assert (g["lo"], g["hi"]) == (0, 950)
    assert g["present"] == {"unread": True, "total": True}
    pts = g["points"]
    assert pts[0]["unread"] is None and pts[0]["uy"] is None
    assert pts[1]["unread"] == 300 and pts[1]["uy"] > pts[1]["y"]
    # The whole archive sits above the personal backlog.
    assert pts[0]["ty"] < pts[0]["y"]


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_the_svg_draws_three_lines_with_a_legend():
    svg = _chart("backlogChartSvg(%s, I18N.de)" % json.dumps(DAILY_UNREAD))
    assert svg.count('class="bl-line-count"') == 1
    assert svg.count('class="bl-line-unread"') == 1
    assert svg.count('class="bl-line-total"') == 1
    # 3 backlog + 2 unread + 3 archive dots, one hidden highlight per line.
    assert svg.count("<circle") == 3 + 2 + 3 + 3
    assert "ungelesen" in svg and "Bestand" in svg and "alle" in svg
    # Every legend entry is a toggle, all on when nothing is hidden.
    assert svg.count('class="bl-legend-item"') == 3
    # Pairs only: one line, no legend.
    plain = _chart("backlogChartSvg(%s, I18N.de)" % json.dumps(DAILY))
    assert "bl-line-unread" not in plain and "bl-legend" not in plain


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_the_readout_names_every_value_the_day_has():
    assert _chart("backlogReadoutText({day: '2026-09-02', count: 410, unread: 300, total: 910}, I18N.de)") \
        == "02.09.: 410 \u00b7 ungelesen 300 \u00b7 alle 910"
    assert _chart("backlogReadoutText({day: '2026-09-02', count: 410, unread: 300, total: 910}, I18N.de, {total: true})") \
        == "02.09.: 410 \u00b7 ungelesen 300"
    assert _chart("backlogReadoutText({day: '2026-09-01', count: 400, unread: null, total: null}, I18N.de)") \
        == "01.09.: 400"


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_a_hidden_line_is_not_drawn_and_leaves_the_scale():
    g = _chart("backlogChartPoints(%s, {total: true})" % json.dumps(DAILY_UNREAD))
    assert (g["lo"], g["hi"]) == (0, 410)
    svg = _chart("backlogChartSvg(%s, I18N.de, {total: true})" % json.dumps(DAILY_UNREAD))
    assert "bl-line-total" not in svg and "bl-hi-total" not in svg
    # Its legend entry stays, struck through, so it can be switched back on.
    assert 'class="bl-legend-item is-off" data-line="total" aria-pressed="false"' in svg


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_the_archive_line_starts_hidden_and_the_legend_toggles_it():
    snippet = """
    toggleBacklogPanel();
    var box = document.getElementById('backlog-chart');
    var before = box.innerHTML.indexOf('bl-line-total') >= 0;
    toggleBacklogLine('total');
    var after = box.innerHTML.indexOf('bl-line-total') >= 0;
    console.log(JSON.stringify([before, after, localStorage.getItem('yt_backlog_hidden')]));
    process.exit(0);
    """
    out = json.loads(run_node(_script(dict(BACKLOG, daily=DAILY_UNREAD)), snippet)
                     .strip().splitlines()[-1])
    assert out[0] is False and out[1] is True
    assert json.loads(out[2]) == {"total": False}


# ── export.py: record first, then read the series back ───────────────────────

export_stats = pytest.importorskip("export_stats")
export = pytest.importorskip("export", reason="export.py runtime deps unavailable")

NOW = datetime(2026, 9, 20, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def stats_file(tmp_path, monkeypatch):
    path = tmp_path / "export_stats.jsonl"
    monkeypatch.setattr(export_stats, "STATS_PATH", path)
    return path


def test_the_first_run_records_itself_and_reports_only_today(stats_file):
    out = export.record_backlog("me@example.com", 30, True, None,
                                personal_count=389, total_count=5000, now=NOW)
    assert out == {"now": 389, "d7": None, "d30": None, "d90": None,
                   "daily": [["2026-09-20", 389, None, 5000]]}
    assert len(export_stats.load(stats_file)) == 1


def test_a_later_run_sees_the_earlier_one(stats_file):
    export.record_backlog("me@example.com", 30, True, None,
                          personal_count=412, total_count=4800, now=NOW - timedelta(days=8))
    out = export.record_backlog("me@example.com", 30, True, None,
                                personal_count=389, total_count=5000, now=NOW)
    assert out["now"] == 389 and out["d7"] == 412
    assert out["daily"] == [["2026-09-12", 412, None, 4800], ["2026-09-20", 389, None, 5000]]


def test_changing_read_days_starts_a_new_series_instead_of_bending_the_old(stats_file):
    export.record_backlog("me@example.com", 30, True, None,
                          personal_count=412, total_count=4800, now=NOW - timedelta(days=8))
    # The same store, a stricter --read-days: a much smaller personal export,
    # which must not read as "the backlog collapsed".
    out = export.record_backlog("me@example.com", 7, True, None,
                                personal_count=120, total_count=5000, now=NOW)
    assert out == {"now": 120, "d7": None, "d30": None, "d90": None,
                   "daily": [["2026-09-20", 120, None, 5000]]}
    # ... and the old series is still there, untouched, for the day the old
    # setting comes back.
    assert len(export_stats.load(stats_file)) == 2


def test_the_record_carries_the_whole_archive_size_too(stats_file):
    export.record_backlog("me@example.com", 30, False, 48,
                          personal_count=12, total_count=5000, now=NOW)
    entry = export_stats.load(stats_file)[0]
    assert entry["total_count"] == 5000
    assert entry["window"] == "hours:48"
    assert entry["personal_count"] == 12


# ── the month chart: stacked bars by publication month ───────────────────────

def _months(expr):
    snippet = "console.log(JSON.stringify(%s));" % expr
    return json.loads(run_node(_script(dict(BACKLOG, daily=DAILY)), snippet)
                      .strip().splitlines()[-1])


MONTH_VIDEOS = [
    {"video_id": "a", "published_at": "2026-11-02T10:00:00Z"},   # unread
    {"video_id": "b", "published_at": "2026-11-20T10:00:00Z"},   # read
    {"video_id": "c", "published_at": "2026-10-05T10:00:00Z"},   # read + bookmarked
    {"video_id": "d", "published_at": "2025-12-01T00:00:00Z"},   # oldest own bar
    {"video_id": "e", "published_at": "2025-11-30T23:59:59Z"},   # older
    {"video_id": "f", "published_at": "2019-03-01T00:00:00Z"},   # older, bookmarked
]


def _buckets(videos=MONTH_VIDEOS, read=("b", "c"), bookmarked=("c", "f")):
    return _months(
        "backlogMonthBuckets(%s, new Set(%s), new Set(%s), new Date('2026-11-13T12:00:00Z'))"
        % (json.dumps(videos), json.dumps(list(read)), json.dumps(list(bookmarked))))


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_twelve_months_get_a_bar_each_and_older_ones_share_one():
    bars = _buckets()
    assert [b["key"] for b in bars] == ["older"] + [
        "2025-12", "2026-01", "2026-02", "2026-03", "2026-04", "2026-05",
        "2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]
    by = {b["key"]: b for b in bars}
    assert by["older"] == {"key": "older", "unread": 1, "read": 0, "bookmarked": 1}
    assert by["2025-12"] == {"key": "2025-12", "unread": 1, "read": 0, "bookmarked": 0}
    # A bookmark wins over read, so the segments add up to the video count.
    assert by["2026-10"] == {"key": "2026-10", "unread": 0, "read": 0, "bookmarked": 1}
    assert by["2026-11"] == {"key": "2026-11", "unread": 1, "read": 1, "bookmarked": 0}
    assert sum(b["unread"] + b["read"] + b["bookmarked"] for b in bars) == len(MONTH_VIDEOS)


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_no_older_bar_when_nothing_is_older():
    bars = _buckets(videos=MONTH_VIDEOS[:3])
    assert len(bars) == 12
    assert bars[0]["key"] == "2025-12"


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_the_month_readout_names_all_three_kinds():
    bar = {"key": "2026-10", "unread": 3, "read": 5, "bookmarked": 1}
    assert _months("backlogMonthReadout(%s, I18N.de)" % json.dumps(bar)) == \
        "Okt 2026: 9 (3 ungelesen, 5 gelesen, 1 gemerkt)"
    older = {"key": "older", "unread": 1, "read": 0, "bookmarked": 0}
    assert _months("backlogMonthReadout(%s, I18N.en)" % json.dumps(older)) == \
        "Older than 12 months: 1 (1 unread, 0 read, 0 bookmarked)"


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_the_month_svg_stacks_one_rect_per_nonempty_segment():
    bars = _buckets()
    svg = _months("backlogMonthsSvg(%s, I18N.de)" % json.dumps(bars))
    assert svg.count('class="bm-bar"') == 13
    # older: unread + bookmarked, 2025-12: unread, 2026-10: bookmarked,
    # 2026-11: unread + read -- plus the highlight and the hit area.
    assert svg.count("<rect") == 6 + 2
    assert "älter" in svg and "Nov" in svg
    assert _months("backlogMonthsSvg([], I18N.de)") == ""


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_opening_the_panel_draws_the_month_chart_once_data_is_ready():
    snippet = """
    VIDEOS = [{video_id: 'x', published_at: new Date().toISOString()}];
    dataReady = true;
    toggleBacklogPanel();
    console.log(JSON.stringify(document.getElementById('backlog-months').innerHTML));
    process.exit(0);
    """
    out = json.loads(run_node(_script(dict(BACKLOG, daily=DAILY)), snippet)
                     .strip().splitlines()[-1])
    assert 'class="bm-bar"' in out


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_the_month_chart_stays_empty_until_the_index_is_decoded():
    snippet = """
    toggleBacklogPanel();
    console.log(JSON.stringify(document.getElementById('backlog-months').innerHTML));
    process.exit(0);
    """
    out = json.loads(run_node(_script(dict(BACKLOG, daily=DAILY)), snippet)
                     .strip().splitlines()[-1])
    assert out == ""


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_toggling_read_redraws_an_open_month_chart():
    snippet = """
    VIDEOS = [{video_id: 'x', published_at: new Date().toISOString()}];
    dataReady = true;
    toggleBacklogPanel();
    var before = document.getElementById('backlog-months').innerHTML;
    window.toggleRead('x');
    var after = document.getElementById('backlog-months').innerHTML;
    var n = function (h) { return h.split('fill="#6b6b6b"').length - 1; };
    console.log(JSON.stringify([n(before), n(after)]));
    process.exit(0);
    """
    out = json.loads(run_node(_script(dict(BACKLOG, daily=DAILY)), snippet)
                     .strip().splitlines()[-1])
    # The grey "read" segment appears only after the toggle; the legend
    # swatch uses a style attribute, so only bar rects carry fill="...".
    assert out == [0, 1]


def test_the_unread_count_is_recorded_and_reaches_the_chart(stats_file):
    export.record_backlog("me@example.com", 30, True, None,
                          personal_count=412, total_count=4800, now=NOW - timedelta(days=8))
    out = export.record_backlog("me@example.com", 30, True, None,
                                personal_count=389, total_count=5000,
                                unread_count=300, now=NOW)
    assert export_stats.load(stats_file)[-1]["unread_count"] == 300
    # The older record predates the field: no unread value for that day.
    assert out["daily"] == [["2026-09-12", 412, None, 4800], ["2026-09-20", 389, 300, 5000]]
