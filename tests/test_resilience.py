"""Offline tests for retries (cap 60s), incremental resume, and fetched-topic bounds."""

import json
import time
from pathlib import Path
from types import SimpleNamespace

import config
import creator
import llm
import news
import player
import reflect
import run_loop


def test_llm_retries_503_up_to_8_times_capped_at_60s(monkeypatch):
    sleeps = []
    calls = {"n": 0}

    def fake_generate_content(**_kwargs):
        calls["n"] += 1
        if calls["n"] < 8:
            raise RuntimeError("503 UNAVAILABLE: model overloaded")
        return SimpleNamespace(text='{"ok": true}')

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate_content))
    monkeypatch.setattr(llm, "_get_client", lambda: fake_client)
    monkeypatch.setattr(llm, "_pace_calls", lambda: None)
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))

    result = llm.generate_json("ping", temperature=0.0)
    assert result == {"ok": True}
    assert calls["n"] == 8
    # 7 retries: 2, 4, 8, 16, 32, 60, 60 (capped at 60s)
    assert sleeps == [2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0]


def test_llm_treats_timeout_as_retryable(monkeypatch):
    sleeps = []
    calls = {"n": 0}

    def fake_generate_content(**_kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TimeoutError("request timed out after 60s")
        return SimpleNamespace(text='{"ok": true}')

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate_content))
    monkeypatch.setattr(llm, "_get_client", lambda: fake_client)
    monkeypatch.setattr(llm, "_pace_calls", lambda: None)
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))

    assert llm.generate_json("ping", temperature=0.0) == {"ok": True}
    assert calls["n"] == 2
    assert sleeps == [2.0]


def test_reflect_keeps_unfetched_other_topic_at_zero():
    base = {
        "sports": 3,
        "entertainment": 2,
        "current_affairs": 3,
        "other": 0,
    }
    proposed = {
        "sports": 4,
        "entertainment": 2,
        "current_affairs": 1,
        "other": 5,  # must be ignored/locked to 0
    }
    updated = reflect._normalize_topic_targets(base, proposed)
    assert updated["other"] == 0
    assert sum(updated.values()) == 8


