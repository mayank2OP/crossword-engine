"""Run the 5-round learning loop end-to-end with a single command.

Usage:
    python run_loop.py
    python run_loop.py --fresh   # wipe prior training round outputs and start from baseline
"""

import argparse
import json
import re
from pathlib import Path
from typing import List

import check_puzzle
import config
import creator
import llm
import news
import player
import reflect


def audit_player_prompts(puzzle: dict, articles: List[dict]) -> None:
    """Verify no answers leak into clues and no forbidden off-topic body text reaches any persona."""
    remaining_clues = [
        {
            "id": w["id"],
            "direction": w["direction"],
            "clue": w["clue"],
            "length": len(w["answer"]),
            "pattern": "_" * len(w["answer"]),
        }
        for w in puzzle["words"]
    ]
    failures: List[str] = []

    for persona in config.PERSONA_LIMITS:
        allowed_news = player.build_allowed_news_context(persona, articles)
        prompt = player.build_turn_prompt(persona, allowed_news, remaining_clues)
        clue_section = prompt.split("REMAINING CLUES", 1)[1] if "REMAINING CLUES" in prompt else prompt
        normalized_clues = re.sub(r"[^a-z]", "", clue_section.lower())

        answer_leaks = [
            w["answer"]
            for w in puzzle["words"]
            if w["answer"].lower() in normalized_clues
        ]

        allowed_topics = config.PERSONA_FULL_TEXT_TOPICS[persona]
        allowed_corpus = " ".join(
            f"{a.get('title', '')} {a.get('body_text', '')}"
            for a in articles
            if a.get("topic") in allowed_topics
        )
        body_leaks: List[str] = []
        for art in articles:
            if art.get("topic") in allowed_topics:
                continue
            body = art.get("body_text", "")
            title_low = art.get("title", "").lower()
            for start in range(200, max(201, len(body) - 80), 120):
                snippet = body[start : start + 60].strip()
                if (
                    len(snippet) >= 40
                    and snippet.lower() not in title_low
                    and snippet not in allowed_corpus
                ):
                    if snippet in prompt:
                        body_leaks.append(f"{art.get('topic')}:{snippet[:30]}")
                    break

        if answer_leaks or body_leaks:
            failures.append(
                f"{persona}: answer_leaks={answer_leaks}, forbidden_body_leaks={body_leaks[:3]}"
            )
        else:
            print(f"  [audit] {persona}: PASS (answer_leaks=0, forbidden_body_leaks=0)")

    if failures:
        raise RuntimeError(
            "Player prompt leak audit FAILED before calling the player: " + "; ".join(failures)
        )


