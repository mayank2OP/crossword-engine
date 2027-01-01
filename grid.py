"""Pure-code 9x9 crossword grid builder (backtracking), numbering, and validator."""

import re
import time
from datetime import date
from typing import Dict, List, Optional, Tuple

import config


SIZE = config.GRID_SIZE
WORD_COUNT = config.WORD_COUNT


def clue_contains_answer(answer: str, clue: str) -> bool:
    """Exact same leak check used by check_puzzle.py."""
    return answer.lower() in re.sub(r"[^a-z]", "", clue.lower())


def answer_in_article(answer: str, article: dict) -> bool:
    """Check that `answer` appears as a word in the article title or body text."""
    text = f"{article.get('title', '')} {article.get('trail_text', '')} {article.get('body_text', '')}"
    pattern = rf"(?<![A-Za-z]){re.escape(answer)}(?![A-Za-z])"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


def validate_candidate(candidate: dict, news_date: str, articles_by_url: Dict[str, dict]) -> List[str]:
    """Validate a single candidate word before grid assembly."""
    errors: List[str] = []
    answer = candidate.get("answer", "")
    clue = candidate.get("clue", "")
    topic = candidate.get("topic", "")
    source = candidate.get("source") or {}
    url = source.get("url", "")

    if not re.fullmatch(r"[A-Z]+", answer or ""):
        errors.append(f"{answer!r}: answer must be uppercase A-Z only")
    if answer in config.BANNED_GENERIC_ANSWERS:
        errors.append(f"{answer!r}: generic media word excluded from answer candidates")
    if len(answer) < config.MIN_WORD_LEN or len(answer) > SIZE:
        errors.append(f"{answer!r}: answer length must be between {config.MIN_WORD_LEN} and {SIZE}")
    if topic not in config.TOPICS:
        errors.append(f"{answer!r}: unknown topic {topic!r}")
    if not clue.strip():
        errors.append(f"{answer!r}: clue is empty")
    elif answer and clue_contains_answer(answer, clue):
        errors.append(f"{answer!r}: clue contains the answer")
    if not url.startswith("http"):
        errors.append(f"{answer!r}: bad source url {url!r}")
    if source.get("published_date") != news_date:
        errors.append(f"{answer!r}: source published_date != {news_date}")

    article = articles_by_url.get(url)
    if article is None:
        errors.append(f"{answer!r}: source url not found in cached articles for {news_date}")
    elif answer and not answer_in_article(answer, article):
        errors.append(f"{answer!r}: answer not found in source article")

    return errors


def _at(grid: List[List[str]], r: int, c: int) -> str:
    if 0 <= r < SIZE and 0 <= c < SIZE:
        return grid[r][c]
    return "#"


def compute_runs(grid_rows: List[str]) -> Dict[str, Tuple[str, int, int, str]]:
    """Compute crossword numbering from a 9x9 grid (matches check_puzzle.py)."""
    at = lambda r, c: grid_rows[r][c] if 0 <= r < SIZE and 0 <= c < SIZE else "#"
    runs: Dict[str, Tuple[str, int, int, str]] = {}
    n = 0
    for r in range(SIZE):
        for c in range(SIZE):
            if at(r, c) == "#":
                continue
            starts = []
            for direction, dr, dc in (("across", 0, 1), ("down", 1, 0)):
                if at(r - dr, c - dc) == "#" and at(r + dr, c + dc) != "#":
                    word = ""
                    y, x = r, c
                    while at(y, x) != "#":
                        word += at(y, x)
                        y += dr
                        x += dc
                    starts.append((direction, word))
            if starts:
                n += 1
                for direction, word in starts:
                    runs[f"{n}{direction[0].upper()}"] = (direction, r + 1, c + 1, word)
    return runs


def is_connected(grid_rows: List[str]) -> bool:
    """Return True if all letter cells form one 4-connected component."""
    cells = {(r, c) for r in range(SIZE) for c in range(SIZE) if grid_rows[r][c] != "#"}
    if not cells:
        return False
    seen = set()
    todo = [next(iter(cells))]
    while todo:
        r, c = todo.pop()
        if (r, c) in seen or (r, c) not in cells:
            continue
        seen.add((r, c))
        todo.extend([(r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)])
    return seen == cells


