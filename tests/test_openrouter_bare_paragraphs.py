"""Tests for _wrap_bare_paragraphs — running text the model left outside <p>.

GLM-5.3-Flash sometimes drops the paragraph tags: for the intro only, or for
every paragraph with a Markdown title on top (eR8zhYYg-yc). The card then has
no paragraph spacing and, without any </p>, no "more" split.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from openrouter import _wrap_bare_paragraphs as wrap
from openrouter import repair_summary_html
from renderer import _summary_preview


LINK = '<a href="https://www.youtube.com/watch?v=X&t=64" class="ts-link">1:04</a>'


def test_bare_intro_becomes_a_paragraph():
    html = f"Die Einleitung. {LINK}\n<h3>Teil 1 {LINK}</h3>\n<p>Text.</p>"
    assert wrap(html) == f"<p>Die Einleitung. {LINK}</p>\n<h3>Teil 1 {LINK}</h3>\n<p>Text.</p>"


def test_bare_section_bodies_become_paragraphs():
    html = f"<h3>Teil 1 {LINK}</h3>\nErster Absatz. {LINK}\n\n<h3>Teil 2</h3>\nZweiter Absatz."
    assert wrap(html) == (f"<h3>Teil 1 {LINK}</h3>\n<p>Erster Absatz. {LINK}</p>\n\n"
                          "<h3>Teil 2</h3>\n<p>Zweiter Absatz.</p>")


def test_line_starting_with_an_inline_tag_is_text():
    html = "<h3>Teil</h3>\n<em>Spiel</em> ist gut."
    assert wrap(html) == "<h3>Teil</h3>\n<p><em>Spiel</em> ist gut.</p>"


def test_leading_markdown_title_is_dropped():
    html = "# Die Greggys 2026\n\nDie Einleitung.\n<h3>Teil</h3>\n<p>Text.</p>"
    assert wrap(html) == "<p>Die Einleitung.</p>\n<h3>Teil</h3>\n<p>Text.</p>"


def test_later_markdown_heading_becomes_h3():
    html = "<p>Einleitung.</p>\n## Abschnitt ##\n<p>Text.</p>"
    assert wrap(html) == "<p>Einleitung.</p>\n<h3>Abschnitt</h3>\n<p>Text.</p>"


def test_text_continuing_inside_an_open_paragraph_is_untouched():
    html = f"<p>Ein Satz, der\nin der nächsten Zeile weitergeht {LINK}.</p>\n<ul>\n<li>a\n</li>\n</ul>"
    assert wrap(html) == html


def test_well_formed_summary_is_untouched():
    html = f"<p>Intro {LINK}</p>\n\n<h3>Teil {LINK}</h3>\n<p>Text {LINK}</p>\n<!-- kommentar -->"
    assert wrap(html) == html


def test_tail_after_stray_paragraph_end_is_left_for_the_stray_pass():
    html = f"<p>Ein Satz {LINK}</p>\n. Weiter.</p>"
    assert wrap(html) == html
    assert repair_summary_html(html) == f"<p>Ein Satz {LINK}. Weiter.</p>"


def test_repair_keeps_the_paragraph_end_before_a_bare_line():
    # Without the wrap pass, the stray pass would read the bare line as a
    # sentence tail and drop the </p> in front of it.
    html = "<p>Erster.</p>\nZweiter Absatz."
    assert repair_summary_html(html) == "<p>Erster.</p>\n<p>Zweiter Absatz.</p>"


def test_repaired_markdown_summary_gets_a_more_split():
    html = ("# Titel\n\nEinleitung in zwei Sätzen.\n\n"
            f"<h3>Teil 1 {LINK}</h3>\nErster Absatz. {LINK}\n")
    first, rest = _summary_preview(repair_summary_html(html, "X"))
    assert first == "<p>Einleitung in zwei Sätzen.</p>"
    assert rest.startswith("<h3>Teil 1")


def test_figure_line_is_markup_not_text():
    html = "<p>Intro.</p>\n<figure></figure>\n<p>Text.</p>"
    assert wrap(html) == html


def test_line_with_a_block_tag_after_junk_is_left_alone():
    html = "}<p>Intro.</p>\n<h3>Teil</h3>"
    assert wrap(html) == html


def test_code_fence_lines_are_dropped():
    html = "```html\n<p>Intro.</p>\n```"
    assert wrap(html) == "<p>Intro.</p>"
