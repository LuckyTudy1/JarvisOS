"""Free music sources: internet radio (Radio Browser directory), the local music library and
podcasts (RSS). Spotify is handled separately (spotify.py) because it needs a Premium account.
"""

from __future__ import annotations

import os
import random
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..http import HttpError, get_bytes, get_json

AUDIO_EXT = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wav"}
RADIO_BROWSER = "https://all.api.radio-browser.info/json/stations/search"
# Spoken shorthand -> the station name to look up in the Radio Browser directory.
STATION_ALIASES = {"radio 1": "bbc radio 1", "radio one": "bbc radio 1", "radio 2": "bbc radio 2",
                   "radio two": "bbc radio 2", "radio 4": "bbc radio 4", "radio four": "bbc radio 4",
                   "6 music": "bbc radio 6 music", "six music": "bbc radio 6 music",
                   "radio 6": "bbc radio 6 music"}


@dataclass
class Track:
    title: str
    source: str                 # radio | local | podcast | spotify
    uri: str                    # stream URL or file path
    artist: str | None = None
    album: str | None = None
    live: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def describe(self) -> str:
        if self.source == "radio":
            return self.title
        if self.artist:
            return f"{self.title} by {self.artist}"
        return self.title

    def to_dict(self) -> dict[str, Any]:
        return {"title": self.title, "artist": self.artist, "album": self.album, "source": self.source,
                "live": self.live, "uri": self.uri if self.source != "local" else os.path.basename(self.uri)}


class MusicSourceError(Exception):
    pass


# ---------------------------------------------------------------------------- radio
async def find_station(query: str, favourites: list[dict[str, str]], country_code: str = "GB") -> Track:
    q = re.sub(r"\b(the|radio station|station|on the radio)\b", " ", query.lower())
    q = re.sub(r"\s+", " ", q).strip()
    for fav in favourites:
        if fav["name"].lower() == q or q in fav["name"].lower():
            return Track(fav["name"], "radio", fav["url"], live=True)
    q = STATION_ALIASES.get(q, q)
    if not q:
        raise MusicSourceError("Which station would you like?")
    try:
        data = await get_json(RADIO_BROWSER, {"name": q, "order": "clickcount", "reverse": "true", "limit": 10,
                                              "hidebroken": "true"})
    except HttpError as exc:
        raise MusicSourceError(f"I can't search for radio stations right now ({exc}).") from exc
    if not data:
        raise MusicSourceError(f"I couldn't find a station called {query}.")
    data.sort(key=lambda s: (s.get("countrycode") != country_code, -(s.get("clickcount") or 0)))
    s = data[0]
    return Track(s.get("name", query).strip(), "radio", s.get("url_resolved") or s["url"], live=True,
                 extra={"homepage": s.get("homepage"), "codec": s.get("codec"), "bitrate": s.get("bitrate"),
                        "directory": "radio-browser.info"})


# ---------------------------------------------------------------------------- local library
class LocalLibrary:
    def __init__(self, paths: list[str], max_files: int = 20000):
        self.paths = [Path(p).expanduser() for p in paths]
        self.max_files = max_files
        self.tracks: list[Track] = []

    def scan(self) -> int:
        tracks = []
        for root in self.paths:
            if not root.is_dir():
                continue
            for dirpath, _dirs, files in os.walk(root):
                for f in sorted(files):
                    p = Path(dirpath) / f
                    if p.suffix.lower() in AUDIO_EXT:
                        tracks.append(_track_from_path(p, root))
                        if len(tracks) >= self.max_files:
                            break
        self.tracks = tracks
        return len(tracks)

    def search(self, query: str | None, kind: str | None = None) -> list[Track]:
        if not self.tracks:
            self.scan()
        if not query:
            items = self.tracks[:]
            random.shuffle(items)
            return items
        words = [w for w in re.findall(r"\w+", query.lower()) if w not in ("by", "the", "song", "music", "some")]
        scored = []
        for t in self.tracks:
            hay = " ".join(filter(None, [t.title, t.artist, t.album])).lower()
            score = sum(1 for w in words if w in hay)
            if kind == "artist" and t.artist and query.lower() in t.artist.lower():
                score += 5
            if kind == "album" and t.album and query.lower() in t.album.lower():
                score += 5
            if score:
                scored.append((score, t))
        scored.sort(key=lambda x: -x[0])
        best = scored[0][0] if scored else 0
        return [t for s, t in scored if s == best]


def _track_from_path(p: Path, root: Path) -> Track:
    stem = re.sub(r"^\d+[\s._-]+", "", p.stem).replace("_", " ")
    artist = album = None
    if " - " in stem:
        artist, stem = (x.strip() for x in stem.split(" - ", 1))
    rel = p.relative_to(root).parts
    if len(rel) >= 3:
        artist = artist or rel[-3]
        album = rel[-2]
    elif len(rel) == 2:
        album = rel[0]
    return Track(stem, "local", str(p), artist=artist, album=album)


# ---------------------------------------------------------------------------- podcasts
async def latest_episode(name: str, feeds: dict[str, str]) -> Track:
    match = next((k for k in feeds if k.lower() == name.lower()), None) or \
        next((k for k in feeds if name.lower() in k.lower()), None)
    if not match:
        raise MusicSourceError(f"I don't have a podcast called {name}. Add its RSS feed in the Control Centre.")
    try:
        raw = await get_bytes(feeds[match], timeout=15, max_bytes=8_000_000)
    except HttpError as exc:
        raise MusicSourceError(f"I couldn't fetch the {match} podcast feed ({exc}).") from exc
    if b"<!ENTITY" in raw[:4096]:
        raise MusicSourceError("That podcast feed was rejected.")
    root = ET.fromstring(raw)
    for item in root.iter("item"):
        enc = item.find("enclosure")
        if enc is not None and enc.get("url"):
            return Track((item.findtext("title") or "Latest episode").strip(), "podcast", enc.get("url"),
                         artist=match)
    raise MusicSourceError(f"The {match} feed has no playable episodes.")
