"""Blind persona player agent for the crossword engine.

Rules enforced in code:
- Each persona runs with no shared history and never receives answers.
- Full article body text is shown ONLY for the persona's allowed topics;
  all other topics appear as headline only.
- The persona chooses which unattempted clue to try next (one attempt per word).
- Correct guesses fill crossing letters into the visible board and reset the miss streak.
- Blank or wrong guesses increment the miss streak; code stops at the persona's give-up limit.
"""

import json
import re
from typing import Dict, List, Optional, Tuple

import config
import llm


def build_allowed_news_context(persona: str, articles: List[dict], max_body_chars: int = 900) -> str:
    """Format the news text `persona` is allowed to read.

    Full text for topics in PERSONA_FULL_TEXT_TOPICS[persona]; headline only for everything else.
    """
    full_topics = config.PERSONA_FULL_TEXT_TOPICS[persona]
    full_lines: List[str] = []
    headline_lines: List[str] = []

    for art in articles:
        title = art.get("title", "").strip()
        if not title:
            continue
        topic = art.get("topic", "other")
        if topic in full_topics:
            body = art.get("body_text", "").strip()[:max_body_chars]
            full_lines.append(f"- [{topic}] {title}\n  {body}")
        else:
            headline_lines.append(f"- {title}")

    parts = []
    if full_lines:
        parts.append("FULL ARTICLES YOU READ:\n" + "\n".join(full_lines))
    if headline_lines:
        parts.append("OTHER HEADLINES YOU SAW (headlines only):\n" + "\n".join(headline_lines))
    return "\n\n".join(parts)


def _word_cells(word: dict) -> List[Tuple[int, int]]:
    """Return the 0-indexed (row, col) coordinates covered by a word entry."""
    r0 = word["row"] - 1
    c0 = word["col"] - 1
    dr, dc = (0, 1) if word["direction"] == "across" else (1, 0)
    length = len(word["answer"])
    return [(r0 + dr * i, c0 + dc * i) for i in range(length)]


def _visible_pattern(word: dict, board: List[List[str]]) -> str:
    """Return pattern like '_R___E_' using ONLY already-solved crossing letters on `board`."""
    return "".join(board[r][c] for r, c in _word_cells(word))


def _fill_board(word: dict, board: List[List[str]]) -> None:
    """Fill a correctly solved word's letters onto `board`."""
    for (r, c), ch in zip(_word_cells(word), word["answer"]):
        board[r][c] = ch


def build_turn_prompt(
    persona: str,
    allowed_news_text: str,
    remaining_clues: List[dict],
) -> str:
    """Build one stateless prompt for a single guess turn.

    `remaining_clues` contains ONLY: id, direction, clue, length, pattern.
    """
    clues_block = "\n".join(
        f"- {c['id']} ({c['direction']}, {c['length']} letters, pattern {c['pattern']}): {c['clue']}"
        for c in remaining_clues
    )
    return f"""You are playing a 9x9 news crossword as the persona "{persona}".
Pick ONE unattempted clue to try next and submit your best single-word guess (A-Z only).
If you are not sure, you may submit a blank guess "". You only get one attempt per word.

{allowed_news_text}

REMAINING CLUES (underscore '_' means unknown letter; shown letters are confirmed crossings):
{clues_block}

Return strictly valid JSON:
{{"word": "<clue id from the list above>", "guess": "<UPPERCASE A-Z WORD or empty string>"}}
"""


def _normalize_guess(raw_guess: object) -> str:
    if raw_guess is None:
        return ""
    cleaned = re.sub(r"[^A-Za-z]", "", str(raw_guess)).upper()
    return cleaned


def play_persona(
    persona: str,
    puzzle: dict,
    articles: List[dict],
    llm_call=None,
) -> dict:
    """Play `puzzle` once as `persona` with strict answer and reading-text isolation."""
    if persona not in config.PERSONA_LIMITS:
        raise ValueError(f"Unknown persona: {persona!r}")

    call_json = llm_call or llm.generate_json
    limit = config.PERSONA_LIMITS[persona]
    allowed_news_text = build_allowed_news_context(persona, articles)

    # Answer key and board stay strictly inside this game-engine loop.
    words_by_id: Dict[str, dict] = {w["id"]: w for w in puzzle["words"]}
    unattempted: List[str] = [w["id"] for w in puzzle["words"]]
    board: List[List[str]] = [["_" for _ in range(config.GRID_SIZE)] for _ in range(config.GRID_SIZE)]

    attempts: List[dict] = []
    solved = set()
    streak = 0

    while unattempted and streak < limit:
        remaining_clues = [
            {
                "id": wid,
                "direction": words_by_id[wid]["direction"],
                "clue": words_by_id[wid]["clue"],
                "length": len(words_by_id[wid]["answer"]),
                "pattern": _visible_pattern(words_by_id[wid], board),
            }
            for wid in unattempted
        ]

        prompt = build_turn_prompt(persona, allowed_news_text, remaining_clues)
        resp = call_json(
            prompt,
            system_instruction=(
                f"You are {persona} solving a crossword. Use only the text given in the prompt "
                "and your general reasoning. Return strictly valid JSON."
            ),
            temperature=0.2,
        )

        chosen_id = str(resp.get("word", "")).strip().upper() if isinstance(resp, dict) else ""
        if chosen_id not in unattempted:
            chosen_id = unattempted[0]

        guess = _normalize_guess(resp.get("guess", "")) if isinstance(resp, dict) else ""

        attempts.append({"word": chosen_id, "guess": guess})
        unattempted.remove(chosen_id)

        if guess == words_by_id[chosen_id]["answer"]:
            solved.add(chosen_id)
            _fill_board(words_by_id[chosen_id], board)
            streak = 0
            status = "CORRECT"
        else:
            streak += 1
            status = "MISS"

        print(
            f"    [{persona}] {len(attempts)}/{len(words_by_id)} "
            f"{chosen_id} -> {guess or '(blank)'} | {status} (streak={streak}/{limit})",
            flush=True,
        )

    return {
        "persona": persona,
        "model": config.GEMINI_MODEL,
        "attempts": attempts,
        "gave_up": streak >= limit,
        "words_solved": len(solved),
    }


def play_all_personas(
    puzzle: dict,
    articles: List[dict],
    llm_call=None,
) -> List[dict]:
    """Play `puzzle` independently as all three personas."""
    return [
        play_persona(persona, puzzle, articles, llm_call=llm_call)
        for persona in config.PERSONA_LIMITS
    ]