def _write_improvement_log(records: List[dict], path: Path = None) -> None:
    """Write runs/improvement_log.md with one entry per round."""
    if path is None:
        path = config.IMPROVEMENT_LOG_PATH
    lines = [
        "# Improvement Log",
        "",
        "Target: each persona solves **5 or 6** out of 8 words.",
        "",
        "| Round | Date | Strategy | sports_fan | entertainment_fan | current_affairs_fan | In target (of 3) | Hypothesis & change |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for i, rec in enumerate(records, 1):
        ps = {p["persona"]: p for p in rec["stats"]["persona_stats"]}

        def fmt(name: str) -> str:
            p = ps[name]
            flag = " (gave up)" if p["gave_up"] else ""
            mark = "OK" if p["hit_target_5_to_6"] else "miss"
            return f"{p['words_solved']}/8 [{mark}]{flag}"

        change_summary = "; ".join(rec["changes"]) if rec["changes"] else "none"
        hyp = rec["hypothesis"].replace("|", "/")
        change_summary = change_summary.replace("|", "/")
        lines.append(
            f"| {i} | {rec['news_date']} | v{rec['from_version']} -> v{rec['to_version']} | "
            f"{fmt('sports_fan')} | {fmt('entertainment_fan')} | {fmt('current_affairs_fan')} | "
            f"{rec['stats']['personas_in_target']}/3 | {hyp} **Change:** {change_summary} |"
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_training_loop(rounds: int = 5, fresh: bool = False) -> None:
    if rounds < 1 or rounds > len(config.TRAIN_DATES):
        raise ValueError(f"--rounds must be between 1 and {len(config.TRAIN_DATES)}")

    config.TRAIN_DIR.mkdir(parents=True, exist_ok=True)
    config.STRATEGIES_DIR.mkdir(parents=True, exist_ok=True)

    # Check Gemini BEFORE spending any World News API points
    llm.check_gemini_connection()

    baseline_path = config.STRATEGIES_DIR / "baseline.json"
    if fresh:
        for p in config.TRAIN_DIR.glob("round_*"):
            p.unlink()
        for p in config.STRATEGIES_DIR.glob("v*.json"):
            p.unlink()

    if fresh or not config.STRATEGY_PATH.exists():
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        reflect.save_strategy_version(baseline)

    records: List[dict] = []
    dates_to_run = config.TRAIN_DATES[:rounds]

    for round_num, news_date in enumerate(dates_to_run, 1):
        puzzle_path = config.TRAIN_DIR / f"round_{round_num}_puzzle.json"
        reflection_path = config.TRAIN_DIR / f"round_{round_num}_reflection.json"
        puzzle_id = f"train-{round_num}"

        if puzzle_path.exists() and reflection_path.exists():
            print(f"[Round {round_num}/{rounds} | {news_date}] Already complete; skipping.")
            records.append(json.loads(reflection_path.read_text(encoding="utf-8")))
            continue

        print(f"\n=== Round {round_num}/{rounds} | {news_date} ===")
        strategy = creator.load_strategy(config.STRATEGY_PATH)
        diff = strategy.get("answer_difficulty") or strategy.get("answer_obviousness", "medium")
        print(f"  Using strategy v{strategy.get('version', 0)}: topics={strategy.get('topic_targets')}, "
              f"sourcing={strategy.get('sourcing')}, difficulty={diff}")

        # Load saved puzzle if already generated (never regenerate a saved puzzle)
        puzzle = None
        if puzzle_path.exists():
            puzzle = json.loads(puzzle_path.read_text(encoding="utf-8"))
            puzzle.setdefault("plays", [])
            print(f"  [resume] loaded saved puzzle ({len(puzzle['plays'])}/3 personas done)")

        done_personas = {p["persona"] for p in puzzle["plays"]} if puzzle else set()
        remaining_personas = [p for p in config.PERSONA_LIMITS if p not in done_personas]

        # Fetch news ONLY if this date still needs puzzle creation or persona plays
        articles = None
        if puzzle is None or remaining_personas:
            articles = news.fetch_news(news_date)
            print(f"  News pool: {len(articles)} articles {news.summarize_articles(articles)}")

        # 2. Create puzzle and save immediately before playing
        if puzzle is None:
            puzzle = creator.create_puzzle(news_date, puzzle_id, articles, strategy)
            puzzle["plays"] = []
            puzzle_path.write_text(json.dumps(puzzle, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"  [save] puzzle saved -> {puzzle_path}")

        # In Round 1, audit real player prompts on the already-fetched articles before any player call
        if round_num == 1 and remaining_personas:
            audit_player_prompts(puzzle, articles)

        # 3. Play each unfinished persona and save immediately after each finishes
        for persona in remaining_personas:
            print(f"  Playing {persona}...")
            play = player.play_persona(persona, puzzle, articles)
            puzzle["plays"].append(play)
            puzzle_path.write_text(json.dumps(puzzle, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"  [save] {persona}={play['words_solved']}/8 (gave_up={play['gave_up']}) saved")

        # 4. Validate with official checker
        errs = check_puzzle.check(puzzle)
        if errs:
            raise RuntimeError(f"Round {round_num} puzzle failed check_puzzle.py: {errs}")

        solved_summary = ", ".join(f"{p['persona']}={p['words_solved']}/8" for p in puzzle["plays"])
        print(f"  Plays: {solved_summary}")

        # 5. Reflect and save next strategy version
        new_strategy, record = reflect.reflect_and_update(puzzle, strategy)
        reflect.save_strategy_version(new_strategy)
        reflection_path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
        records.append(record)

        print(f"  Hypothesis: {record['hypothesis']}")
        print(f"  Changes (v{record['from_version']} -> v{record['to_version']}): {record['changes']}")

        # Update improvement log immediately after each round
        _write_improvement_log(records)

    _write_improvement_log(records)
    print(f"\nDone! Improvement log written to {config.IMPROVEMENT_LOG_PATH}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the crossword learning loop.")
    parser.add_argument("--rounds", type=int, default=5, help="Number of training rounds to run (default: 5).")
    parser.add_argument("--fresh", action="store_true", help="Reset training outputs and start from baseline.")
    args = parser.parse_args()
    run_training_loop(rounds=args.rounds, fresh=args.fresh)


if __name__ == "__main__":
    main()