def test_run_loop_resumes_without_regenerating_or_replaying(tmp_path, monkeypatch):
    # Redirect paths into tmp_path so we never touch real runs/ or strategy.json
    train_dir = tmp_path / "train"
    strat_dir = tmp_path / "strategies"
    strat_dir.mkdir(parents=True)
    active_strat = tmp_path / "strategy.json"
    log_path = tmp_path / "improvement_log.md"

    baseline = {
        "version": 0,
        "topic_targets": {"sports": 3, "entertainment": 2, "current_affairs": 3, "other": 0},
        "sourcing": "mixed",
        "answer_difficulty": "medium",
        "clue_specificity": "medium",
        "clue_style": "Clear clues.",
        "lessons_learned": [],
        "last_change": "baseline",
    }
    (strat_dir / "baseline.json").write_text(json.dumps(baseline), encoding="utf-8")

    monkeypatch.setattr(config, "TRAIN_DIR", train_dir)
    monkeypatch.setattr(config, "STRATEGIES_DIR", strat_dir)
    monkeypatch.setattr(config, "STRATEGY_PATH", active_strat)
    monkeypatch.setattr(config, "IMPROVEMENT_LOG_PATH", log_path)
    monkeypatch.setattr(llm, "check_gemini_connection", lambda: None)

    sample = json.loads((Path(__file__).resolve().parent.parent / "sample_puzzle.json").read_text(encoding="utf-8"))
    sample_no_plays = {k: v for k, v in sample.items() if k != "plays"}
    sample_no_plays["news_date"] = config.TRAIN_DATES[0]
    for w in sample_no_plays["words"]:
        w["source"]["published_date"] = config.TRAIN_DATES[0]
    plays_by_persona = {p["persona"]: p for p in sample["plays"]}

    counts = {"news": 0, "create": 0, "play": []}

    def fake_fetch(_date):
        counts["news"] += 1
        return []

    def fake_create(_date, _pid, _arts, _strat):
        counts["create"] += 1
        return json.loads(json.dumps(sample_no_plays))

    def fake_play_crash_on_second(persona, _puzzle, _arts):
        counts["play"].append(persona)
        if persona == "entertainment_fan":
            raise RuntimeError("503 UNAVAILABLE")
        return json.loads(json.dumps(plays_by_persona[persona]))

    def fake_play_ok(persona, _puzzle, _arts):
        counts["play"].append(persona)
        return json.loads(json.dumps(plays_by_persona[persona]))

    def fake_reflect(puzzle, current_strategy):
        nxt = dict(current_strategy)
        nxt["version"] = 1
        rec = {
            "puzzle_id": puzzle["puzzle_id"],
            "news_date": puzzle["news_date"],
            "from_version": 0,
            "to_version": 1,
            "stats": reflect.compute_stats(puzzle),
            "hypothesis": "Mock hypothesis.",
            "changes": ["mock change"],
        }
        return nxt, rec

    monkeypatch.setattr(news, "fetch_news", fake_fetch)
    monkeypatch.setattr(creator, "create_puzzle", fake_create)
    monkeypatch.setattr(player, "play_persona", fake_play_crash_on_second)
    monkeypatch.setattr(reflect, "reflect_and_update", fake_reflect)

    # First run: creates puzzle, saves sports_fan, crashes on entertainment_fan
    try:
        run_loop.run_training_loop(rounds=1)
        assert False, "Expected simulated 503 crash"
    except RuntimeError as exc:
        assert "503" in str(exc)

    saved_puzzle = json.loads((train_dir / "round_1_puzzle.json").read_text(encoding="utf-8"))
    assert len(saved_puzzle["plays"]) == 1
    assert saved_puzzle["plays"][0]["persona"] == "sports_fan"
    assert counts["create"] == 1

    # Second run: MUST NOT regenerate puzzle, MUST NOT replay sports_fan
    monkeypatch.setattr(player, "play_persona", fake_play_ok)
    run_loop.run_training_loop(rounds=1)

    assert counts["create"] == 1, "Saved puzzle must not be regenerated"
    assert counts["play"] == [
        "sports_fan",
        "entertainment_fan",  # crashed here
        "entertainment_fan",  # resumed here
        "current_affairs_fan",
    ]
    assert (train_dir / "round_1_reflection.json").exists()
    assert log_path.exists()

    # Third run: round 1 completely done -> MUST NOT refetch news at all
    prev_news = counts["news"]
    run_loop.run_training_loop(rounds=1)
    assert counts["news"] == prev_news, "Completed round must not refetch news"


def test_audit_player_prompts_passes_clean_and_catches_leaks(monkeypatch):
    sample = json.loads((Path(__file__).resolve().parent.parent / "sample_puzzle.json").read_text(encoding="utf-8"))
    articles = [
        {
            "title": w["source"]["title"],
            "url": w["source"]["url"],
            "published_date": w["source"]["published_date"],
            "topic": w["topic"],
            "body_text": (
                "Intro text padding. " * 15
                + f"UNIQUEFORBIDDENMARKER_{w['topic'].upper()}_12345678901234567890 "
                + "More padding. " * 10
            ),
        }
        for w in sample["words"]
    ]

    # Clean path must pass
    run_loop.audit_player_prompts(sample, articles)

    # Answer leak inside clue must fail clearly
    leaky_puzzle = json.loads(json.dumps(sample))
    leaky_puzzle["words"][0]["clue"] = f"Clearly mentions {leaky_puzzle['words'][0]['answer'].lower()} here"
    try:
        run_loop.audit_player_prompts(leaky_puzzle, articles)
        assert False, "Expected RuntimeError for answer leak"
    except RuntimeError as exc:
        assert "audit FAILED" in str(exc)

    # Forbidden body leak must fail clearly
    orig_builder = player.build_allowed_news_context
    monkeypatch.setattr(
        player,
        "build_allowed_news_context",
        lambda persona, arts: orig_builder(persona, arts) + "\n" + arts[0]["body_text"],
    )
    try:
        run_loop.audit_player_prompts(sample, articles)
        assert False, "Expected RuntimeError for forbidden body leak"
    except RuntimeError as exc:
        assert "forbidden_body_leaks" in str(exc)


