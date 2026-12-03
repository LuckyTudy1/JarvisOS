"""Volume and music playback."""

from __future__ import annotations

from ..integrations.music.sources import MusicSourceError
from .base import Reply, SkillContext, skill


def _device(ctx: SkillContext):
    dev = ctx.rt.devices.get(ctx.device_id) if ctx.device_id else None
    if dev is None:
        speakers = ctx.rt.devices.speakers()
        dev = speakers[0].device if speakers else None
    return dev


@skill("volume.set", "volume.up", "volume.down", "volume.query", permission="music.control")
async def volume(ctx: SkillContext) -> Reply:
    dev = _device(ctx)
    if dev is None:
        return Reply("There's no speaker connected.")
    name = ctx.intent.name
    if name == "volume.query":
        return Reply(f"The volume is {dev.volume} percent.")
    if name == "volume.set":
        level = ctx.slots["level"]
    else:
        level = dev.volume + (10 if name == "volume.up" else -10)
    await dev.set_volume(level)
    ctx.rt.events.publish_nowait("device.volume", {"device_id": dev.id, "level": dev.volume})
    if name == "volume.set":
        return Reply(f"Volume {dev.volume} percent.")
    return Reply("", data={"volume": dev.volume})  # a confirmation tone is enough


def _spotify(ctx: SkillContext):
    reg = getattr(ctx.rt, "integrations", None)
    sp = reg.get("spotify") if reg else None
    return sp if sp is not None and sp.configured() else None


async def _spotify_call(ctx: SkillContext, coro_fn) -> Reply:
    from ..integrations.oauth import OAuthError
    from ..integrations.spotify import SpotifyError

    try:
        return Reply(await coro_fn())
    except (SpotifyError, OAuthError) as exc:
        return Reply(str(exc), error=True)


def _spotify_in_control(ctx: SkillContext) -> bool:
    return bool(getattr(ctx.rt.music, "spotify_active", False)) and ctx.rt.music.state == "stopped" \
        and _spotify(ctx) is not None


@skill("music.play", permission="music.control")
async def play(ctx: SkillContext) -> Reply:
    source = ctx.slots.get("source")
    sp = _spotify(ctx)
    if sp is not None and (source == "spotify" or (source is None and ctx.rt.config.music.default_source == "spotify")):
        await ctx.rt.music.stop()
        ctx.rt.music.spotify_active = True
        return await _spotify_call(ctx, lambda: sp.play(ctx.slots.get("query"), ctx.slots.get("kind")))
    ctx.rt.music.spotify_active = False
    try:
        track = await ctx.rt.music.play(ctx.slots.get("query"), ctx.slots.get("source"), ctx.slots.get("kind"),
                                        ctx.device_id)
    except MusicSourceError as exc:
        return Reply(str(exc), error=True)
    if track.source == "radio":
        return Reply(f"Playing {track.title}.", data={"track": track.to_dict()})
    if track.source == "podcast":
        return Reply(f"Playing the latest episode of {track.artist}: {track.title}.", data={"track": track.to_dict()})
    return Reply(f"Playing {track.describe()}.", data={"track": track.to_dict()})


@skill("music.pause", permission="music.control")
async def pause(ctx: SkillContext) -> Reply:
    if _spotify_in_control(ctx):
        return await _spotify_call(ctx, lambda: _spotify(ctx).control("pause"))
    return Reply("") if await ctx.rt.music.pause() else Reply("Nothing's playing.")


@skill("music.resume", permission="music.control")
async def resume(ctx: SkillContext) -> Reply:
    if _spotify_in_control(ctx):
        return await _spotify_call(ctx, lambda: _spotify(ctx).control("resume"))
    return Reply("") if await ctx.rt.music.resume() else Reply("There's nothing to resume.")


@skill("music.stop", permission="music.control")
async def stop(ctx: SkillContext) -> Reply:
    await ctx.rt.music.stop()
    return Reply("")


@skill("music.next", "music.previous", permission="music.control")
async def skip(ctx: SkillContext) -> Reply:
    player = ctx.rt.music
    if _spotify_in_control(ctx):
        return await _spotify_call(ctx, lambda: _spotify(ctx).control(ctx.intent.name.split(".")[1]))
    if player.current and player.current.live:
        return Reply("You can't skip on live radio.")
    track = await (player.next() if ctx.intent.name == "music.next" else player.previous())
    if track is None:
        return Reply("There's nothing to skip to." if ctx.intent.name == "music.next" else "There's no previous track.")
    return Reply(f"Playing {track.describe()}.")


@skill("music.now_playing", permission="music.control")
async def now_playing(ctx: SkillContext) -> Reply:
    if _spotify_in_control(ctx):
        return await _spotify_call(ctx, lambda: _spotify(ctx).now_playing())
    cur = ctx.rt.music.current
    if not cur or ctx.rt.music.state == "stopped":
        return Reply("Nothing's playing at the moment.")
    if cur.source == "radio":
        return Reply(f"This is {cur.title}. Live radio streams don't tell me the song title.")
    return Reply(f"This is {cur.describe()}.")


@skill("music.shuffle", "music.repeat", permission="music.control")
async def modes(ctx: SkillContext) -> Reply:
    on = bool(ctx.slots.get("on", True))
    if ctx.intent.name == "music.shuffle":
        ctx.rt.music.shuffle = on
        return Reply(f"Shuffle {'on' if on else 'off'}.")
    ctx.rt.music.repeat = on
    return Reply(f"Repeat {'on' if on else 'off'}.")
