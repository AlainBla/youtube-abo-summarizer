"""Chinese words slipped into a German summary are caught.

GLM-5.3-Flash wrote "zur生存sbedingung" and "的开发者" into 7 of its first 57
summaries. A summary with CJK script the source does not contain is retried
once and rejected if the retry slips too, which hands it to the fallback model.
"""
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import openrouter

TRANSCRIPT = "[0:00] Hallo. [1:00] Epic braucht Geld. [2:00] Ende."
CLEAN = '<p>Epic braucht Geld. <a href="https://www.youtube.com/watch?v=vid&t=60" class="ts-link">1:00</a></p>'
DIRTY = CLEAN.replace("Geld", "Geld zur生存sbedingung")


def test_a_chinese_word_in_german_text_is_found():
    assert openrouter._foreign_script(DIRTY, TRANSCRIPT) == ["生存"]
    assert openrouter._foreign_script(CLEAN, TRANSCRIPT) == []


@pytest.mark.parametrize("word, run", [
    ("Logistikزيدkrieg", "زيد"),          # Gemma, Arabic
    ("Geldпечаkens", "печа"),             # Gemma, Cyrillic
    ("Puzzle-Spielen خواهند Brian", "خواهند"),  # Mistral, Persian
    ("Energie 저장ung", "저장"),            # Gemma, Hangul
    ("Immobilienडील", "डील"),             # Gemma, Devanagari
])
def test_other_scripts_are_found_too(word, run):
    assert openrouter._foreign_script(f"<p>{word}</p>", TRANSCRIPT) == [run]


@pytest.mark.parametrize("text", [
    "Efﬁzienz", "Li₂Fe₁₋ₓAlₓS₂", "Hawaiʻi", "α-Strahlung und Ω", "Café, Łódź, Ærø", "5\u202f000 ft",
])
def test_latin_extras_and_greek_pass(text):
    assert openrouter._foreign_script(f"<p>{text}</p>", TRANSCRIPT) == []


def test_script_the_source_contains_passes():
    html = "<p>Die Sendung 『ゲームセンターCX』 feiert Jubiläum.</p>"
    assert openrouter._foreign_script(html, "Titel: ゲームセンターCX DVD-BOX") == []


def test_markup_is_not_inspected():
    assert openrouter._foreign_script('<p title="生存">ok</p>', TRANSCRIPT) == []


def _fake_client(answers, calls):
    def create(**kw):
        calls.append(kw)
        content = answers.pop(0)
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content=content), finish_reason="stop")])
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


@pytest.fixture(autouse=True)
def no_candidates(monkeypatch):
    monkeypatch.setattr(openrouter.tag_vocab, "record_candidates", lambda r: None)


def test_one_slip_is_retried_and_the_clean_retry_kept(monkeypatch):
    calls = []
    monkeypatch.setattr(openrouter, "build_client", lambda: _fake_client([DIRTY, CLEAN], calls))
    html, _ = openrouter.summarize_video("vid", "Titel", TRANSCRIPT, "m")
    assert len(calls) == 2 and "生存" not in html


def test_two_slips_reject_the_summary(monkeypatch):
    calls = []
    monkeypatch.setattr(openrouter, "build_client", lambda: _fake_client([DIRTY, DIRTY], calls))
    with pytest.raises(openrouter.SummaryRejected, match="foreign script"):
        openrouter.summarize_video("vid", "Titel", TRANSCRIPT, "m")


def test_a_clean_summary_costs_one_call(monkeypatch):
    calls = []
    monkeypatch.setattr(openrouter, "build_client", lambda: _fake_client([CLEAN], calls))
    openrouter.summarize_video("vid", "Titel", TRANSCRIPT, "m")
    assert len(calls) == 1


def test_a_batch_answer_with_a_slip_is_rejected():
    with pytest.raises(openrouter.SummaryRejected, match="foreign script"):
        openrouter.finish_batch_summary("vid", TRANSCRIPT, DIRTY, "stop", title="Titel")


def test_the_prompt_forbids_it():
    assert "never let a word or character from another script" in openrouter.SYSTEM_PROMPT