def _can_place(
    grid: List[List[str]],
    word: str,
    r: int,
    c: int,
    direction: str,
    require_cross: bool,
) -> bool:
    """Check whether placing `word` at (r, c) keeps all runs valid and connected."""
    dr, dc = (0, 1) if direction == "across" else (1, 0)
    pr, pc = dc, dr  # perpendicular step

    length = len(word)
    end_r = r + dr * (length - 1)
    end_c = c + dc * (length - 1)
    if not (0 <= r < SIZE and 0 <= c < SIZE and 0 <= end_r < SIZE and 0 <= end_c < SIZE):
        return False

    # Must not extend an existing word at either end
    if _at(grid, r - dr, c - dc) != "#" or _at(grid, end_r + dr, end_c + dc) != "#":
        return False

    crosses = 0
    for i, ch in enumerate(word):
        y = r + dr * i
        x = c + dc * i
        cur = grid[y][x]
        if cur == ch:
            crosses += 1
        elif cur == "#":
            # Avoid creating unintended side-by-side words
            if _at(grid, y - pr, x - pc) != "#" or _at(grid, y + pr, x + pc) != "#":
                return False
        else:
            return False

    if require_cross and crosses == 0:
        return False
    return True


def _place(grid: List[List[str]], word: str, r: int, c: int, direction: str) -> List[Tuple[int, int]]:
    """Write `word` onto `grid` and return newly filled coordinates for clean undo."""
    dr, dc = (0, 1) if direction == "across" else (1, 0)
    added: List[Tuple[int, int]] = []
    for i, ch in enumerate(word):
        y, x = r + dr * i, c + dc * i
        if grid[y][x] == "#":
            grid[y][x] = ch
            added.append((y, x))
    return added


def _undo(grid: List[List[str]], added: List[Tuple[int, int]]) -> None:
    for y, x in added:
        grid[y][x] = "#"


def _find_crossing_placements(
    grid: List[List[str]],
    word: str,
    letter_cells: Dict[str, List[Tuple[int, int]]],
) -> List[Tuple[int, int, str]]:
    """Find legal placements for `word` that intersect an existing letter on the grid."""
    seen = set()
    placements: List[Tuple[int, int, str]] = []
    for i, ch in enumerate(word):
        for r, c in letter_cells.get(ch, ()):
            for direction, dr, dc in (("across", 0, 1), ("down", 1, 0)):
                sr, sc = r - dr * i, c - dc * i
                key = (sr, sc, direction)
                if key in seen:
                    continue
                seen.add(key)
                if _can_place(grid, word, sr, sc, direction, require_cross=True):
                    placements.append(key)
    return placements


