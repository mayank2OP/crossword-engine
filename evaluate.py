"""Evaluate baseline vs final strategy on the 3 held-out evaluation days.

Usage:
    python evaluate.py
    python evaluate.py --plays 3 --final strategies/v005.json
"""

import argparse
import json
import statistics
from pathlib import Path
from typing import Dict, List

import check_puzzle
import config
import creator
import llm
import news
import player


def _summarize_label(records: List[dict]) -> dict:
    """Compute mean, spread (min-max, stdev), hit rate (5-6), and gave-up count per persona."""
    by_persona: Dict[str, List[dict]] = {p: [] for p in config.PERSONA_LIMITS}
    for rec in records:
        for play in rec["plays"]:
            by_persona[play["persona"]].append(play)

    persona_summary = {}
    all_solved: List[int] = []
    all_hits = 0
    all_total = 0

    for persona, plays in by_persona.items():
        solved = [p["words_solved"] for p in plays]
        hits = sum(1 for s in solved if config.TARGET_SOLVED_MIN <= s <= config.TARGET_SOLVED_MAX)
        gave_ups = sum(1 for p in plays if p["gave_up"])
        all_solved.extend(solved)
        all_hits += hits
        all_total += len(solved)

        persona_summary[persona] = {
            "n_plays": len(solved),
            "mean_solved": round(statistics.mean(solved), 2) if solved else 0.0,
            "stdev_solved": round(statistics.pstdev(solved), 2) if len(solved) > 1 else 0.0,
            "min_solved": min(solved) if solved else 0,
            "max_solved": max(solved) if solved else 0,
            "hit_5_to_6_count": hits,
            "hit_5_to_6_rate": round(hits / len(solved), 3) if solved else 0.0,
            "gave_up_count": gave_ups,
        }

    return {
        "overall": {
            "n_persona_plays": all_total,
            "mean_solved": round(statistics.mean(all_solved), 2) if all_solved else 0.0,
            "stdev_solved": round(statistics.pstdev(all_solved), 2) if len(all_solved) > 1 else 0.0,
            "min_solved": min(all_solved) if all_solved else 0,
            "max_solved": max(all_solved) if all_solved else 0,
            "hit_5_to_6_count": all_hits,
            "hit_5_to_6_rate": round(all_hits / all_total, 3) if all_total else 0.0,
        },
        "by_persona": persona_summary,
    }


