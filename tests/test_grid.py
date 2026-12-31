"""Tests for grid.py (backtracking builder, numbering, connectivity, validator)."""

import json
from pathlib import Path

import check_puzzle
import grid


def _make_candidates(words, news_date="2026-12-30"):
    articles = {}
    candidates = []
    for i, ans in enumerate(words):
        url = f"https://example.com/article-{i}"
        articles[url] = {
            "title": f"Headline about {ans.lower()}",
            "url": url,
            "published_date": news_date,
            "body_text": f"Full article text mentioning {ans.lower()} in context.",
            "topic": "sports",
        }
        candidates.append(
            {
                "answer": ans,
                "clue": f"Mystery item number {i}",
                "topic": "sports",
                "source": {
                    "title": f"Headline about {ans.lower()}",
                    "url": url,
                    "published_date": news_date,
                },
            }
        )
    return candidates, articles


def test_sample_puzzle_passes_validator():
    sample_path = Path(__file__).resolve().parent.parent / "sample_puzzle.json"
    puzzle = json.loads(sample_path.read_text(encoding="utf-8"))
    assert grid.validate_puzzle_structure(puzzle) == []
    assert check_puzzle.check(puzzle) == []


def test_build_grid_connects_8_words():
    words = ["TRAILER", "WICKET", "ALBUM", "BUDGET", "MEDAL", "MERGER", "ACTOR", "SINGER"]
    candidates, _ = _make_candidates(words)
    result = grid.build_grid(candidates, target_count=8, time_limit=5.0)
    assert result is not None
    rows, numbered = result
    puzzle = {
        "puzzle_id": "test-1",
        "news_date": "2026-12-30",
        "grid": rows,
        "words": numbered,
    }
    assert grid.validate_puzzle_structure(puzzle) == []
    assert len(numbered) == 8
    assert grid.is_connected(rows)


def test_build_grid_selects_8_from_larger_pool():
    words = [
        "QUANTUM", "ZEBRA", "WICKET", "ALBUM", "BUDGET", "MEDAL",
        "MERGER", "ACTOR", "SINGER", "TRAILER", "STRIKE", "SENATE",
    ]
    candidates, _ = _make_candidates(words)
    result = grid.build_grid(candidates, target_count=8, time_limit=5.0)
    assert result is not None
    rows, numbered = result
    puzzle = {
        "puzzle_id": "test-2",
        "news_date": "2026-12-30",
        "grid": rows,
        "words": numbered,
    }
    assert grid.validate_puzzle_structure(puzzle) == []


def test_clue_contains_answer_matches_checker():
    assert grid.clue_contains_answer("CAT", "A scatterbrained pet") is True
    assert grid.clue_contains_answer("AIRLINE", "The air-line merger") is True
    assert grid.clue_contains_answer("MEDAL", "A sprinter won her first prize") is False


def test_validate_candidate_rejects_bad_entries():
    cands, articles = _make_candidates(["MEDAL"])
    good = cands[0]
    assert grid.validate_candidate(good, "2026-12-30", articles) == []

    # Clue contains answer (even with punctuation)
    bad_clue = {**good, "clue": "A me-dal for the winner"}
    assert any("clue contains" in e for e in grid.validate_candidate(bad_clue, "2026-12-30", articles))

    # Wrong date
    bad_date = {**good, "source": {**good["source"], "published_date": "2026-12-29"}}
    assert any("published_date" in e for e in grid.validate_candidate(bad_date, "2026-12-30", articles))

    # Answer missing from article
    bad_ans = {**good, "answer": "ORBIT"}
    assert any("not found in source article" in e for e in grid.validate_candidate(bad_ans, "2026-12-30", articles))


def test_connectivity_detects_disconnected_grid():
    disconnected = [
        "CAT######",
        "#########",
        "#########",
        "#########",
        "######DOG",
        "#########",
        "#########",
        "#########",
        "#########",
    ]
    assert grid.is_connected(disconnected) is False


def test_build_grid_returns_none_when_fewer_than_8_words():
    candidates, _ = _make_candidates(["CAT", "DOG", "BAT"])
    assert grid.build_grid(candidates, target_count=8, time_limit=1.0) is None
