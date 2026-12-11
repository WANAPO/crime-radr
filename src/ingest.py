import hashlib
import json
import os
from pathlib import Path
from typing import Any
import requests
from src.crawlers import (
    _fetch_article_body_and_images,
    crawl_bing_rss,
    crawl_google_rss,
    crawl_media_outlets,
    crawl_saps_statements,
    crawl_sars_releases,
)
from src.db import MIN_DATE, init_db, upsert_incident
from src.parser import parse_post

X_SEARCH_URL = "https://api.twitter.com/2/tweets/search/recent"
MANUAL_FEED_PATH = Path("data/manual_feed.json")

X_QUERY = (
    '("drug bust" OR "drugs seized" OR "street value" OR '
    '"hijacking" OR "BOLO" OR "hijacked" OR '
    '"cash-in-transit" OR "CIT heist" OR "CIT robbery") '
    '(SAPS OR "South Africa" OR Gauteng OR KZN OR Durban OR Johannesburg OR "Cape Town") '
    '-is:retweet'
)


def fetch_from_x_api(bearer_token: str) -> list[dict[str, Any]]:
    headers = {"Authorization": f"Bearer {bearer_token}"}
    params = {
        "query": X_QUERY,
        "max_results": 50,
        "tweet.fields": "created_at,attachments",
        "expansions": "attachments.media_keys",
        "media.fields": "url,preview_image_url",
    }
    resp = requests.get(X_SEARCH_URL, headers=headers, params=params, timeout=15)
    resp.raise_for_status()
    payload = resp.json()

    media_map: dict[str, str] = {}
    for media in payload.get("includes", {}).get("media", []):
        m_url = media.get("url") or media.get("preview_image_url")
        if m_url:
            media_map[media["media_key"]] = m_url

    raw_posts = []
    for tweet in payload.get("data", []):
        tid = tweet["id"]
        created = tweet.get("created_at", "")[:10]
        if created < MIN_DATE:
            continue

        image_url = None
        media_keys = tweet.get("attachments", {}).get("media_keys", [])
        if media_keys and media_keys[0] in media_map:
            image_url = media_map[media_keys[0]]

        raw_posts.append(
            {
                "source_id": f"x_{tid}",
                "reported_at": created,
                "text": tweet["text"],
                "source_url": f"https://x.com/i/web/status/{tid}",
                "image_url": image_url,
            }
        )
    return raw_posts


def fetch_from_local_feed() -> list[dict[str, Any]]:
    if not MANUAL_FEED_PATH.exists():
        return []
    with open(MANUAL_FEED_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _normalize_extra_rss(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for item in items:
        if "source_id" in item and "text" in item:
            normalized.append(item)
            continue
        url = (item.get("url") or item.get("source_url") or "").strip()
        title = (item.get("title") or "").strip()
        summary = (item.get("summary") or "").strip()
        if not url or not title:
            continue
        sid = "extra_" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
        normalized.append(
            {
                "source_id": sid,
                "reported_at": (item.get("published_at") or "")[:10] or MIN_DATE,
                "text": f"{title}. {summary}".strip(),
                "source_url": url,
                "image_url": item.get("image_url"),
            }
        )
    return normalized


def _attach_missing_images(parsed: dict[str, Any], max_attempts_state: list[int]) -> None:
    if parsed.get("image_url") or max_attempts_state[0] <= 0:
        return
    src_url = (parsed.get("source_url") or "").strip()
    if not src_url or "news.google.com/rss/" in src_url:
        return
    max_attempts_state[0] -= 1
    _, imgs = _fetch_article_body_and_images(src_url)
    if imgs:
        parsed["image_url"] = imgs[0]
        details = parsed.setdefault("details", {})
        gallery = list(details.get("gallery") or [])
        for u in imgs[:3]:
            if u not in gallery:
                gallery.append(u)
        details["gallery"] = gallery[:3]


def run_ingestion() -> int:
    init_db()
    raw_posts: list[dict[str, Any]] = []

    token = os.getenv("X_BEARER_TOKEN", "").strip()
    if token:
        try:
            raw_posts.extend(fetch_from_x_api(token))
        except Exception as exc:
            print(f"[WARN] X API fetch failed: {exc}")

    raw_posts.extend(crawl_google_rss())
    raw_posts.extend(crawl_media_outlets(max_per_page=8))
    raw_posts.extend(crawl_saps_statements(max_items=25))
    raw_posts.extend(_normalize_extra_rss(crawl_sars_releases(max_items=15)))
    raw_posts.extend(_normalize_extra_rss(crawl_bing_rss(max_per_feed=15)))
    raw_posts.extend(fetch_from_local_feed())

    saved = 0
    enrich_budget = [50]
    for post in raw_posts:
        src_url = (post.get("source_url") or "").strip()
        if src_url and enrich_budget[0] > 0 and (not post.get("image_url") or len(post.get("text", "")) < 220):
            enrich_budget[0] -= 1
            body, imgs = _fetch_article_body_and_images(src_url)
            if body:
                post["text"] = f"{post.get('text', '')}. {body}".strip()
            if imgs and not post.get("image_url"):
                post["image_url"] = imgs[0]
                post["gallery"] = imgs[:3]

        parsed = parse_post(post)
        if not parsed:
            continue
        if upsert_incident(parsed):
            saved += 1
    return saved


if __name__ == "__main__":
    count = run_ingestion()
    print(f"[OK] Ingested/updated {count} incidents.")
