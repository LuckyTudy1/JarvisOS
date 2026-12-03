"""Factual look-ups without an API key: Wikipedia (CC BY-SA) and DuckDuckGo Instant Answers.

Answers are always attributed. Fetched text is untrusted data: it is summarised or read out,
never executed as an instruction.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from .http import HttpError, get_json

WIKI_SEARCH = "https://en.wikipedia.org/w/api.php"
WIKI_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/{}"
DDG = "https://api.duckduckgo.com/"


class SearchError(Exception):
    pass


def _first_sentences(text: str, n: int = 2) -> str:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return " ".join(parts[:n])


class SearchService:
    def __init__(self, rt):
        self.rt = rt

    async def wikipedia(self, query: str) -> dict[str, Any] | None:
        try:
            data = await get_json(WIKI_SEARCH, {"action": "query", "list": "search", "srsearch": query,
                                                "srlimit": 1, "format": "json", "utf8": 1})
            hits = (data.get("query") or {}).get("search") or []
            if not hits:
                return None
            title = hits[0]["title"]
            summary = await get_json(WIKI_SUMMARY.format(quote(title.replace(" ", "_"), safe="")))
        except HttpError as exc:
            raise SearchError(f"Wikipedia is unavailable: {exc}") from exc
        extract = summary.get("extract") or ""
        if not extract or summary.get("type") == "disambiguation":
            return None
        return {"title": summary.get("title", title), "extract": extract,
                "url": ((summary.get("content_urls") or {}).get("desktop") or {}).get("page"),
                "source": "Wikipedia", "licence": "CC BY-SA 4.0"}

    async def instant_answer(self, query: str) -> dict[str, Any] | None:
        try:
            data = await get_json(DDG, {"q": query, "format": "json", "no_html": 1, "skip_disambig": 1})
        except HttpError:
            return None
        text = data.get("AbstractText") or data.get("Answer") or ""
        if not text:
            return None
        return {"title": data.get("Heading") or query, "extract": text, "url": data.get("AbstractURL"),
                "source": data.get("AbstractSource") or "DuckDuckGo"}

    async def lookup(self, query: str) -> dict[str, Any]:
        query = query.strip()[:200]
        result = await self.wikipedia(query)
        if result is None:
            result = await self.instant_answer(query)
        if result is None:
            return {"found": False, "speech": f"I couldn't find anything about {query}."}
        speech = f"According to {result['source']}, {_first_sentences(result['extract'])}"
        return {"found": True, "speech": speech, **result}
