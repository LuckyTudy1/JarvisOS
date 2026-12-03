"""Weather, news and factual look-ups."""

from __future__ import annotations

from ..integrations.news import NewsError
from ..integrations.search import SearchError
from ..integrations.weather import WeatherError
from .base import Reply, SkillContext, skill


@skill("weather.query")
async def weather(ctx: SkillContext) -> Reply:
    try:
        res = await ctx.rt.weather.answer(ctx.slots.get("day", "today"), ctx.slots.get("aspect", "general"),
                                          ctx.slots.get("location"))
    except WeatherError as exc:
        return Reply(str(exc), error=True)
    return Reply(res["speech"], data={"place": res["place"], "attribution": res["attribution"]})


@skill("news.headlines")
async def news(ctx: SkillContext) -> Reply:
    count = 3 if ctx.source == "voice" else None
    try:
        res = await ctx.rt.news.briefing(ctx.slots.get("category", "general"), count)
    except NewsError as exc:
        return Reply(str(exc), error=True)
    return Reply(res["speech"], data={"headlines": res["headlines"]})


@skill("search.query")
async def search(ctx: SkillContext) -> Reply:
    if not ctx.rt.config.integrations.search_enabled:
        return Reply("Web look-ups are switched off in settings.")
    try:
        res = await ctx.rt.search.lookup(ctx.slots["query"])
    except SearchError as exc:
        return Reply(str(exc), error=True)
    return Reply(res["speech"], data={k: res.get(k) for k in ("title", "url", "source", "licence")})
