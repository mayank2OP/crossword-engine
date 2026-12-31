# A Crossword Engine That Learns

Turns one day's Guardian news into a connected **9×9 crossword with 8 words**, plays it as three personas (`sports_fan`, `entertainment_fan`, `current_affairs_fan`), and iteratively updates `strategy.json` over 5 rounds so every persona lands near **5–6 words solved**.

## Setup

1. Install dependencies (Python 3.10+):
   ```powershell
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and fill in your keys (never commit `.env`):
   - `GEMINI_API_KEY` — from [Google AI Studio](https://aistudio.google.com/)
   - `GUARDIAN_API_KEY` — free key from [The Guardian Open Platform](https://open-platform.theguardian.com/access/)
   - `GEMINI_MODEL` — optional override (default in `config.py`: `gemini-3-flash-preview`)

## Run tests (offline, no API keys needed)

```powershell
python -m pytest -v tests/
```

Covers grid backtracking, numbering, connectivity, candidate validation, clue-leak matching, crossing-letter reveals, give-up limits, and strict player prompt isolation.

## Run the pipeline

### 1. Learning loop (5 training days, one command)
```powershell
python run_loop.py
```
- Uses `TRAIN_DATES` (`2026-12-20` to `2026-12-24`).
- Caches daily Guardian articles in `cache/news/YYYY-MM-DD.json`.
- Saves every strategy version (`strategies/v000.json` … `v005.json`), updates `strategy.json`, validates every puzzle with `check_puzzle.py`, and writes `runs/improvement_log.md`.
- Resumable if interrupted; pass `--fresh` to wipe prior training rounds and start over from `strategies/baseline.json`.

### 2. Evaluation (baseline vs final on 3 held-out days)
```powershell
python evaluate.py --plays 3
```
- Uses `EVAL_DATES` (`2026-12-25` to `2026-12-27`).
- Compares `strategies/baseline.json` against `strategy.json` (or `--final <path>`).
- Writes `runs/eval/eval_results.json` and `runs/eval/eval_report.md`.

### 3. Final unseen run (3 puzzles)
```powershell
python run_final.py
python check_puzzle.py runs/final/final-1.json runs/final/final-2.json runs/final/final-3.json
```
- Freezes the final strategy to `strategies/final_frozen.json`.
- Uses `FINAL_DATES` (`2026-12-31`, `2027-01-01`, `2027-01-02`). Wait until `2027-01-02` news is published before running that final day.

## Date splits (all disjoint)

| Split | Dates | Purpose |
|---|---|---|
| Train (5) | `2026-12-20` – `2026-12-24` | 5-round learning loop |
| Eval (3) | `2026-12-25` – `2026-12-27` | Compare baseline vs final strategy |
| Final (3) | `2026-12-31`, `2027-01-01`, `2027-01-02` | Frozen final deliverables |

## Assumptions recorded
- After each guess, the player learns only **right** or **wrong**; correct answers fill their letters into the grid, giving crossing letters for later clues.
- One attempt per word; each turn the persona picks which unattempted clue to try next.
- Guardian sections map to the 4 allowed topics in `config.py`.
