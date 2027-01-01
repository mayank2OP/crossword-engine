# Write-up: A Crossword Engine That Learns

## 1. Key design choices
- **Code for geometry and rules, LLM for language:** The LLM proposes 24 candidate answer/clue pairs and guesses clues; pure Python (`grid.py`) handles backtracking 9×9 placement, connectivity, row-major numbering, and validation (matching `check_puzzle.py`).
- **Strict player isolation:** Each persona runs as stateless, independent calls with no shared history. `player.py` builds prompts solely from allowed reading text (full body for the persona's topic, headlines only for everything else), the clue, length, and confirmed crossing letters. Answers never leave the engine loop. `tests/test_player_isolation.py` verifies this with sentinel answers and body-only marker tokens.
- **One editable strategy file (`strategy.json`):** Only `reflect.py` edits it using code-computed per-persona and per-word stats from play results. Changes are bounded in code (`topic_targets` shift by at most ±1 per topic, sum fixed at 8; valid enums for sourcing/obviousness/specificity; last 8 lessons). Every version is archived in `strategies/vNNN.json`.
- **No pre-testing / regeneration:** The creator never tests a puzzle on the player before keeping it. Candidate retries happen only when the grid builder cannot fit 8 connected words.
- **Post-evaluation bulletin & generic-word filter:** During evaluation inspection, all 4 occurrences of `HEADLINES` came from Geo TV bulletin pages (`Geo Headlines 3PM | 27 December 2026` and `GEO HEADLINES 31-12-2026`) misclassified under `entertainment`. **After evaluation completed**, we added a filter in `news.py` to exclude bulletin/roundup pages and blocked generic media words (`HEADLINES`, `HEADLINE`, `BULLETIN`, `BULLETINS`, `NEWS`) in `grid.validate_candidate` and the creator prompt. Training and evaluation results were **not** re-run or altered, and `strategy.json` / `player.py` were not changed.
- **In-memory news & rate-limit resilience:** Guardian Open Platform prohibited AI/LLM use on its free tier, Wikinews was closed read-only on May 4, 2026, and Wikipedia `Portal:Current events` + year-list pages had zero usable linked entertainment entries for late December 2026. Switched to World News API (`sports`, `entertainment`, `politics`, `business`, `technology`) kept strictly **in memory** per run (honoring its no-storage terms), with English/ASCII filtering, body deduplication, and 2,500-char trimming. A tiny Gemini health check runs before any news API call so quota points aren't wasted. Gemini calls retry transient/rate-limit errors with exponential backoff (`llm.py`), and `run_loop.py` / `evaluate.py` / `run_final.py` resume from saved outputs.

## 2. What was rejected
- **Letting the LLM draw the 9×9 grid directly:** Unreliable geometry, accidental two-letter runs, and frequent numbering mismatches.
- **Single multi-turn chat for all personas:** Risks leaking earlier guesses, answers, or another persona's article text into the context.
- **Unbounded reflection edits:** Allowing the LLM to rewrite the whole strategy each round makes changes noisy and hard to attribute across only 5 training rounds.
- **Longest-word-first seeding:** During Phase 4 testing, placing rare-letter long words like `QUANTUM` first caused backtracking dead ends; switching to letter-overlap score with per-seed node caps dropped assembly times to ~0.2–1.5s.

## 3. Assumptions
- After each guess, a persona learns only right or wrong; a right guess reveals its crossing letters on the board.
- One attempt per word; the persona chooses which unattempted clue to try next.
- Guardian sections map to `{sports, entertainment, current_affairs, other}` as defined in `config.py`.

## 4. What the creator learned
> **[TO BE FILLED FROM REAL RUN]** Summarize the actual strategy progression (`strategies/v000.json` → `v005.json`) and key hypotheses from `runs/improvement_log.md` after running `python run_loop.py`.

## 5. Did it improve? (Baseline vs Final on held-out eval days)
> **[TO BE FILLED FROM REAL RUN]** Paste the real table and honest verdict from `runs/eval/eval_report.md` after running `python evaluate.py --plays 3`. Report honestly if it did not improve or results were mixed.

## 6. Final unseen run
> **[TO BE FILLED FROM REAL RUN]** Record the `check_puzzle.py` pass output and per-persona `words_solved` for `runs/final/final-1.json`, `final-2.json`, and `final-3.json` after running `python run_final.py` on `2026-12-29`, `2026-12-30`, and `2026-12-31`.

## 7. Where the player is unlike a real person
- **LLM world knowledge vs. reading filter:** Even when restricted to headlines only for off-topic articles, Gemini can still answer general-knowledge clues (e.g., generic words like `MEDAL`, `ALBUM`, `MERGER`) without reading the body.
- **No fatigue or strategic scanning across clues:** A stateless turn-by-turn model picks one clue per call without human intuition about how much time it has spent, partial hunches, or mental pencil-marks.
- **Prompt sensitivity and variance:** Small wording changes can shift whether the model submits a guess vs. a blank `""`, creating run-to-run spread that doesn't map cleanly to human skill.
- **No crossing-letter back-solving with tentative guesses:** Humans tentatively pencil in uncertain words to unlock crossings; our player only sees confirmed correct letters.
