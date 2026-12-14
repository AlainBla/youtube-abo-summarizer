"""The small x at the right edge of the archive's text fields.

Each text field (search, sync e-mail, login code, ingest) sits in a
``.clearable`` wrapper with a ``.clear-btn`` right behind it; CSS hides the
button while the placeholder shows, and ``clearInputField()`` empties the field
and fires ``input`` so the search re-renders exactly as after manual deletion.
"""
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from export_harness import extract_script, node_available, render_export, run_node, video

FIELDS = ["search", "sync-email", "sync-code", "ingest-input"]


def _html():
    return render_export([video("v001", "2026-01-01T00:00:00Z")],
                         sync_url="https://sync.example.com")


@pytest.mark.parametrize("field", FIELDS)
def test_every_text_field_has_a_clear_button_right_after_it(field):
    html = _html()
    m = re.search(r'<span class="clearable[^"]*"><input [^>]*id="%s"[^>]*>'
                  r'<button type="button" class="clear-btn" onclick="clearInputField\(this\)"'
                  % field, html)
    assert m, field


def test_button_hidden_while_field_is_empty():
    html = _html()
    assert ".clearable input:placeholder-shown + .clear-btn { display: none; }" in html
    # Every clearable field needs a placeholder, or the rule never hides the x.
    for field in FIELDS:
        tag = re.search(r'<input [^>]*id="%s"[^>]*>' % field, html).group(0)
        assert "placeholder=" in tag, field


def test_native_search_cancel_hidden_to_avoid_two_crosses():
    assert "#search::-webkit-search-cancel-button" in _html()


@pytest.mark.skipif(not node_available(), reason="node not installed")
def test_clear_empties_field_fires_input_and_focuses():
    script = extract_script(_html())
    snippet = """
    function fakeInput(value) {
      return {
        value: value, events: [], focused: false,
        dispatchEvent: function (e) { this.events.push([e.type, e.bubbles]); },
        focus: function () { this.focused = true; },
      };
    }
    const full = fakeInput('rust');
    clearInputField({ previousElementSibling: full });
    const empty = fakeInput('');
    clearInputField({ previousElementSibling: empty });
    console.log(JSON.stringify({ full: full, empty: empty }));
    process.exit(0);
    """
    out = json.loads(run_node(script, snippet))
    assert out["full"] == {"value": "", "events": [["input", True]], "focused": True}
    # Nothing to clear: no event, so no needless re-render.
    assert out["empty"]["events"] == []
