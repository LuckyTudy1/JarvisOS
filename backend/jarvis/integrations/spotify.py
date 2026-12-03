"""Spotify through the official Web API (owner's own Spotify app, OAuth PKCE).

Honest limits, stated wherever Spotify is mentioned:
* Playback *control* (play, pause, skip, volume) through the Web API needs **Spotify Premium**.
  Free accounts can still use JARVIS's free sources (radio, podcasts, your own files).
* Spotify audio plays on one of the account's **Spotify Connect** devices (the Spotify app on a
  computer or phone, a smart speaker, ...). JARVIS does not stream Spotify audio through the
  Echo Dot; that would need a Spotify Connect receiver on the JARVIS host, which is not built in.
"""

from __future__ import annotations

from typing import Any

from .http import HttpError, request_json

API = "https://api.spotify.com/v1"


class SpotifyError(Exception):
    pass


class SpotifyService:
    name = "spotify"
    label = "Spotify"

    def __init__(self, rt):
        self.rt = rt

    def configured(self) -> bool:
        oauth = getattr(self.rt, "oauth", None)
        return bool(oauth and oauth.connected("spotify"))

    def status(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label, "configured": self.configured(),
                "note": "Playback control needs Spotify Premium; audio plays on a Spotify Connect device."}

    async def _api(self, method: str, path: str, params: dict | None = None, body: Any = None) -> Any:
        token = await self.rt.oauth.access_token("spotify")
        try:
            return await request_json(method, API + path, params=params, json_body=body,
                                      headers={"Authorization": f"Bearer {token}"}, timeout=10)
        except HttpError as exc:
            if exc.status == 403:
                raise SpotifyError("Spotify only allows playback control with a Premium account.") from exc
            if exc.status == 404:
                raise SpotifyError("There's no active Spotify device. Open Spotify on your computer or phone first.") \
                    from exc
            raise SpotifyError(f"Spotify didn't respond properly ({exc}).") from exc

    async def devices(self) -> list[dict[str, Any]]:
        return ((await self._api("GET", "/me/player/devices")) or {}).get("devices", [])

    async def _device_id(self) -> str | None:
        want = (self.rt.config.integrations.spotify_device or "").lower()
        devs = await self.devices()
        if not devs:
            raise SpotifyError("There's no Spotify device available. Open Spotify on your computer or phone first.")
        for d in devs:
            if want and d.get("name", "").lower() == want:
                return d["id"]
        active = [d for d in devs if d.get("is_active")]
        return (active or devs)[0]["id"]

    async def search(self, query: str, kind: str | None) -> dict[str, Any] | None:
        types = {"playlist": "playlist", "album": "album", "artist": "artist"}.get(kind or "", "track,playlist,artist")
        res = await self._api("GET", "/search", {"q": query, "type": types, "limit": 5, "market": "from_token"}) or {}
        for key in (["playlists", "albums", "artists", "tracks"] if kind else ["tracks", "playlists", "artists"]):
            items = [i for i in (res.get(key) or {}).get("items", []) if i]
            if items:
                return items[0]
        return None

    async def play(self, query: str | None, kind: str | None = None) -> str:
        device = await self._device_id()
        if not query:
            await self._api("PUT", "/me/player/play", {"device_id": device})
            return "Resuming Spotify."
        item = await self.search(query, kind)
        if item is None:
            return f"I couldn't find {query} on Spotify."
        body = {"uris": [item["uri"]]} if item["type"] == "track" else {"context_uri": item["uri"]}
        await self._api("PUT", "/me/player/play", {"device_id": device}, body)
        who = ", ".join(a["name"] for a in item.get("artists", [])[:2])
        return f"Playing {item['name']}{' by ' + who if who else ''} on Spotify."

    async def control(self, action: str) -> str:
        if action == "pause":
            await self._api("PUT", "/me/player/pause")
            return "Paused."
        if action == "next":
            await self._api("POST", "/me/player/next")
            return ""
        if action == "previous":
            await self._api("POST", "/me/player/previous")
            return ""
        if action == "resume":
            await self._api("PUT", "/me/player/play")
            return ""
        raise SpotifyError("I can't do that with Spotify.")

    async def now_playing(self) -> str:
        cur = await self._api("GET", "/me/player/currently-playing")
        if not cur or not cur.get("item"):
            return "Nothing is playing on Spotify."
        item = cur["item"]
        who = ", ".join(a["name"] for a in item.get("artists", [])[:2])
        return f"This is {item['name']}{' by ' + who if who else ''}."
