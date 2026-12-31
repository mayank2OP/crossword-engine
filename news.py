"""Fetch and cache one day's English news from NewsAPI.ai (Event Registry).

Docs:
- Articles: https://eventregistry.org/api/v1/article/getArticles
- Usage:    https://eventregistry.org/api/v1/usage

Usage:
    python news.py 2026-12-20
"""

import argparse
import html
import json
import re
import time
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

import requests

import config


_TAG_RE = re.compile(r"<[^>]+>")


def _clean_text(raw: str) -> str:
    text = html.unescape(raw or "")
    text = _TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _cache_path(news_date: str) -> Path:
    return config.NEWS_CACHE_DIR / f"{news_date}.json"


def _raw_cache_path(news_date: str, label: str) -> Path:
    return config.NEWS_CACHE_DIR / "raw" / f"{news_date}_{label}.json"


def _post_with_backoff(url: str, payload: dict, max_retries: int = 4) -> dict:
    """POST to Event Registry with exponential backoff on rate limits and 5xx errors."""
    delay = 1.5
    last_err: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.post(url, json=payload, timeout=30)
            if resp.status_code == 429 or resp.status_code >= 500:
                last_err = RuntimeError(f"Event Registry HTTP {resp.status_code}")
                time.sleep(delay)
                delay *= 2
                continue
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as exc:
            last_err = exc
            if attempt == max_retries:
                break
            time.sleep(delay)
            delay *= 2
    raise RuntimeError(f"Event Registry request failed after {max_retries} attempts: {last_err}")


def get_token_usage(api_key: str) -> Optional[dict]:
    """Check Event Registry token usage via /api/v1/usage."""
    try:
        return _post_with_backoff(config.EVENT_REGISTRY_USAGE_URL, {"apiKey": api_key}, max_retries=2)
    except Exception:
        return None


def _normalize_article(item: dict, news_date: str, label: str, topic: str) -> Optional[dict]:
    """Normalize one Event Registry article dict into our engine's standard format."""
    pub_date = str(item.get("date") or "")[:10]
    if pub_date != news_date:
        return None

    url = str(item.get("url") or "").strip()
    if not url.startswith("http"):
        return None

    title = _clean_text(item.get("title") or "")
    body = _clean_text(item.get("body") or "")
    if not title or len(body) < 120:
        return None

    source_info = item.get("source") or {}
    return {
        "id": item.get("uri", url),
        "title": title,
        "url": url,
        "published_date": pub_date,
        "section": label,
        "topic": topic,
        "source_title": _clean_text(source_info.get("title") or ""),
        "trail_text": "",
        "body_text": body,
    }


def fetch_news(
    news_date: str,
    articles_per_category: int = 10,
    api_key: Optional[str] = None,
) -> List[dict]:
    """Return cached articles for `news_date`. Never fetches a date twice."""
    date.fromisoformat(news_date)

    path = _cache_path(news_date)
    if path.exists():
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    key = api_key or config.NEWSAPI_AI_KEY
    if not key:
        raise ValueError(
            "NEWSAPI_AI_KEY is not set. Add your NewsAPI.ai (Event Registry) key to .env "
            "(sign up at https://newsapi.ai/)."
        )

    usage_before = get_token_usage(key)

    articles: List[dict] = []
    seen_urls = set()
    category_counts: Dict[str, int] = {}

    for label, (category_uri, topic) in config.EVENT_REGISTRY_CATEGORY_QUERIES.items():
        raw_path = _raw_cache_path(news_date, label)
        if raw_path.exists():
            data = json.loads(raw_path.read_text(encoding="utf-8"))
        else:
            payload = {
                "apiKey": key,
                "action": "getArticles",
                "resultType": "articles",
                "articlesCount": articles_per_category,
                "articlesSortBy": "rel",
                "lang": "eng",
                "dataType": ["news"],
                "categoryUri": category_uri,
                "dateStart": news_date,
                "dateEnd": news_date,
                "isDuplicateFilter": "skipDuplicates",
                "hasDuplicateFilter": "skipHasDuplicates",
                "includeArticleTitle": True,
                "includeArticleBody": True,
                "includeArticleCategories": False,
                "includeSourceTitle": True,
                "articleBodyLen": -1,
            }
            data = _post_with_backoff(config.EVENT_REGISTRY_ARTICLES_URL, payload)
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            raw_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            time.sleep(0.5)

        results = (data.get("articles") or {}).get("results") or []
        kept = 0
        for item in results:
            art = _normalize_article(item, news_date, label=label, topic=topic)
            if art is None or art["url"] in seen_urls:
                continue
            seen_urls.add(art["url"])
            articles.append(art)
            kept += 1
        category_counts[label] = kept

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(articles, indent=2, ensure_ascii=False), encoding="utf-8")

    usage_after = get_token_usage(key)
    if usage_before and usage_after:
        used_delta = usage_after.get("usedTokens", 0) - usage_before.get("usedTokens", 0)
        print(
            f"Token usage: delta={used_delta} "
            f"(used={usage_after.get('usedTokens')}, available={usage_after.get('availableTokens')})"
        )
    elif usage_after:
        print(f"Token usage: used={usage_after.get('usedTokens')}, available={usage_after.get('availableTokens')}")

    print(f"By category: {category_counts}")
    return articles


def summarize_articles(articles: List[dict]) -> Dict[str, int]:
    """Count articles by puzzle topic."""
    counts = {t: 0 for t in config.TOPICS}
    for a in articles:
        t = a.get("topic", "other")
        counts[t] = counts.get(t, 0) + 1
    return counts


def summarize_categories(articles: List[dict]) -> Dict[str, int]:
    """Count articles by NewsAPI.ai category label."""
    counts = {label: 0 for label in config.EVENT_REGISTRY_CATEGORY_QUERIES}
    for a in articles:
        sec = a.get("section", "")
        counts[sec] = counts.get(sec, 0) + 1
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch and cache one day of NewsAPI.ai (Event Registry) news.")
    parser.add_argument("news_date", help="Date in YYYY-MM-DD format")
    parser.add_argument("--per-category", type=int, default=10, help="Articles to request per category")
    args = parser.parse_args()

    already_cached = _cache_path(args.news_date).exists()
    articles = fetch_news(args.news_date, articles_per_category=args.per_category)
    src = "loaded from cache (no API calls)" if already_cached else f"cached -> {_cache_path(args.news_date)}"
    print(f"{len(articles)} articles for {args.news_date} ({src})")
    print(f"By category: {summarize_categories(articles)}")
    print(f"By puzzle topic: {summarize_articles(articles)}")


if __name__ == "__main__":
    main()
