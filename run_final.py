"""Freeze the final strategy and generate the 3 unseen final crossword puzzles.

Usage:
    python run_final.py
    python run_final.py --strategy strategies/v005.json
"""

import argparse
import json
from pathlib import Path

import check_puzzle
import config
import creator
import llm
import news
import player


def run_final(strategy_path: Path) -> None:
    # Check Gemini BEFORE spending any World News API points
    llm.check_gemini_connection()

    config.FINAL_DIR.mkdir(parents=True, exist_ok=True)
    config.STRATEGIES_DIR.mkdir(parents=True, exist_ok=True)

    strategy = json.loads(strategy_path.read_text(encoding="utf-8"))
    frozen_path = config.STRATEGIES_DIR / "final_frozen.json"
    frozen_path.write_text(json.dumps(strategy, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Frozen strategy v{strategy.get('version', 0)} -> {frozen_path}")

    outputs = []
    for idx, news_date in enumerate(config.FINAL_DATES, 1):
        puzzle_id = f"final-{idx}"
        out_path = config.FINAL_DIR / f"{puzzle_id}.json"

        if out_path.exists():
            print(f"[{puzzle_id} | {news_date}] Already exists; skipping.")
            outputs.append(out_path)
            continue

        print(f"\n=== {puzzle_id} | {news_date} ===")
        articles = news.fetch_news(news_date)
        print(f"  News pool: {len(articles)} articles {news.summarize_articles(articles)}")

        puzzle = creator.create_puzzle(news_date, puzzle_id, articles, strategy)
        puzzle["plays"] = player.play_all_personas(puzzle, articles)

        errs = check_puzzle.check(puzzle)
        if errs:
            raise RuntimeError(f"{puzzle_id} failed check_puzzle.py: {errs}")

        out_path.write_text(json.dumps(puzzle, indent=2, ensure_ascii=False), encoding="utf-8")
        solved_summary = ", ".join(f"{p['persona']}={p['words_solved']}/8" for p in puzzle["plays"])
        print(f"  PASS check_puzzle.py | {solved_summary} -> {out_path}")
        outputs.append(out_path)

    print("\nFinal puzzles ready:")
    for p in outputs:
        print(f"  - {p}")
    print("\nVerify with:")
    joined = " ".join(str(p) for p in outputs)
    print(f"  python check_puzzle.py {joined}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the frozen final strategy on 3 unseen days.")
    parser.add_argument("--strategy", default=str(config.STRATEGY_PATH), help="Path to final strategy JSON.")
    args = parser.parse_args()
    run_final(Path(args.strategy))


if __name__ == "__main__":
    main()
