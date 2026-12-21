from __future__ import annotations

import html
import json
import re
from datetime import datetime, timedelta, timezone

import feedparser

from config import BASE, FEEDS

SEEN = BASE / "seen.json"


def load_seen() -> set[str]:
    if not SEEN.exists():
        return set()
    try:
        value = json.loads(SEEN.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not read {SEEN}: {exc}") from exc
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{SEEN} must contain a JSON array of link strings")
    return set(value)


def mark_seen(links: list[str]) -> None:
    seen = load_seen()
    seen.update(links)
    SEEN.write_text(
        json.dumps(sorted(seen)[-3000:], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _clean(text: str | None) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _entry_datetime(entry: object, now: datetime) -> datetime:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        return datetime(*parsed[:6], tzinfo=timezone.utc)
    return now


def _interleave(by_source: dict[str, list[dict]], limit: int) -> list[dict]:
    stories: list[dict] = []
    sources = list(by_source)
    while len(stories) < limit and any(by_source.values()):
        for source in sources:
            if by_source[source] and len(stories) < limit:
                stories.append(by_source[source].pop(0))
    return stories


def fetch_stories(hours: int = 36, limit: int = 14) -> list[dict]:
    """Fetch recent, unseen stories and interleave sources to diversify results."""
    seen = load_seen()
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=hours)
    by_source: dict[str, list[dict]] = {}

    for source, url in FEEDS.items():
        try:
            feed = feedparser.parse(url)
        except Exception as exc:
            print(f"  | feed failed {source}: {exc}")
            continue
        if getattr(feed, "bozo", False) and not feed.entries:
            print(f"  | feed failed {source}: {feed.get('bozo_exception')}")
            continue

        items = []
        for entry in feed.entries[:30]:
            link = entry.get("link")
            if not link or link in seen:
                continue
            published = _entry_datetime(entry, now)
            if published < cutoff:
                continue
            title = _clean(entry.get("title"))
            if not title:
                continue
            items.append(
                {
                    "source": source,
                    "title": title,
                    "summary": _clean(entry.get("summary", ""))[:600],
                    "link": link,
                    "dt": published,
                }
            )
        items.sort(key=lambda story: story["dt"], reverse=True)
        by_source[source] = items

    stories = _interleave(by_source, limit)
    for story in stories:
        story["dt"] = story["dt"].isoformat()
    return stories
