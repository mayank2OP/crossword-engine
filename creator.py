"""Creator agent: turns one day's cached news + strategy.json into a valid 9x9 crossword.

Usage:
    python creator.py 2026-12-20 --puzzle-id draft-1
"""

import argparse
import json
from pathlib import Path
from typing import Dict, List, Optional

import config
import grid
import llm
import news


def load_strategy(path: Path = config.STRATEGY_PATH) -> dict:
    """Load the active strategy.json (falling back to strategies/baseline.json)."""
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    baseline = config.STRATEGIES_DIR / "baseline.json"
    return json.loads(baseline.read_text(encoding="utf-8"))


def _select_articles(articles: List[dict], per_topic: int = 6) -> List[dict]:
    """Pick up to `per_topic` articles per topic so the prompt stays compact and balanced."""
    selected: List[dict] = []
    counts: Dict[str, int] = {t: 0 for t in config.TOPICS}
    for art in articles:
        topic = art.get("topic", "other")
        if counts.get(topic, 0) < per_topic:
            selected.append(art)
            counts[topic] = counts.get(topic, 0) + 1
    return selected


def _format_articles_for_prompt(articles: List[dict], max_body_chars: int = 900) -> str:
    blocks = []
    for i, a in enumerate(articles, 1):
        body = a.get("body_text", "")[:max_body_chars]
        blocks.append(
            f"[{i}] TOPIC: {a['topic']}\n"
            f"TITLE: {a['title']}\n"
            f"URL: {a['url']}\n"
            f"PUBLISHED: {a['published_date']}\n"
            f"BODY: {body}\n"
        )
    return "\n".join(blocks)


def _build_creator_prompt(
    news_date: str,
    articles: List[dict],
    strategy: dict,
    count: int = 24,
    extra_note: str = "",
) -> str:
    lessons = strategy.get("lessons_learned") or []
    lessons_text = "\n".join(f"- {l}" for l in lessons) if lessons else "- None yet."

    raw_targets = strategy.get("topic_targets", {})
    targets = {t: raw_targets.get(t, 0) for t in config.FETCHED_TOPICS}
    sourcing = strategy.get("sourcing", "mixed")
    difficulty = strategy.get("answer_difficulty") or strategy.get("answer_obviousness", "medium")
    specificity = strategy.get("clue_specificity", "medium")
    clue_style = strategy.get("clue_style", "")

    articles_text = _format_articles_for_prompt(articles)
    return f"""Create candidate crossword answers and clues from these news articles published on {news_date}.

CURRENT STRATEGY (follow closely):
- Target topic mix for the final 8-word puzzle: {json.dumps(targets)}
- Sourcing preference: {sourcing} ("headline" = answer appears in the article title, "body" = answer is from article body text rather than the headline, "mixed" = blend both)
- Answer difficulty: {difficulty} ("easy", "medium", or "hard")
- Clue specificity: {specificity} ("vague", "medium", or "specific")
- Clue style: {clue_style}
- Lessons learned so far:
{lessons_text}
{extra_note}
HARD RULES for every candidate:
1. Return exactly {count} candidates as a JSON object: {{"candidates": [...]}}.
2. Each candidate must have keys: "answer", "clue", "topic", "source_url".
3. "answer": single word, UPPERCASE A-Z ONLY, length 3 to 9 letters. Vary the lengths (mostly 4 to 7 letters) and favour words rich in common letters (E, A, R, T, O, I, N, S, L) so 8 words can interlock cleanly in a 9x9 grid.
4. "answer" MUST appear verbatim as a whole word (case-insensitive) inside the chosen article's title or body text shown below.
5. "topic": must match the chosen article's TOPIC exactly.
6. "source_url": copy the exact URL of the chosen article.
7. "clue": concise, factual, grounded in that article. MUST NOT contain the answer letters consecutively (even ignoring spaces/punctuation).
8. Every answer must be unique. Do NOT use generic media words ({", ".join(sorted(config.BANNED_GENERIC_ANSWERS))}). Include candidates across all topics roughly matching the target mix (with plenty of spares so 8 words can interconnect).

ARTICLES:
{articles_text}
"""


def _validate_pool(raw_candidates: List[dict], news_date: str, articles_by_url: Dict[str, dict]) -> List[dict]:
    """Validate LLM-proposed candidates and attach normalized source metadata."""
    valid: List[dict] = []
    seen_answers = set()
    dropped = 0

    for item in raw_candidates:
        if not isinstance(item, dict):
            dropped += 1
            continue
        ans = str(item.get("answer", "")).strip().upper()
        url = str(item.get("source_url", "")).strip()
        art = articles_by_url.get(url)
        if not art or ans in seen_answers:
            dropped += 1
            continue

        cand = {
            "answer": ans,
            "clue": str(item.get("clue", "")).strip(),
            "topic": art["topic"],
            "source": {
                "title": art["title"],
                "url": art["url"],
                "published_date": art["published_date"],
            },
        }
        errs = grid.validate_candidate(cand, news_date, articles_by_url)
        if errs:
            dropped += 1
            continue
        seen_answers.add(ans)
        valid.append(cand)

    print(f"  [creator] candidates: {len(valid)} valid, {dropped} dropped")
    return valid


