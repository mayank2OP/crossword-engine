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

# NewsAPI.ai (Event Registry) category URIs -> our 4 puzzle topics
EVENT_REGISTRY_CATEGORY_QUERIES = {
    "sports": ("news/Sports", "sports"),
    "entertainment": ("news/Arts_and_Entertainment", "entertainment"),
    "politics": ("news/Politics", "current_affairs"),
    "business": ("news/Business", "current_affairs"),
    "tech": ("news/Technology", "current_affairs"),
}

# API settings
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3-flash-preview")
NEWSAPI_AI_KEY = os.getenv("NEWSAPI_AI_KEY") or os.getenv("EVENT_REGISTRY_API_KEY", "")
EVENT_REGISTRY_ARTICLES_URL = "https://eventregistry.org/api/v1/article/getArticles"
EVENT_REGISTRY_USAGE_URL = "https://eventregistry.org/api/v1/usage"

# Disjoint date splits (YYYY-MM-DD)
TRAIN_DATES = [
    "2026-12-20",
    "2026-12-21",
    "2026-12-22",
    "2026-12-23",
    "2026-12-24",
]

EVAL_DATES = [
    "2026-12-25",
    "2026-12-26",
    "2026-12-27",
]

FINAL_DATES = [
    "2026-12-31",
    "2027-01-01",
    "2027-01-02",
]
