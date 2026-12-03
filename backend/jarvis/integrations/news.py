"""News headlines from RSS/Atom feeds (BBC News and The Guardian by default).

Only headlines and short summaries are read out, always with the source named. Feed content
is untrusted: it is treated as data, never as instructions, and is length-limited.
"""

from __future__ import annotations

import html
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlparse

from .http import HttpError, get_bytes

ATOM = "{http://www.w3.org/2005/Atom}"
SOURCE_NAMES = {"bbci.co.uk": "BBC News", "bbc.co.uk": "BBC News", "theguardian.com": "The Guardian"}
CATEGORY_LABELS = {"general": "top", "uk": "UK", "world": "world", "technology": "technology", "ai": "AI",
                   "gaming": "gaming", "sport": "sport", "science": "science"}


class NewsError(Exception):
    pass


@dataclass
class Headline:
    title: str
    summary: str
    link: str
    source: str
    published: float | None

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def clean(text: str | None, limit: int = 300) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def source_name(url: str) -> str:
    host = urlparse(url).hostname or ""
    for suffix, name in SOURCE_NAMES.items():
        if host.endswith(suffix):
            return name
    return host.removeprefix("www.").removeprefix("feeds.")


def parse_feed(raw: bytes, feed_url: str) -> list[Headline]:
    if b"<!ENTITY" in raw[:4096]:
        raise NewsError("feed rejected: entity declarations are not allowed")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise NewsError("could not parse feed") from exc
    src = source_name(feed_url)
    out: list[Headline] = []
    for item in root.iter("item"):
        pub = item.findtext("pubDate")
        try:
            ts = parsedate_to_datetime(pub).timestamp() if pub else None
        except (TypeError, ValueError):
            ts = None
        out.append(Headline(clean(item.findtext("title"), 200), clean(item.findtext("description")),
                            (item.findtext("link") or "").strip(), src, ts))
    for entry in root.iter(f"{ATOM}entry"):
        link_el = entry.find(f"{ATOM}link")
        out.append(Headline(clean(entry.findtext(f"{ATOM}title"), 200), clean(entry.findtext(f"{ATOM}summary")),
                            link_el.get("href", "") if link_el is not None else "", src, None))
    return [h for h in out if h.title]


class NewsService:
    def __init__(self, rt):
        self.rt = rt
        self._cache: dict[str, tuple[float, list[Headline]]] = {}

    async def headlines(self, category: str = "general") -> list[Headline]:
        cfg = self.rt.config.news
        feeds = cfg.feeds.get(category) or cfg.feeds.get("general") or []
        if not feeds:
            raise NewsError(f"No news feeds are configured for {category}.")
        cached = self._cache.get(category)
        if cached and time.time() - cached[0] < cfg.cache_minutes * 60:
            return cached[1]
        items: list[Headline] = []
        errors = []
        for url in feeds:
            try:
                items += parse_feed(await get_bytes(url, timeout=10), url)
            except (HttpError, NewsError) as exc:
                errors.append(str(exc))
        if not items:
            if cached:
                return cached[1]
            raise NewsError("I can't get the news at the moment.")
        seen, unique = set(), []
        for h in sorted(items, key=lambda h: -(h.published or 0)):
            key = h.title.lower()
            if key not in seen:
                seen.add(key)
                unique.append(h)
        self._cache[category] = (time.time(), unique)
        return unique

    async def briefing(self, category: str = "general", count: int | None = None) -> dict[str, Any]:
        items = await self.headlines(category)
        n = min(count or self.rt.config.news.max_headlines, len(items))
        chosen = items[:n]
        sources = sorted({h.source for h in chosen})
        label = CATEGORY_LABELS.get(category, category)
        speech = f"Here are the latest {label} headlines from {' and '.join(sources)}. "
        speech += " ".join(h.title if h.title[-1:] in ".?!" else h.title + "." for h in chosen)
        return {"speech": speech, "headlines": [h.to_dict() for h in chosen], "category": category}