def test_news_uses_3_combined_queries_and_in_memory_cache(monkeypatch):
    seen_params = []
    news._MEMORY_CACHE.clear()

    def fake_get(params, api_key, max_retries=4):
        seen_params.append(dict(params))
        cats = params["categories"]
        body = (
            f"English article body for {cats} with plenty of standard ASCII words "
            "describing real news events happening on the target day in detail."
        )
        return SimpleNamespace(
            headers={"X-API-Quota-Request": "1.2", "X-API-Quota-Left": "48.8"},
            json=lambda: {
                "news": [
                    {
                        "id": f"id-{cats}",
                        "title": f"English story for {cats}",
                        "url": f"https://example.com/{cats.replace(',', '-')}",
                        "publish_date": "2026-12-27 10:00:00",
                        "text": body,
                    }
                ]
            },
        )

    monkeypatch.setattr(news, "_get_with_backoff", fake_get)
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    first = news.fetch_news("2026-12-27", api_key="mock-key")
    second = news.fetch_news("2026-12-27", api_key="mock-key")

    assert len(seen_params) == 3
    assert [(p["categories"], p["number"]) for p in seen_params] == [
        ("sports", 20),
        ("entertainment", 20),
        ("politics,business,technology", 30),
    ]
    assert {a["topic"] for a in first} == {"sports", "entertainment", "current_affairs"}
    assert second is first
    news._MEMORY_CACHE.clear()


def test_bulletin_pages_and_generic_media_words_are_excluded():
    import grid

    bad_item_1 = {
        "id": "1",
        "title": "Geo Headlines 3PM | 27 December 2026",
        "url": "https://www.geo.tv/shows/geo-headlines/696690-geo-headlines-3pm-27-december-2026",
        "publish_date": "2026-12-27 15:00:00",
        "text": "Broadcast headlines summary text. " * 10,
    }
    bad_item_2 = {
        "id": "2",
        "title": "GEO HEADLINES 31-12-2026",
        "url": "https://www.geo.tv/shows/geo-headlines/697128-geo-headlines-31-12-2026",
        "publish_date": "2026-12-28 00:00:00",
        "text": "Broadcast headlines summary text. " * 10,
    }
    good_item = {
        "id": "3",
        "title": "Star striker scores winner in late derby clash",
        "url": "https://example.com/sport/late-derby-winner",
        "publish_date": "2026-12-27 18:00:00",
        "text": "A dramatic late goal sealed the derby victory in front of a packed stadium. " * 5,
    }

    assert news._normalize_article(bad_item_1, "2026-12-27", "entertainment", "entertainment") is None
    assert news._normalize_article(bad_item_2, "2026-12-28", "entertainment", "entertainment") is None
    assert news._normalize_article(good_item, "2026-12-27", "sports", "sports") is not None

    url = "https://example.com/article"
    articles = {
        url: {
            "title": "Daily briefing with headlines and bulletin news",
            "trail_text": "",
            "body_text": "Contains headlines, headline, bulletin, bulletins, and news.",
        }
    }
    for banned in ("HEADLINES", "HEADLINE", "BULLETIN", "BULLETINS", "NEWS"):
        cand = {
            "answer": banned,
            "clue": "A TV broadcast segment",
            "topic": "entertainment",
            "source": {"title": "t", "url": url, "published_date": "2026-12-27"},
        }
        errs = grid.validate_candidate(cand, "2026-12-27", articles)
        assert any("generic media word" in e for e in errs), f"{banned} should be rejected"
