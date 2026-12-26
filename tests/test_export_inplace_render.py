"""A read toggle must not tear down a playing embed in another card.

Under the "unread" filter, marking a card read removes it and pulls the next
page's first card up. inPlacePlan() keeps every surviving card node and only
inserts the newcomer, so the <iframe> in another card keeps playing.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from export_harness import extract_script, node_available, render_export, run_node, video

pytestmark = pytest.mark.skipif(not node_available(), reason="node not installed")


def _plan(dom, slice_):
    script = extract_script(render_export([video("v1", "2026-01-01T00:00:00Z")]))
    snippet = "console.log(JSON.stringify(inPlacePlan(%s, %s))); process.exit(0);" % (
        json.dumps(dom), json.dumps(slice_))
    return json.loads(run_node(script, snippet))


def test_a_removal_that_pulls_in_the_next_card_is_done_in_place():
    plan = _plan(["a", "b", "c", "d"], ["a", "c", "d", "e"])
    assert plan == {"remove": ["b"], "insert": [["e", "d"]], "kept": ["a", "c", "d"]}


def test_pure_removal_inserts_nothing():
    plan = _plan(["a", "b", "c"], ["a", "c"])
    assert plan == {"remove": ["b"], "insert": [], "kept": ["a", "c"]}


def test_new_cards_before_the_first_survivor_go_in_front():
    plan = _plan(["b", "c"], ["x", "y", "b", "c"])
    assert plan["insert"] == [["x", None], ["y", "x"]]
    assert plan["remove"] == []


def test_a_reorder_needs_a_rebuild():
    assert _plan(["a", "b", "c"], ["b", "a", "c"]) is None


def test_no_survivor_keeps_nothing():
    plan = _plan(["a", "b"], ["c", "d"])
    assert plan["kept"] == []
