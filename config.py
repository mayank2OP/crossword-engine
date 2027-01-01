"""Shared configuration for the crossword engine."""

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Paths
PROJECT_ROOT = Path(__file__).resolve().parent
CACHE_DIR = PROJECT_ROOT / "cache"
NEWS_CACHE_DIR = CACHE_DIR / "news"
STRATEGIES_DIR = PROJECT_ROOT / "strategies"
STRATEGY_PATH = PROJECT_ROOT / "strategy.json"
RUNS_DIR = PROJECT_ROOT / "runs"
TRAIN_DIR = RUNS_DIR / "train"
EVAL_DIR = RUNS_DIR / "eval"
FINAL_DIR = RUNS_DIR / "final"
IMPROVEMENT_LOG_PATH = RUNS_DIR / "improvement_log.md"

# Puzzle rules (matches check_puzzle.py)
GRID_SIZE = 9
WORD_COUNT = 8
MIN_WORD_LEN = 3
TOPICS = ("sports", "entertainment", "current_affairs", "other")
BANNED_GENERIC_ANSWERS = frozenset({"HEADLINES", "HEADLINE", "BULLETIN", "BULLETINS", "NEWS"})
TARGET_SOLVED_MIN = 5
TARGET_SOLVED_MAX = 6

# Personas: give-up limit (consecutive misses) and topics they read in full
PERSONA_LIMITS = {
    "sports_fan": 3,
    "entertainment_fan": 4,
    "current_affairs_fan": 6,
}

PERSONA_FULL_TEXT_TOPICS = {
    "sports_fan": {"sports"},
    "entertainment_fan": {"entertainment"},
    "current_affairs_fan": {"current_affairs"},
}

# World News API 3-query plan per date: (categories CSV, puzzle topic, max results).
# Combines politics,business,technology (OR filter) to cut daily cost from ~5.8 to <=3.7 pts/date.
# Articles stay strictly in memory only (never stored to disk).
WORLD_NEWS_CATEGORY_QUERIES = [
    ("sports", "sports", 20),
    ("entertainment", "entertainment", 20),
    ("politics,business,technology", "current_affairs", 30),
]

FETCHED_TOPICS = tuple(dict.fromkeys(topic for _, topic, _ in WORLD_NEWS_CATEGORY_QUERIES))

# API settings
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3-flash-preview")
WORLD_NEWS_API_KEY = os.getenv("WORLD_NEWS_API_KEY", "")
WORLD_NEWS_API_URL = "https://api.worldnewsapi.com/search-news"

# Disjoint date splits (YYYY-MM-DD)
TRAIN_DATES = [
    "2026-12-22",
    "2026-12-23",
    "2026-12-24",
    "2026-12-25",
    "2026-12-26",
]

EVAL_DATES = [
    "2026-12-27",
    "2026-12-28",
]

FINAL_DATES = [
    "2026-12-29",
    "2026-12-30",
    "2026-12-31",
]
