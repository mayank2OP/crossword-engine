"""Fetch one day's English news from World News API — STRICTLY IN MEMORY ONLY.

World News API standard terms prohibit storing/archiving API data to disk.
Articles are kept in an in-memory cache for the lifetime of a single Python run
so each date is fetched at most once per run and reused across creator & player.
"""

import argparse
import hashlib
import html
import re
import time
from datetime import date
from typing import Dict, List, Optional

import requests

import config


_TAG_RE = re.compile(r"<[^>]+>")
_BULLETIN_TITLE_RE = re.compile(
    r"\b(?:headlines?|bulletins?|roundups?|news\s*briefings?|daily\s*briefings?|morning\s*briefings?|evening\s*briefings?|news\s*digest|top\s*stories|news\s*summary)\b",
    flags=re.IGNORECASE,
)
_BULLETIN_URL_TOKENS = ("geo-headlines", "/headlines/", "/bulletin/", "/bulletins/", "/roundup/")
_MEMORY_CACHE: Dict[str, List[dict]] = {}
MAX_BODY_CHARS = 2500


def is_bulletin_page(title: str, url: str) -> bool:
    """Return True for news bulletin/roundup pages (e.g. 'Geo Headlines 3PM')."""
    url_low = (url or "").lower()
    if any(tok in url_low for tok in _BULLETIN_URL_TOKENS):
        return True
    return _BULLETIN_TITLE_RE.search(title or "") is not None


def _clean_text(raw: str) -> str:
    text = html.unescape(raw or "")
    text = _TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _is_mostly_english_ascii(text: str, min_ratio: float = 0.85) -> bool:
    """Filter out non-English pages (e.g. Georgian, Odia) that occasionally slip past language=en."""
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return False
    ascii_letters = sum(1 for ch in letters if ord(ch) < 128)
    return (ascii_letters / len(letters)) >= min_ratio


def _get_with_backoff(params: dict, api_key: str, max_retries: int = 4) -> requests.Response:
    delay = 1.5
    last_err: Optional[Exception] = None
    headers = {"x-api-key": api_key}
    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.get(config.WORLD_NEWS_API_URL, params=params, headers=headers, timeout=30)
            if resp.status_code == 429 or resp.status_code >= 500:
                last_err = RuntimeError(f"World News API HTTP {resp.status_code}")
                time.sleep(delay)
                delay *= 2
                continue
            resp.raise_for_status()
            return resp
        except requests.RequestException as exc:
            last_err = exc
            if attempt == max_retries:
                break
            time.sleep(delay)
            delay *= 2
    raise RuntimeError(f"World News API request failed after {max_retries} attempts: {last_err}")


def _normalize_article(item: dict, news_date: str, category: str, topic: str) -> Optional[dict]:
    pub_raw = str(item.get("publish_date") or "")
    pub_date = pub_raw[:10]
    if pub_date != news_date:
        return None

    url = str(item.get("url") or "").strip()
    if not url.startswith("http"):
        return None

    title = _clean_text(item.get("title") or "")
    body = _clean_text(item.get("text") or "")
    if not title or len(body) < 120:
        return None
    if is_bulletin_page(title, url):
        return None
    if not _is_mostly_english_ascii(title) or not _is_mostly_english_ascii(body[:500]):
        return None

    return {
        "id": str(item.get("id", url)),
        "title": title,
        "url": url,
        "published_date": pub_date,
        "section": category,
        "topic": topic,
        "trail_text": "",
        "body_text": body[:MAX_BODY_CHARS],
    }


def fetch_news(
    news_date: str,
    api_key: Optional[str] = None,
) -> List[dict]:
    """Fetch English news for `news_date` using 3 searches, kept strictly in memory."""
    date.fromisoformat(news_date)

    if news_date in _MEMORY_CACHE:
        print(f"  [news] reusing in-memory articles for {news_date} (0 extra points)")
        return _MEMORY_CACHE[news_date]

    key = api_key or config.WORLD_NEWS_API_KEY
    if not key:
        raise ValueError(
            "WORLD_NEWS_API_KEY is not set. Add your key from https://worldnewsapi.com/ to .env."
        )

    articles: List[dict] = []
    seen_urls = set()
    seen_body_hashes = set()
    total_points = 0.0
    last_left: Optional[str] = None

    for categories_csv, topic, count in config.WORLD_NEWS_CATEGORY_QUERIES:
        params = {
            "language": "en",
            "categories": categories_csv,
            "earliest-publish-date": f"{news_date} 00:00:00",
            "latest-publish-date": f"{news_date} 23:59:59",
            "number": count,
            "sort": "publish-time",
        }
        resp = _get_with_backoff(params, api_key=key)

        req_pts = resp.headers.get("X-API-Quota-Request")
        last_left = resp.headers.get("X-API-Quota-Left", last_left)
        if req_pts:
            try:
                total_points += float(req_pts)
            except ValueError:
                pass

        items = (resp.json() or {}).get("news") or []
        for item in items:
            art = _normalize_article(item, news_date, category=categories_csv, topic=topic)
            if art is None or art["url"] in seen_urls:
                continue
            body_sig = hashlib.sha256(art["body_text"][:400].encode("utf-8")).hexdigest()
            if body_sig in seen_body_hashes:
                continue
            seen_urls.add(art["url"])
            seen_body_hashes.add(body_sig)
            articles.append(art)

        time.sleep(0.5)

    _MEMORY_CACHE[news_date] = articles
    print(
        f"  [news] fetched {len(articles)} filtered English articles for {news_date} "
        f"(points={total_points:.2f}, left={last_left}, in-memory only)"
    )
    return articles


def summarize_articles(articles: List[dict]) -> Dict[str, int]:
    """Count articles by puzzle topic."""
    counts = {t: 0 for t in config.TOPICS}
    for a in articles:
        t = a.get("topic", "other")
        counts[t] = counts.get(t, 0) + 1
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch one day's news into memory (no disk cache).")
    parser.add_argument("news_date", help="Date in YYYY-MM-DD format")
    args = parser.parse_args()

    articles = fetch_news(args.news_date)
    print(f"By puzzle topic: {summarize_articles(articles)}")


if __name__ == "__main__":
    main()
