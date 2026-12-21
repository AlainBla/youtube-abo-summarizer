"""A tag written "< a href=...>" is text to the browser (HBhfMNewip8)."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from openrouter import _close_spaced_tags as close
from openrouter import repair_summary_html

HREF = 'href="https://www.youtube.com/watch?v=X&t=66" class="ts-link"'


def test_spaced_anchor_is_closed_up():
    html = f"<p>Satz < a {HREF}>1:06</a>.</p>"
    assert close(html) == f"<p>Satz <a {HREF}>1:06</a>.</p>"


def test_spaced_closing_tags_are_closed_up():
    assert close("<p>Satz < /p>\n<  h3>Teil</h3>") == "<p>Satz </p>\n<h3>Teil</h3>"


def test_comparison_in_text_is_left_alone():
    html = "<p>Wenn x < 5 ist und a < b gilt.</p>"
    assert close(html) == html


def test_repair_turns_the_spaced_link_into_a_working_one():
    html = f"<p>Satz < a {HREF}>1:06</a>.</p>"
    assert repair_summary_html(html, "X") == f'<p>Satz <a {HREF}>1:06</a>.</p>'