def _write_report(summary: dict, plays_per_day: int, dates: List[str], out_path: Path) -> None:
    base = summary["baseline"]
    final = summary["final"]
    delta_rate = round((final["overall"]["hit_5_to_6_rate"] - base["overall"]["hit_5_to_6_rate"]) * 100, 1)

    if delta_rate > 0:
        verdict = f"Improved: overall 5–6 hit rate changed by +{delta_rate} percentage points."
    elif delta_rate < 0:
        verdict = f"Did not improve: overall 5–6 hit rate changed by {delta_rate} percentage points."
    else:
        verdict = "No change in overall 5–6 hit rate (0.0 percentage points)."

    lines = [
        "# Evaluation Report (Baseline vs Final Strategy)",
        "",
        f"- Eval dates: {', '.join(dates)}",
        f"- Plays per day per strategy: {plays_per_day}",
        f"- **Honest verdict:** {verdict}",
        "",
        "## Overall",
        "",
        "| Strategy | Persona-plays | Mean solved | Spread (min–max, sd) | In 5–6 target |",
        "|---|---|---|---|---|",
    ]
    for label, s in (("baseline", base), ("final", final)):
        o = s["overall"]
        lines.append(
            f"| {label} | {o['n_persona_plays']} | {o['mean_solved']:.2f} | "
            f"{o['min_solved']}–{o['max_solved']} (sd {o['stdev_solved']:.2f}) | "
            f"{o['hit_5_to_6_count']}/{o['n_persona_plays']} ({o['hit_5_to_6_rate']*100:.1f}%) |"
        )

    lines.extend([
        "",
        "## By Persona",
        "",
        "| Strategy | Persona | Plays | Mean solved | Spread (min–max, sd) | In 5–6 target | Gave up |",
        "|---|---|---|---|---|---|---|",
    ])
    for label, s in (("baseline", base), ("final", final)):
        for persona in config.PERSONA_LIMITS:
            p = s["by_persona"][persona]
            lines.append(
                f"| {label} | {persona} | {p['n_plays']} | {p['mean_solved']:.2f} | "
                f"{p['min_solved']}–{p['max_solved']} (sd {p['stdev_solved']:.2f}) | "
                f"{p['hit_5_to_6_count']}/{p['n_plays']} ({p['hit_5_to_6_rate']*100:.1f}%) | "
                f"{p['gave_up_count']} |"
            )

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_evaluation(final_strategy_path: Path, plays_per_day: int = 3) -> dict:
    # Check Gemini BEFORE spending any World News API points
    llm.check_gemini_connection()

    config.EVAL_DIR.mkdir(parents=True, exist_ok=True)
    strategies = {
        "baseline": json.loads((config.STRATEGIES_DIR / "baseline.json").read_text(encoding="utf-8")),
        "final": json.loads(final_strategy_path.read_text(encoding="utf-8")),
    }

    all_records: Dict[str, List[dict]] = {"baseline": [], "final": []}

    # Loop by date first so each date's news is fetched ONCE and reused in memory for both strategies.
    for news_date in config.EVAL_DATES:
        articles = news.fetch_news(news_date)
        for label, strategy in strategies.items():
            puzzle_path = config.EVAL_DIR / f"{label}_{news_date}_puzzle.json"
            plays_path = config.EVAL_DIR / f"{label}_{news_date}_plays.json"

            if puzzle_path.exists():
                puzzle = json.loads(puzzle_path.read_text(encoding="utf-8"))
                print(f"[eval {label} | {news_date}] Reusing cached puzzle.")
            else:
                print(f"[eval {label} | {news_date}] Creating puzzle with strategy v{strategy.get('version', 0)}...")
                puzzle = creator.create_puzzle(news_date, f"eval-{label}-{news_date}", articles, strategy)
                puzzle_path.write_text(json.dumps(puzzle, indent=2, ensure_ascii=False), encoding="utf-8")

            saved_plays: List[dict] = []
            if plays_path.exists():
                saved_plays = json.loads(plays_path.read_text(encoding="utf-8"))

            while len(saved_plays) < plays_per_day:
                run_idx = len(saved_plays) + 1
                print(f"  Play {run_idx}/{plays_per_day}...")
                play_set = player.play_all_personas(puzzle, articles)
                check_copy = dict(puzzle)
                check_copy["plays"] = play_set
                errs = check_puzzle.check(check_copy)
                if errs:
                    raise RuntimeError(f"Eval play failed check_puzzle.py ({label} {news_date} #{run_idx}): {errs}")
                saved_plays.append({"run": run_idx, "plays": play_set})
                plays_path.write_text(json.dumps(saved_plays, indent=2, ensure_ascii=False), encoding="utf-8")

            all_records[label].extend(saved_plays[:plays_per_day])

    summary = {
        "dates": config.EVAL_DATES,
        "plays_per_day": plays_per_day,
        "baseline": _summarize_label(all_records["baseline"]),
        "final": _summarize_label(all_records["final"]),
    }

    (config.EVAL_DIR / "eval_results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    report_path = config.EVAL_DIR / "eval_report.md"
    _write_report(summary, plays_per_day, config.EVAL_DATES, report_path)
    print(f"\nEvaluation complete -> {report_path}")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate baseline vs final strategy on held-out eval days.")
    parser.add_argument("--final", default=str(config.STRATEGY_PATH), help="Path to final frozen strategy JSON.")
    parser.add_argument("--plays", type=int, default=3, help="Number of plays per eval day per strategy.")
    args = parser.parse_args()
    run_evaluation(Path(args.final), plays_per_day=args.plays)


if __name__ == "__main__":
    main()