def _prioritize_by_strategy(candidates: List[dict], strategy: dict) -> List[dict]:
    """Order candidates gently toward the strategy's topic targets before backtracking."""
    targets = strategy.get("topic_targets", {})
    by_topic: Dict[str, List[dict]] = {t: [] for t in config.TOPICS}
    for c in candidates:
        by_topic.setdefault(c["topic"], []).append(c)

    # Interleave proportionally so backtracking sees target topics first
    prioritized: List[dict] = []
    while any(by_topic.values()):
        for topic in sorted(config.TOPICS, key=lambda t: targets.get(t, 0), reverse=True):
            if by_topic.get(topic):
                prioritized.append(by_topic[topic].pop(0))
    return prioritized


def create_puzzle(
    news_date: str,
    puzzle_id: str,
    articles: List[dict],
    strategy: dict,
    llm_call=None,
) -> dict:
    """Create and validate one 9x9 crossword puzzle for `news_date` using `strategy`.

    Never pre-tests on the player and never regenerates based on player results.
    """
    call_json = llm_call or llm.generate_json
    selected = _select_articles(articles, per_topic=6)
    articles_by_url = {a["url"]: a for a in articles}

    valid_pool: List[dict] = []
    seen_answers = set()
    extra_note = ""
    max_batches = 6

    for attempt in range(1, max_batches + 1):
        prompt = _build_creator_prompt(
            news_date=news_date,
            articles=selected,
            strategy=strategy,
            count=24,
            extra_note=extra_note,
        )
        data = call_json(
            prompt,
            system_instruction="You are a crossword puzzle creator. Return strictly valid JSON.",
            temperature=0.5 if attempt == 1 else min(0.9, 0.5 + 0.08 * attempt),
        )
        raw_list = data.get("candidates", []) if isinstance(data, dict) else []
        new_valid = _validate_pool(raw_list, news_date, articles_by_url)

        added_new = 0
        for c in new_valid:
            if c["answer"] not in seen_answers:
                seen_answers.add(c["answer"])
                valid_pool.append(c)
                added_new += 1

        print(f"  [creator] batch {attempt}/{max_batches}: +{added_new} new valid (pool={len(valid_pool)})", flush=True)

        ordered = _prioritize_by_strategy(valid_pool, strategy)
        result = grid.build_grid(ordered, target_count=config.WORD_COUNT, time_limit=15.0)
        if result is not None:
            grid_rows, numbered_words = result
            puzzle = {
                "puzzle_id": puzzle_id,
                "news_date": news_date,
                "grid": grid_rows,
                "words": numbered_words,
                "plays": [],
            }
            errs = grid.validate_puzzle_structure(puzzle)
            if errs:
                raise RuntimeError(f"Generated puzzle failed structural validation: {errs}")
            print(f"  [creator] assembled 8-word grid in {attempt} batch(es) (pool={len(valid_pool)})", flush=True)
            return puzzle

        existing = ", ".join(sorted(seen_answers)[:60])
        extra_note = (
            "\nNOTE: The pooled candidates so far still cannot fit 8 connected words into a 9x9 grid. "
            "Propose DIFFERENT words (varied lengths 3-8, mostly 4-6, rich in E, A, R, T, O, I, N, S, L). "
            f"Do NOT repeat any of these already-proposed answers: {existing}\n"
        )

    raise RuntimeError(f"Could not assemble an 8-word connected 9x9 grid for {news_date} after {max_batches} batches (pool={len(valid_pool)}).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Create one crossword puzzle from a day's news.")
    parser.add_argument("news_date", help="Date in YYYY-MM-DD format")
    parser.add_argument("--puzzle-id", default="draft-1", help="Puzzle ID")
    parser.add_argument("--strategy", default=str(config.STRATEGY_PATH), help="Path to strategy JSON")
    parser.add_argument("--out", default="", help="Output JSON path")
    args = parser.parse_args()

    articles = news.fetch_news(args.news_date)
    strategy = load_strategy(Path(args.strategy))
    puzzle = create_puzzle(args.news_date, args.puzzle_id, articles, strategy)

    out_path = Path(args.out) if args.out else config.RUNS_DIR / f"{args.puzzle_id}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(puzzle, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Created {out_path} ({len(puzzle['words'])} words)")
    for row in puzzle["grid"]:
        print(" ", row)
    for w in puzzle["words"]:
        print(f"  {w['id']:>3} ({w['topic']:<15}) {w['answer']:<9} - {w['clue']}")


if __name__ == "__main__":
    main()
