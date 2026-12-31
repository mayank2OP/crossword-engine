"""Reflection step: compute play stats in code, ask Gemini for one hypothesis,
and apply a small bounded edit to strategy.json.
"""

import copy
import json
import re
from pathlib import Path
from typing import Dict, List, Tuple

import config
import llm


SOURCING_OPTIONS = ("headline", "mixed", "body")
DIFFICULTY_OPTIONS = ("easy", "medium", "hard")
SPECIFICITY_OPTIONS = ("vague", "medium", "specific")


def _in_headline(word: dict) -> bool:
    title = word.get("source", {}).get("title", "")
    ans = word.get("answer", "")
    if not title or not ans:
        return False
    return re.search(rf"(?<![A-Za-z]){re.escape(ans)}(?![A-Za-z])", title, flags=re.IGNORECASE) is not None


def compute_stats(puzzle: dict) -> dict:
    """Compute per-persona and per-word stats strictly in plain code."""
    words_by_id = {w["id"]: w for w in puzzle["words"]}
    persona_stats: List[dict] = []

    word_outcomes: Dict[str, dict] = {
        wid: {
            "id": wid,
            "topic": w["topic"],
            "answer_length": len(w["answer"]),
            "in_headline": _in_headline(w),
            "solved_by": [],
            "missed_by": [],
            "not_attempted_by": [],
        }
        for wid, w in words_by_id.items()
    }

    for play in puzzle["plays"]:
        who = play["persona"]
        solved = play["words_solved"]
        hit_target = config.TARGET_SOLVED_MIN <= solved <= config.TARGET_SOLVED_MAX
        if solved < config.TARGET_SOLVED_MIN:
            delta = solved - config.TARGET_SOLVED_MIN  # negative = too hard
        elif solved > config.TARGET_SOLVED_MAX:
            delta = solved - config.TARGET_SOLVED_MAX  # positive = too easy
        else:
            delta = 0

        persona_stats.append(
            {
                "persona": who,
                "words_solved": solved,
                "gave_up": play["gave_up"],
                "attempts": len(play["attempts"]),
                "hit_target_5_to_6": hit_target,
                "delta_from_target": delta,
            }
        )

        attempted = set()
        for att in play["attempts"]:
            wid = att["word"]
            if wid not in words_by_id:
                continue
            attempted.add(wid)
            if att["guess"] == words_by_id[wid]["answer"]:
                word_outcomes[wid]["solved_by"].append(who)
            else:
                word_outcomes[wid]["missed_by"].append(who)

        for wid in words_by_id:
            if wid not in attempted:
                word_outcomes[wid]["not_attempted_by"].append(who)

    hits = sum(1 for p in persona_stats if p["hit_target_5_to_6"])
    return {
        "puzzle_id": puzzle["puzzle_id"],
        "news_date": puzzle["news_date"],
        "target_range": [config.TARGET_SOLVED_MIN, config.TARGET_SOLVED_MAX],
        "personas_in_target": hits,
        "persona_stats": persona_stats,
        "word_stats": list(word_outcomes.values()),
    }


def _normalize_topic_targets(old_targets: Dict[str, int], proposed: Dict[str, int]) -> Dict[str, int]:
    """Clamp each fetched topic target to ±1, lock unfetched topics at 0, and sum to WORD_COUNT."""
    active = config.FETCHED_TOPICS
    updated: Dict[str, int] = {t: 0 for t in config.TOPICS}
    for t in active:
        prev = int(old_targets.get(t, 2))
        raw = int(proposed.get(t, prev))
        clamped = max(0, min(prev + 1, max(prev - 1, raw)))
        updated[t] = clamped

    # Rebalance softly across fetched topics only so total equals WORD_COUNT (8)
    total = sum(updated[t] for t in active)
    order = sorted(active, key=lambda t: updated[t], reverse=(total > config.WORD_COUNT))
    idx = 0
    while total != config.WORD_COUNT and idx < 20:
        t = order[idx % len(order)]
        if total > config.WORD_COUNT and updated[t] > 0:
            updated[t] -= 1
            total -= 1
        elif total < config.WORD_COUNT:
            updated[t] += 1
            total += 1
        idx += 1
    return updated


