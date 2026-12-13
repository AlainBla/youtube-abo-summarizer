"""The "Zufällig" button and the back-to-top button in the pagination.

The button draws up to PAGE_SIZE unread videos from the current selection and
shows them on one page; the draw survives re-renders until a filter changes or
the reset button is pressed.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from export_harness import extract_script, node_available, render_export, run_node, video

pytestmark = pytest.mark.skipif(not node_available(), reason="node not installed")


def _archive():
    out = []
    for i in range(60):
        over = {"channel_id": "UC2", "channel_title": "Channel Two"} if i % 2 else {}
        out.append(video("v%03d" % i, "2026-01-%02dT00:%02d:00Z" % (i // 3 + 1, i), **over))
    return out


def _after_bootstrap(expr):
    script = extract_script(render_export(_archive()))
    snippet = """
    history.replaceState = function () {};
    setTimeout(function () {
      console.log(JSON.stringify(%s));
      process.exit(0);
    }, 300);
    """ % expr
    return json.loads(run_node(script, snippet))


def test_pick_random_is_a_permutation_prefix():
    out = _after_bootstrap(
        "(function () {"
        "  var seq = [0.9, 0.1, 0.5, 0.0, 0.99];"
        "  var i = 0;"
        "  var r = function () { return seq[i++ % seq.length]; };"
        "  return {few: pickRandom([1, 2, 3, 4, 5, 6], 3, r).length,"
        "          all: pickRandom([1, 2, 3], 10, Math.random).slice().sort(),"
        "          none: pickRandom([], 5, Math.random)};"
        "})()"
    )
    assert out == {"few": 3, "all": [1, 2, 3], "none": []}


def test_roll_draws_unread_videos_from_the_current_selection():
    out = _after_bootstrap(
        "(function () {"
        "  for (var i = 0; i < 60; i += 2) readSet.add('v' + String(i).padStart(3, '0'));"
        "  document.getElementById('channel-filter').value = 'UC2';"
        "  applyFiltersAndSort(1);"
        "  rollRandom();"
        "  var ids = filtered.map(function (v) { return v.video_id; });"
        "  return {n: ids.length, page: currentPage,"
        "          unique: new Set(ids).size,"
        "          allUnread: ids.every(function (id) { return !readSet.has(id); }),"
        "          allUC2: filtered.every(function (v) { return v.channel_id === 'UC2'; }),"
        "          sameAsPick: ids.join() === randomIds.join(),"
        "          count: document.getElementById('results-count').textContent};"
        "})()"
    )
    assert out["n"] == 20  # PAGE_SIZE out of 30 unread UC2 videos
    assert out["unique"] == 20 and out["allUnread"] and out["allUC2"] and out["sameAsPick"]
    assert out["page"] == 1
    assert out["count"].endswith("Zufallsauswahl")


def test_the_pick_survives_a_rerender_and_a_read_toggle():
    out = _after_bootstrap(
        "(function () {"
        "  rollRandom();"
        "  var before = filtered.map(function (v) { return v.video_id; }).join();"
        "  readSet.add(filtered[0].video_id);"
        "  applyFiltersAndSort();"
        "  return before === filtered.map(function (v) { return v.video_id; }).join();"
        "})()"
    )
    assert out is True


def test_reset_and_filter_clicks_end_the_pick():
    out = _after_bootstrap(
        "(function () {"
        "  rollRandom();"
        "  resetFilters();"
        "  var afterReset = [randomIds, filtered.length];"
        "  rollRandom();"
        "  setChannelFilter('UC2');"
        "  return {afterReset: afterReset, afterChannel: [randomIds, filtered.length]};"
        "})()"
    )
    assert out == {"afterReset": [None, 60], "afterChannel": [None, 30]}


def test_pagination_carries_a_back_to_top_button():
    out = _after_bootstrap(
        "(function () {"
        "  var multi = document.getElementById('pagination').innerHTML;"
        "  rollRandom();"
        "  var single = document.getElementById('pagination').innerHTML;"
        "  return {multi: multi.indexOf('scrollToTop()') > -1,"
        "          single: single.indexOf('scrollToTop()') > -1,"
        "          label: single.indexOf('Nach oben') > -1};"
        "})()"
    )
    assert out == {"multi": True, "single": True, "label": True}
