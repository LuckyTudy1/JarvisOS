"""Factual look-ups without an API key: Wikipedia (CC BY-SA) and DuckDuckGo Instant Answers.

Answers are always attributed. Fetched text is untrusted data: it is summarised or read out,
never executed as an instruction.
"""

from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import quote

from .http import HttpError, get_json

WIKI_SEARCH = "https://en.wikipedia.org/w/api.php"
WIKI_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/{}"
DDG = "https://api.duckduckgo.com/"


# An article that mentions under half of the look-up's words is more likely to mislead than to help.
MIN_RELEVANCE = 0.5
_STOP = frozenset("a an the of to on in at by as or is it and for from with into between are was were do does did "
                  "have has who what when where which why how tell me about".split())
_ALIASES = {"uk": r"uk|united kingdom|britain|british", "kingdom": r"kingdom|uk|britain|british", "britain": r"britain|british|united kingdom|uk",
            "us": r"us|usa|united states|american", "usa": r"us|usa|united states|american",
            "tallest": r"tallest|highest", "highest": r"highest|tallest", "biggest": r"biggest|largest",
            "largest": r"largest|biggest"}


class SearchError(Exception):
    pass


def relevance(query: str, text: str) -> float:
    """The share of the query's words that appear in text, with a rough stem match ("bones" finds "bone")."""
    terms = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if w not in _STOP]
    if not terms:
        return 0.0
    text = text.lower()
    found = sum(1 for w in terms if re.search(rf"\b(?:{_ALIASES[w]})\b" if w in _ALIASES  # "uk" isn't "ukraine"
                                              else rf"\b{re.escape(w[:max(4, len(w) - 2)])}", text))
    return found / len(terms)


# A film, book or TV series named after the subject often outranks the subject itself.
_A_WORK = re.compile(r"\((?:[^)]*\b)?(?:film|book|novel|novella|miniseries|tv series|series|album|song|band|play|"
                     r"musical|opera|episode|video game|disambiguation)\)$", re.I)


def _hit_score(query: str, hit: dict[str, Any]) -> float:
    score = relevance(query, f"{hit['title']} {_plain(hit.get('snippet', ''))}")
    return score - 0.5 if _A_WORK.search(hit["title"]) else score


def _plain(snippet: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", snippet or ""))


def _first_sentences(text: str, n: int = 2) -> str:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return " ".join(parts[:n])


class SearchService:
    def __init__(self, rt):
        self.rt = rt

    async def wikipedia(self, query: str) -> dict[str, Any] | None:
        try:
            data = await get_json(WIKI_SEARCH, {"action": "query", "list": "search", "srsearch": query,
                                                "srlimit": 3, "srprop": "snippet", "format": "json", "utf8": 1})
            hits = (data.get("query") or {}).get("search") or []
            if not hits:
                return None
            # Wikipedia's first hit for a question is often a near miss ("longest river in uk" finds a region).
            # Keep it if its title and snippet mention most of the query; otherwise take whichever of the top
            # three mentions the most (on a tie, Wikipedia's order).
            best = hits[0] if _hit_score(query, hits[0]) >= 0.75 else max(hits, key=lambda h: _hit_score(query, h))
            title = best["title"]
            summary = await get_json(WIKI_SUMMARY.format(quote(title.replace(" ", "_"), safe="")))
        except HttpError as exc:
            raise SearchError(f"Wikipedia is unavailable: {exc}") from exc
        extract = summary.get("extract") or ""
        if not extract or summary.get("type") == "disambiguation":
            return None
        # The search snippet is the passage that matched, which often holds the answer when the summary
        # (the article's opening) doesn't: "Tallest mountain: Ben Nevis, 1,345 metres".
        excerpt = _plain(best.get("snippet", "")).strip()
        if relevance(query, f"{summary.get('title', title)} {extract} {excerpt}") < MIN_RELEVANCE:
            return None
        return {"title": summary.get("title", title), "extract": extract, "excerpt": excerpt,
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