def apply_bounded_change(current: dict, proposal: dict) -> Tuple[dict, List[str]]:
    """Apply a small, code-bounded update from the reflection LLM to `current`."""
    nxt = copy.deepcopy(current)
    changes: List[str] = []

    new_targets = proposal.get("topic_targets")
    if isinstance(new_targets, dict):
        bounded = _normalize_topic_targets(current.get("topic_targets", {}), new_targets)
        if bounded != current.get("topic_targets"):
            changes.append(f"topic_targets: {current.get('topic_targets')} -> {bounded}")
            nxt["topic_targets"] = bounded

    # Migrate legacy key name cleanly when evolving an older strategy file
    if "answer_obviousness" in nxt and "answer_difficulty" not in nxt:
        nxt["answer_difficulty"] = nxt.pop("answer_obviousness")

    for field, allowed in (
        ("sourcing", SOURCING_OPTIONS),
        ("answer_difficulty", DIFFICULTY_OPTIONS),
        ("clue_specificity", SPECIFICITY_OPTIONS),
    ):
        val = proposal.get(field)
        if isinstance(val, str) and val in allowed and val != nxt.get(field):
            changes.append(f"{field}: {nxt.get(field)} -> {val}")
            nxt[field] = val

    style = proposal.get("clue_style")
    if isinstance(style, str) and style.strip() and style.strip() != current.get("clue_style"):
        cleaned = style.strip()[:260]
        changes.append(f"clue_style updated")
        nxt["clue_style"] = cleaned

    lesson = str(proposal.get("lesson", "")).strip()
    if lesson:
        lessons = list(current.get("lessons_learned") or [])
        lessons.append(lesson[:200])
        nxt["lessons_learned"] = lessons[-8:]
        changes.append(f"lesson added: {lesson[:120]}")

    nxt["version"] = int(current.get("version", 0)) + 1
    nxt["last_change"] = "; ".join(changes) if changes else "No strategy parameter changed."
    return nxt, changes


def _build_reflection_prompt(current_strategy: dict, stats: dict) -> str:
    return f"""You are reviewing one round of a crossword game to improve the creator's strategy.

GOAL: Each of the 3 personas should solve 5 or 6 out of 8 words.
- Fewer than 5 is too hard.
- More than 6 is too easy.
Remember how the personas read the news:
- sports_fan: full articles on sports, headlines only on everything else (gives up after 3 misses in a row)
- entertainment_fan: full articles on entertainment, headlines only on everything else (gives up after 4 misses in a row)
- current_affairs_fan: full articles on current_affairs, headlines only on everything else (gives up after 6 misses in a row)

CURRENT STRATEGY:
{json.dumps(current_strategy, indent=2)}

THIS ROUND'S STATS (computed in code from the actual plays):
{json.dumps(stats, indent=2)}

TASK:
1. State ONE clear, evidence-based hypothesis explaining what helped or hurt personas relative to the 5-6 target.
2. Propose a SMALL, bounded update (do NOT rewrite everything at once).
   - topic_targets: integers summing to 8 across fetched topics only ({", ".join(config.FETCHED_TOPICS)}); each may shift by at most ±1
   - sourcing: one of "headline", "mixed", "body"
   - answer_difficulty: one of "easy", "medium", "hard"
   - clue_specificity: one of "vague", "medium", "specific"
   - clue_style: optional short instruction (<= 260 chars)
   - lesson: one concise sentence to remember in future rounds

Return strictly valid JSON:
{{
  "hypothesis": "<one sentence hypothesis>",
  "topic_targets": {{"sports": ..., "entertainment": ..., "current_affairs": ...}},
  "sourcing": "...",
  "answer_difficulty": "...",
  "clue_specificity": "...",
  "clue_style": "...",
  "lesson": "<one concise sentence>"
}}
"""


def reflect_and_update(
    puzzle: dict,
    current_strategy: dict,
    llm_call=None,
) -> Tuple[dict, dict]:
    """Run one reflection step. Returns `(new_strategy, reflection_record)`."""
    call_json = llm_call or llm.generate_json
    stats = compute_stats(puzzle)
    prompt = _build_reflection_prompt(current_strategy, stats)

    proposal = call_json(
        prompt,
        system_instruction="You analyze game stats and propose one small, grounded strategy edit. Return JSON only.",
        temperature=0.3,
    )
    if not isinstance(proposal, dict):
        proposal = {}

    new_strategy, changes = apply_bounded_change(current_strategy, proposal)
    record = {
        "puzzle_id": puzzle["puzzle_id"],
        "news_date": puzzle["news_date"],
        "from_version": current_strategy.get("version", 0),
        "to_version": new_strategy["version"],
        "stats": stats,
        "hypothesis": str(proposal.get("hypothesis", "")).strip(),
        "changes": changes,
    }
    return new_strategy, record


def save_strategy_version(strategy: dict) -> Path:
    """Save `strategy` as strategies/vNNN.json and update active strategy.json."""
    config.STRATEGIES_DIR.mkdir(parents=True, exist_ok=True)
    version = int(strategy.get("version", 0))
    version_path = config.STRATEGIES_DIR / f"v{version:03d}.json"
    text = json.dumps(strategy, indent=2, ensure_ascii=False)
    version_path.write_text(text, encoding="utf-8")
    config.STRATEGY_PATH.write_text(text, encoding="utf-8")
    return version_path
