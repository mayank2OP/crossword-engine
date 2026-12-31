"""Fetch and cache one day's news from the Guardian Open Platform API.

Usage:
    python news.py 2026-12-20
    python news.py 2026-12-20 --refresh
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
    """Strip any stray HTML tags and collapse whitespace."""
    text = html.unescape(raw or "")
    text = _TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _cache_path(news_date: str) -> Path:
    return config.NEWS_CACHE_DIR / f"{news_date}.json"


def _request_with_backoff(params: dict, max_retries: int = 4) -> dict:
    """GET Guardian API with exponential backoff on rate limits and 5xx errors."""
    delay = 1.5
    last_err: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.get(config.GUARDIAN_API_URL, params=params, timeout=20)
            if resp.status_code == 429 or resp.status_code >= 500:
                last_err = RuntimeError(f"Guardian API HTTP {resp.status_code}")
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
    raise RuntimeError(f"Guardian API request failed after {max_retries} attempts: {last_err}")


def _normalize_article(item: dict, news_date: str, fallback_topic: str) -> Optional[dict]:
    """Convert one Guardian API result into our compact article format."""
    pub_raw = item.get("webPublicationDate", "")
    pub_date = pub_raw[:10]
    if pub_date != news_date:
        return None

    url = item.get("webUrl", "").strip()
    if not url.startswith("http"):
        return None

    fields = item.get("fields") or {}
    title = _clean_text(fields.get("headline") or item.get("webTitle", ""))
    body = _clean_text(fields.get("bodyText") or "")
    if not title or len(body) < 120:
        return None

    section = item.get("sectionId", "")
    topic = config.GUARDIAN_SECTION_TO_TOPIC.get(section, fallback_topic)

    return {
        "id": item.get("id", url),
        "title": title,
        "url": url,
        "published_date": pub_date,
        "section": section,
        "topic": topic,
        "trail_text": _clean_text(fields.get("trailText") or ""),
        "body_text": body,
    }


def fetch_news(
    news_date: str,
    articles_per_topic: int = 12,
    force_refresh: bool = False,
    api_key: Optional[str] = None,
) -> List[dict]:
    """Return cached articles for `news_date`, fetching from Guardian if missing."""
    # Validate ISO date format
    date.fromisoformat(news_date)

    path = _cache_path(news_date)
    if path.exists() and not force_refresh:
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    key = api_key or config.GUARDIAN_API_KEY
    if not key:
        raise ValueError(
            "GUARDIAN_API_KEY is not set. Add it to your .env file "
            "(get a free key at https://open-platform.theguardian.com/access/)."
        )

    articles: List[dict] = []
    seen_urls = set()

    for topic, sections in config.GUARDIAN_SECTION_QUERIES.items():
        params = {
            "api-key": key,
            "from-date": news_date,
            "to-date": news_date,
            "use-date": "published",
            "section": "|".join(sections),
            "page-size": max(articles_per_topic * 2, 20),
            "order-by": "newest",
            "show-fields": "headline,bodyText,trailText",
            "type": "article",
        }
        data = _request_with_backoff(params)
        results = data.get("response", {}).get("results", [])

        topic_count = 0
        for item in results:
            art = _normalize_article(item, news_date, fallback_topic=topic)
            if art is None or art["url"] in seen_urls:
                continue
            seen_urls.add(art["url"])
            articles.append(art)
            topic_count += 1
            if topic_count >= articles_per_topic:
                break

        # Be polite to the free-tier rate limit (1 req/sec recommended)
        time.sleep(1.1)

    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(articles, f, indent=2, ensure_ascii=False)

    return articles


def summarize_articles(articles: List[dict]) -> Dict[str, int]:
    """Count articles by topic."""
    counts = {t: 0 for t in config.TOPICS}
    for a in articles:
        t = a.get("topic", "other")
        counts[t] = counts.get(t, 0) + 1
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch and cache Guardian news for one day.")
    parser.add_argument("news_date", help="Date in YYYY-MM-DD format")
    parser.add_argument("--per-topic", type=int, default=12, help="Max articles per topic")
    parser.add_argument("--refresh", action="store_true", help="Ignore cache and re-fetch")
    args = parser.parse_args()

    articles = fetch_news(args.news_date, articles_per_topic=args.per_topic, force_refresh=args.refresh)
    counts = summarize_articles(articles)
    print(f"Cached {len(articles)} articles for {args.news_date} -> {_cache_path(args.news_date)}")
    print(f"By topic: {counts}")


if __name__ == "__main__":
    main()