def build_grid(
    candidates: List[dict],
    target_count: int = WORD_COUNT,
    time_limit: float = 10.0,
) -> Optional[Tuple[List[str], List[dict]]]:
    """Build a connected 9x9 crossword using exactly `target_count` unique candidates.

    Returns `(grid_rows, numbered_words)` on success, or `None` if no valid grid is found.
    """
    # Deduplicate by answer while preserving order
    unique: List[dict] = []
    seen_answers = set()
    for cand in candidates:
        ans = cand["answer"]
        if ans not in seen_answers and config.MIN_WORD_LEN <= len(ans) <= SIZE:
            seen_answers.add(ans)
            unique.append(cand)

    if len(unique) < target_count:
        return None

    # Sort by letter-overlap score first so highly connectable words seed and fill first.
    # Avoid putting rare-letter long words like QUANTUM ahead of easy-to-cross words.
    freq: Dict[str, int] = {}
    for c in unique:
        for ch in set(c["answer"]):
            freq[ch] = freq.get(ch, 0) + 1

    ordered = sorted(
        unique,
        key=lambda c: (sum(freq[ch] for ch in set(c["answer"])), -abs(len(c["answer"]) - 5)),
        reverse=True,
    )

    grid = [["#" for _ in range(SIZE)] for _ in range(SIZE)]
    deadline = time.monotonic() + time_limit
    used_indices = set()
    placed_map: Dict[str, dict] = {}
    letter_cells: Dict[str, List[Tuple[int, int]]] = {}

    def add_letter_cells(added: List[Tuple[int, int]]) -> None:
        for y, x in added:
            ch = grid[y][x]
            letter_cells.setdefault(ch, []).append((y, x))

    def remove_letter_cells(added: List[Tuple[int, int]]) -> None:
        for y, x in added:
            ch = grid[y][x]
            letter_cells[ch].remove((y, x))

    # Cap per-word placements and per-seed work so one dead-end seed cannot exhaust the time limit.
    center = SIZE // 2
    per_seed_nodes = 2500
    nodes_left = per_seed_nodes

    def _score_placement(item: Tuple[int, int, str]) -> int:
        sr, sc, _ = item
        return abs(sr - center) + abs(sc - center)

    def backtrack(count: int) -> bool:
        nonlocal nodes_left
        if nodes_left <= 0 or time.monotonic() > deadline:
            return False
        nodes_left -= 1
        if count == target_count:
            return True

        remaining_slots = target_count - count
        if len(ordered) - len(used_indices) < remaining_slots:
            return False

        # Try candidates that already have crossing placements on the grid.
        for idx, cand in enumerate(ordered):
            if idx in used_indices:
                continue
            word = cand["answer"]
            placements = _find_crossing_placements(grid, word, letter_cells)
            if not placements:
                continue
            placements.sort(key=_score_placement)
            for sr, sc, direction in placements[:6]:
                added = _place(grid, word, sr, sc, direction)
                add_letter_cells(added)
                used_indices.add(idx)
                placed_map[word] = cand

                if backtrack(count + 1):
                    return True

                del placed_map[word]
                used_indices.remove(idx)
                remove_letter_cells(added)
                _undo(grid, added)
                if nodes_left <= 0 or time.monotonic() > deadline:
                    return False
        return False

    # Try seeding with the first several candidates near the center row/col
    for seed_idx in range(min(len(ordered), len(ordered))):
        if time.monotonic() > deadline:
            break
        seed = ordered[seed_idx]
        word = seed["answer"]
        start_c = (SIZE - len(word)) // 2
        seed_positions = [
            (center, start_c, "across"),
            (start_c, center, "down"),
            (center - 1, start_c, "across"),
        ]
        for sr, sc, direction in seed_positions:
            if not _can_place(grid, word, sr, sc, direction, require_cross=False):
                continue
            nodes_left = per_seed_nodes
            added = _place(grid, word, sr, sc, direction)
            add_letter_cells(added)
            used_indices.add(seed_idx)
            placed_map[word] = seed

            if backtrack(1):
                grid_rows = ["".join(row) for row in grid]
                runs = compute_runs(grid_rows)
                if len(runs) != target_count or not is_connected(grid_rows):
                    # Defensive guard; should not happen due to _can_place rules
                    del placed_map[word]
                    used_indices.remove(seed_idx)
                    remove_letter_cells(added)
                    _undo(grid, added)
                    continue

                numbered_words: List[dict] = []
                # Preserve row-major ID order from compute_runs
                for wid, (d, row_1, col_1, ans) in runs.items():
                    cand = placed_map[ans]
                    numbered_words.append(
                        {
                            "id": wid,
                            "direction": d,
                            "row": row_1,
                            "col": col_1,
                            "answer": ans,
                            "clue": cand["clue"],
                            "topic": cand["topic"],
                            "source": {
                                "title": cand["source"]["title"],
                                "url": cand["source"]["url"],
                                "published_date": cand["source"]["published_date"],
                            },
                        }
                    )
                return grid_rows, numbered_words

            del placed_map[word]
            used_indices.remove(seed_idx)
            remove_letter_cells(added)
            _undo(grid, added)

    return None


def validate_puzzle_structure(puzzle: dict) -> List[str]:
    """Validate grid, words, clues, dates, and connectivity (without requiring plays)."""
    errors: List[str] = []
    g = puzzle.get("grid", [])
    if len(g) != SIZE or any(len(r) != SIZE or not re.fullmatch(r"[A-Z#]+", r) for r in g):
        return ["grid must be 9 strings of 9 characters, A-Z or #"]

    runs = compute_runs(g)
    words_list = puzzle.get("words", [])
    words = {w["id"]: w for w in words_list}
    if len(words_list) != WORD_COUNT or len(words) != WORD_COUNT:
        errors.append(f"need exactly {WORD_COUNT} words with unique ids")
    if len({w["answer"] for w in words_list}) != len(words_list):
        errors.append("duplicate answer")

    listed = {k: (w["direction"], w["row"], w["col"], w["answer"]) for k, w in words.items()}
    for k in runs.keys() | listed.keys():
        if runs.get(k) != listed.get(k):
            errors.append(f"{k}: grid has {runs.get(k)}, words has {listed.get(k)}")

    if not is_connected(g):
        errors.append("words are not all connected")

    date.fromisoformat(puzzle["news_date"])
    if not puzzle.get("puzzle_id"):
        errors.append("puzzle_id is empty")

    for k, w in words.items():
        if len(w["answer"]) < config.MIN_WORD_LEN:
            errors.append(f"{k}: answer shorter than {config.MIN_WORD_LEN} letters")
        if w["topic"] not in config.TOPICS:
            errors.append(f"{k}: unknown topic")
        if clue_contains_answer(w["answer"], w["clue"]):
            errors.append(f"{k}: clue contains the answer")
        s = w["source"]
        if not s["url"].startswith("http"):
            errors.append(f"{k}: bad source url")
        if s["published_date"] != puzzle["news_date"]:
            errors.append(f"{k}: source is not from news_date")

    return errors
