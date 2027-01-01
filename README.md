# A Crossword Engine That Learns

Turns one day's English news (via World News API, kept strictly in memory) into a connected **9×9 crossword with 8 words**, plays it as three personas (`sports_fan`, `entertainment_fan`, `current_affairs_fan`), and iteratively updates `strategy.json` over 5 rounds so every persona lands near **5–6 words solved**.

## Setup

1. Install dependencies (Python 3.10+):
   ```powershell
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and fill in your keys (never commit `.env`):
   - `GEMINI_API_KEY` — from [Google AI Studio](https://aistudio.google.com/)
   - `WORLD_NEWS_API_KEY` — from [World News API](https://worldnewsapi.com/) (free tier: 50 points/day; 3 searches per date = ≤3.7 points/date)
   - `GEMINI_MODEL` — optional override (default in `config.py`: `gemini-3.5-flash-lite`)

> **Why no disk cache for news?** World News API standard terms prohibit storing/archiving API article text. `news.py` runs 3 searches per date (`sports` [20], `entertainment` [20], `politics,business,technology` [30]), keeps articles strictly in memory for the run (filtering non-English leaks, deduplicating bodies, and trimming long scrapes), and never stores article text on disk. Because news is not cached to disk (and LLM outputs are non-deterministic), results will vary between runs.
>
> **Date window:** The World News API free plan only covers the last month, so the dates in `config.py` must be updated for later runs. The submitted results from this run are in `submission/`.

## Run tests (offline, no API keys needed)

```powershell
python -m pytest -v tests/
```

Covers grid backtracking, numbering, connectivity, candidate validation, clue-leak matching, crossing-letter reveals, give-up limits, strict player prompt isolation, retries/timeouts, resume logic, and the 3-query news fetcher.

## Run the pipeline

Each pipeline script runs a tiny Gemini health check (`llm.check_gemini_connection()`) **before** spending any World News API points.

### 1. Learning loop (5 training days, one command)
```powershell
python run_loop.py --fresh
```
- Runs all 5 training rounds from `strategies/baseline.json` using `TRAIN_DATES` (`2026-12-22` to `2026-12-26`).
- Saves every strategy version (`strategies/v000.json` … `v005.json`), updates `strategy.json`, runs a Round 1 player-prompt leak audit, validates every puzzle with `check_puzzle.py`, and writes `runs/improvement_log.md`.
- Without `--fresh` (`python run_loop.py`), it resumes any unfinished rounds using the current `strategy.json` (loading saved puzzles and skipping already-finished personas).

### 2. Evaluation (baseline vs final on 2 held-out days)
```powershell
python evaluate.py --plays 3
```
- Uses `EVAL_DATES` (`2026-12-27` to `2026-12-28`).
- Fetches each eval date once in memory and reuses it for both strategies (≤7.4 points).
- Writes `runs/eval/eval_results.json` and `runs/eval/eval_report.md`.

### 3. Final unseen run (3 puzzles)
```powershell
python run_final.py
python check_puzzle.py runs/final/final-1.json runs/final/final-2.json runs/final/final-3.json
```
- Freezes the final strategy to `strategies/final_frozen.json`.
- Uses `FINAL_DATES` (`2026-12-29`, `2026-12-30`, `2026-12-31`; ≤11.1 points) for submission on 1 January 2027.

## Date splits (all disjoint)

| Split | Dates | Max news points | Purpose |
|---|---|---:|---|
| Train (5) | `2026-12-22` – `2026-12-26` | ≤18.5 (≤11.1 if resuming rounds 3–5) | 5-round learning loop |
| Eval (2) | `2026-12-27` – `2026-12-28` | ≤7.4 | Compare baseline vs final strategy |
| Final (3) | `2026-12-29`, `2026-12-30`, `2026-12-31` | ≤11.1 | Frozen final deliverables |

## Assumptions recorded
- After each guess, the player learns only **right** or **wrong**; correct answers fill their letters into the grid, giving crossing letters for later clues.
- One attempt per word; each turn the persona picks which unattempted clue to try next.
- World News API categories (`sports`, `entertainment`, `politics,business,technology`) map to `{sports, entertainment, current_affairs}` in `config.py`.
