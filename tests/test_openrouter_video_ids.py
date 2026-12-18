"""Timestamp links get the right video ID, and bare [M:SS] markers become links.

Both were found in the production store on 2026-12-18: 53 summaries whose links
carried a mistyped ID (Gemma, gpt-oss), and a Mistral summary with 72 markers
copied from the transcript instead of anchors. The video ID comes from the
caller, never from the fragment.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from openrouter import repair_summary_html

VID = "CPCBZK4FEso"


def link(secs, label, vid=VID):
    return f'<a href="https://www.youtube.com/watch?v={vid}&t={secs}" class="ts-link">{label}</a>'


def test_mistyped_id_is_replaced():
    html = f"<p>Satz {link(91, '1:31', vid='CPBZK4FEso')}</p>"
    assert repair_summary_html(html, VID) == f"<p>Satz {link(91, '1:31')}</p>"


def test_id_with_spaces_and_words_is_replaced():
    html = f"<p>Satz {link(1260, '21:00', vid='51UU-o que4v4')}</p>"
    assert repair_summary_html(html, VID) == f"<p>Satz {link(1260, '21:00')}</p>"


def test_id_with_a_stray_ampersand_is_replaced():
    html = f"<p>Satz {link(994, '16:34', vid='LBknse-TiT&e')}</p>"
    assert repair_summary_html(html, VID) == f"<p>Satz {link(994, '16:34')}</p>"


def test_seconds_in_place_of_the_id():
    html = '<p>Satz <a href="https://www.youtube.com/watch?v=120" class="ts-link">2:00</a></p>'
    assert repair_summary_html(html, VID) == f"<p>Satz {link(120, '2:00')}</p>"


def test_bare_markers_become_links():
    html = "<p>Erster Satz. [1:00] Zweiter Satz. [1:02:03]</p>"
    assert repair_summary_html(html, VID) == (
        f"<p>Erster Satz. {link(60, '1:00')} Zweiter Satz. {link(3723, '1:02:03')}</p>"
    )


def test_markers_inside_links_and_attributes_are_left_alone():
    # Gemma labels its links "[01:01]"; that label is fine and must not nest.
    html = (f'<p title="[9:99]">Satz <a href="https://www.youtube.com/watch?v={VID}&t=61" '
            f'class="ts-link">[01:01]</a></p>')
    out = repair_summary_html(html, VID)
    assert out.count("<a ") == 1
    assert 'title="[9:99]"' in out


def test_without_video_id_nothing_changes_here():
    html = f"<p>Satz [1:00] {link(91, '1:31', vid='CPBZK4FEso')}</p>"
    assert repair_summary_html(html) == html
