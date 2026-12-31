"""Isolation and rule-enforcement tests for player.py."""

import json
from pathlib import Path

import check_puzzle
import config
import player


def _load_sample_puzzle():
    sample_path = Path(__file__).resolve().parent.parent / "sample_puzzle.json"
    return json.loads(sample_path.read_text(encoding="utf-8"))


def _make_articles_with_secret_markers(puzzle):
    """Create articles containing unique body-only marker tokens for each topic."""
    markers = {
        "sports": "SECRETBODYSPORTS991",
        "entertainment": "SECRETBODYENTERTAIN882",
        "current_affairs": "SECRETBODYCURRAFF773",
        "other": "SECRETBODYOTHER664",
    }
    articles = []
    for w in puzzle["words"]:
        topic = w["topic"]
        articles.append(
            {
                "title": w["source"]["title"],
                "url": w["source"]["url"],
                "published_date": w["source"]["published_date"],
                "topic": topic,
                "trail_text": f"TRAILSECRET_{topic.upper()}",
                "body_text": f"Body text with unique marker {markers[topic]} for testing isolation.",
            }
        )
    return articles, markers


def test_no_forbidden_body_text_or_answers_leak_into_player_prompts():
    puzzle = _load_sample_puzzle()
    articles, markers = _make_articles_with_secret_markers(puzzle)
    # Distinct sentinel answers that do not appear in sample headlines/clues
    sentinel_answers = {
        "1D": "QXZTRPL",
        "2D": "JVWKMB",
        "3A": "FHYGP",
        "4D": "BDZNVQ",
        "5D": "LKMPR",
        "6D": "TXQWNB",
        "7A": "GHYJK",
        "8A": "VBNMKQ",
    }
    test_puzzle = json.loads(json.dumps(puzzle))
    for w in test_puzzle["words"]:
        w["answer"] = sentinel_answers[w["id"]]

    for persona in config.PERSONA_LIMITS:
        captured_prompts = []

        def fake_llm(prompt, **_kwargs):
            captured_prompts.append(prompt)
            # Always guess blank to force multiple turns until give-up
            return {"word": "1D", "guess": ""}

        player.play_persona(persona, test_puzzle, articles, llm_call=fake_llm)
        assert captured_prompts, f"{persona} should have made at least one LLM call"

        allowed_topics = config.PERSONA_FULL_TEXT_TOPICS[persona]
        for prompt in captured_prompts:
            # No sentinel answer may ever appear in the prompt
            for ans in sentinel_answers.values():
                assert ans not in prompt, f"Answer {ans} leaked to {persona}!"

            # Allowed topic body markers ARE present; forbidden topic body markers MUST NOT be present
            for topic, marker in markers.items():
                if topic in allowed_topics:
                    assert marker in prompt, f"Allowed marker for {topic} missing for {persona}"
                else:
                    assert marker not in prompt, f"Forbidden body marker for {topic} leaked to {persona}!"
                    assert f"TRAILSECRET_{topic.upper()}" not in prompt, (
                        f"Forbidden trail_text for {topic} leaked to {persona}!"
                    )


def test_give_up_limit_and_crossing_letters_enforced():
    puzzle = _load_sample_puzzle()
    articles, _ = _make_articles_with_secret_markers(puzzle)

    # sports_fan solves 2D (WICKET), then misses 3 in a row -> must stop and gave_up=True
    turns = iter([
        {"word": "2D", "guess": "WICKET"},  # correct -> streak resets to 0
        {"word": "1D", "guess": "WRONG"},   # miss 1
        {"word": "3A", "guess": ""},        # miss 2
        {"word": "4D", "guess": "NOPE"},    # miss 3 -> STOP!
        {"word": "5D", "guess": "MEDAL"},   # must never be called
    ])
    seen_prompts = []

    def fake_llm(prompt, **_kwargs):
        seen_prompts.append(prompt)
        return next(turns)

    play = player.play_persona("sports_fan", puzzle, articles, llm_call=fake_llm)
    assert play["words_solved"] == 1
    assert play["gave_up"] is True
    assert len(play["attempts"]) == 4
    assert len(seen_prompts) == 4

    # Verify crossing letter 'K' or 'C' or 'T' from 2D (WICKET) was revealed in later prompt
    # 7A (ACTOR) crosses 2D (WICKET) at cell (6,7) -> wait: row 6, col 7 is 'T' in WICKET and index 2 in ACTOR
    assert "__T__" in seen_prompts[1], "Expected crossing letter 'T' from solved 2D (WICKET) in 7A pattern!"


def test_full_play_output_passes_check_puzzle():
    puzzle = _load_sample_puzzle()
    articles, _ = _make_articles_with_secret_markers(puzzle)

    # Always guess wrong so each persona hits its exact give-up limit
    plays = player.play_all_personas(
        puzzle,
        articles,
        llm_call=lambda *_a, **_k: {"word": "", "guess": ""},
    )
    puzzle["plays"] = plays
    assert check_puzzle.check(puzzle) == []
    for p in plays:
        assert p["gave_up"] is True
        assert p["words_solved"] == 0
        assert p["model"] == config.GEMINI_MODEL
        assert len(p["attempts"]) == config.PERSONA_LIMITS[p["persona"]]
