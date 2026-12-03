"""Music player: decodes a stream or file with ffmpeg and sends 48 kHz PCM to a device's music
channel in real time. Speech (TTS, cues) uses a separate channel, and devices duck the music
while JARVIS listens or speaks.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
from typing import Any

from ...voice.audio import SPEAKER_RATE, AudioClip, ffmpeg_available
from .sources import LocalLibrary, MusicSourceError, Track, find_station, latest_episode

log = logging.getLogger("jarvis.music")
CHUNK_SECONDS = 0.1
CHUNK_BYTES = int(SPEAKER_RATE * CHUNK_SECONDS) * 2


class MusicPlayer:
    def __init__(self, rt):
        self.rt = rt
        self.spotify_active = False  # the last "play" went to Spotify Connect
        self.state = "stopped"     # stopped | playing | paused
        self.current: Track | None = None
        self.queue: list[Track] = []
        self.history: list[Track] = []
        self.shuffle = False
        self.repeat = False
        self.device_id: str | None = None
        self._task: asyncio.Task | None = None
        self._proc: asyncio.subprocess.Process | None = None
        self._library: LocalLibrary | None = None

    @property
    def library(self) -> LocalLibrary:
        paths = self.rt.config.music.library_paths
        if self._library is None or [str(p) for p in self._library.paths] != paths:
            self._library = LocalLibrary(paths)
        return self._library

    # ------------------------------------------------------------------ resolve
    async def resolve(self, query: str | None, source: str | None, kind: str | None) -> list[Track]:
        cfg = self.rt.config.music
        if source == "spotify":
            raise MusicSourceError("Spotify isn't linked yet. The owner can link a Spotify Premium account in the "
                                   "Control Centre; until then I can play radio, podcasts or your local music.")
        if source == "podcast" or kind == "podcast":
            return [await latest_episode(query or "", cfg.podcasts)]
        if source == "radio" or kind == "station":
            return [await find_station(query or "", [s.model_dump() for s in cfg.favourite_stations],
                                       self.rt.config.general.location.country_code)]
        if source == "local" or cfg.library_paths:
            tracks = await asyncio.to_thread(self.library.search, query, kind)
            if tracks:
                return tracks
            if source == "local":
                raise MusicSourceError(f"I couldn't find {query} in your music library." if query
                                       else "Your music library is empty.")
        if not query:
            favs = cfg.favourite_stations
            if favs:
                return [Track(favs[0].name, "radio", favs[0].url, live=True)]
            return [await find_station("bbc radio 2", [], "GB")]
        # Free-text query with no library match: try it as a radio station name.
        return [await find_station(query, [s.model_dump() for s in cfg.favourite_stations],
                                   self.rt.config.general.location.country_code)]

    # ------------------------------------------------------------------ control
    async def play(self, query: str | None = None, source: str | None = None, kind: str | None = None,
                   device_id: str | None = None) -> Track:
        if not ffmpeg_available():
            raise MusicSourceError("Music playback needs ffmpeg on the JARVIS host, and it isn't installed.")
        target = self._device(device_id)
        tracks = await self.resolve(query, source, kind)
        if self.shuffle:
            random.shuffle(tracks)
        await self.stop()
        self.device_id = target.id
        self.current, self.queue = tracks[0], tracks[1:]
        self._start()
        return self.current

    def _device(self, device_id: str | None):
        devices = self.rt.devices
        dev = devices.get(device_id) if device_id else None
        if dev is None or not dev.has("speaker"):
            speakers = devices.speakers()
            dev = speakers[0].device if speakers else None
        if dev is None:
            raise MusicSourceError("There's no speaker connected to play music on.")
        return dev

    def _start(self) -> None:
        self.state = "playing"
        self._task = asyncio.create_task(self._run(self.current))
        self.rt.events.publish_nowait("music.playing", {"track": self.current.to_dict(), "device_id": self.device_id})

    async def _run(self, track: Track) -> None:
        dev = self.rt.devices.get(self.device_id)
        if dev is None:
            self.state = "stopped"
            return
        pipe = self.rt.devices.pipeline(dev.id)
        if pipe:
            await pipe.led("music")
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-re"]
        if track.live:
            cmd += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
        cmd += ["-i", track.uri, "-vn", "-f", "s16le", "-ac", "1", "-ar", str(SPEAKER_RATE), "-"]
        try:
            self._proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE,
                                                              stderr=asyncio.subprocess.PIPE)
            assert self._proc.stdout is not None
            while True:
                data = await self._proc.stdout.read(CHUNK_BYTES)
                if not data:
                    break
                await dev.play_audio(AudioClip(data, SPEAKER_RATE), channel="music")
            await dev.end_stream("music")
            rc = await self._proc.wait()
            if rc not in (0, None) and self.state == "playing":
                err = (await self._proc.stderr.read()).decode(errors="replace")[-300:] if self._proc.stderr else ""
                log.warning("playback of %s ended with ffmpeg exit %s: %s", track.title, rc, err)
                self.rt.events.publish_nowait("music.error", {"track": track.to_dict(), "error": err})
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("music playback failed")
        finally:
            await self._kill()
        if self.state == "playing":
            await self._advance()

    async def _advance(self) -> None:
        if self.current:
            self.history.append(self.current)
        if self.repeat and self.current and not self.current.live:
            self.queue.append(self.current)
        if self.queue:
            self.current = self.queue.pop(0)
            self._start()
        else:
            self.state = "stopped"
            self.current = None
            pipe = self.rt.devices.pipeline(self.device_id)
            if pipe and pipe.state == "idle":
                await pipe.led("standby")
            self.rt.events.publish_nowait("music.stopped", {})

    async def _kill(self) -> None:
        proc, self._proc = self._proc, None
        if proc and proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(Exception):
                await proc.wait()

    async def _cancel_task(self) -> None:
        task, self._task = self._task, None
        if task and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        await self._kill()

    async def stop(self) -> None:
        was = self.state
        self.state = "stopped"
        await self._cancel_task()
        if self.device_id and (dev := self.rt.devices.get(self.device_id)):
            await dev.stop_audio("music")
            pipe = self.rt.devices.pipeline(dev.id)
            if pipe and pipe.state == "idle" and was != "stopped":
                await pipe.led("standby")
        if was != "stopped":
            self.rt.events.publish_nowait("music.stopped", {})

    async def pause(self) -> bool:
        if self.state != "playing":
            return False
        self.state = "paused"
        await self._cancel_task()
        if self.device_id and (dev := self.rt.devices.get(self.device_id)):
            await dev.stop_audio("music")
        return True

    async def resume(self) -> bool:
        if self.state != "paused" or not self.current:
            return False
        # Live radio resumes "now"; files restart from the beginning (seeking is on the roadmap).
        self._start()
        return True

    async def next(self) -> Track | None:
        if not self.queue:
            return None
        await self._cancel_task()
        self.state = "playing"
        if self.current:
            self.history.append(self.current)
        self.current = self.queue.pop(0)
        self._start()
        return self.current

    async def previous(self) -> Track | None:
        if not self.history:
            return None
        await self._cancel_task()
        if self.current:
            self.queue.insert(0, self.current)
        self.current = self.history.pop()
        self._start()
        return self.current

    def status_summary(self) -> dict[str, Any]:
        return {"state": self.state, "current": self.current.to_dict() if self.current else None,
                "queue": len(self.queue), "shuffle": self.shuffle, "repeat": self.repeat, "device_id": self.device_id,
                "ffmpeg": ffmpeg_available()}

    async def close(self) -> None:
        await self.stop()
