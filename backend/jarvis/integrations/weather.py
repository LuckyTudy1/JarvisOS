"""Weather from Open-Meteo (free, no API key; data CC BY 4.0, attribution "Weather data by Open-Meteo.com").

Forecasts are cached for ``weather.cache_minutes`` and the last good forecast is kept so a
brief outage or rate limit (HTTP 429) still gives an answer, clearly marked as older.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .http import HttpError, get_json

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0)"

# WMO weather interpretation codes
WMO = {
    0: "clear skies", 1: "mainly clear skies", 2: "partly cloudy skies", 3: "overcast skies",
    45: "fog", 48: "freezing fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    56: "light freezing drizzle", 57: "freezing drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
    66: "light freezing rain", 67: "freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow",
    77: "snow grains", 80: "light showers", 81: "showers", 82: "heavy showers", 85: "light snow showers",
    86: "snow showers", 95: "thunderstorms", 96: "thunderstorms with hail", 99: "thunderstorms with heavy hail",
}
KNOWN_PLACES = {  # avoids a geocoding call for the default location
    "london": (51.5072, -0.1276, "London"),
}


class WeatherError(Exception):
    pass


@dataclass
class Place:
    name: str
    latitude: float
    longitude: float
    country: str | None = None


class WeatherService:
    def __init__(self, rt):
        self.rt = rt
        self._cache: dict[tuple, tuple[float, dict]] = {}
        self._geo_cache: dict[str, Place] = {}

    # ------------------------------------------------------------------ location
    async def locate(self, name: str | None) -> Place:
        loc = self.rt.config.general.location
        if not name:
            if loc.latitude is not None and loc.longitude is not None:
                return Place(loc.name, loc.latitude, loc.longitude, loc.country_code)
            name = loc.name
        key = name.lower().strip()
        if key in self._geo_cache:
            return self._geo_cache[key]
        if key in KNOWN_PLACES:
            lat, lon, nm = KNOWN_PLACES[key]
            return Place(nm, lat, lon, "GB")
        try:
            data = await get_json(GEOCODE_URL, {"name": name, "count": 5, "language": "en", "format": "json"})
        except HttpError as exc:
            raise WeatherError(f"I couldn't look up {name}: {exc}") from exc
        results = data.get("results") or []
        if not results:
            raise WeatherError(f"I couldn't find a place called {name}.")
        home_cc = (loc.country_code or "GB").upper()
        results.sort(key=lambda r: (r.get("country_code") != home_cc, -(r.get("population") or 0)))
        r = results[0]
        place = Place(r["name"], r["latitude"], r["longitude"], r.get("country_code"))
        self._geo_cache[key] = place
        return place

    # ------------------------------------------------------------------ forecast
    async def forecast(self, place: Place) -> dict[str, Any]:
        key = (round(place.latitude, 2), round(place.longitude, 2))
        ttl = self.rt.config.weather.cache_minutes * 60
        cached = self._cache.get(key)
        if cached and time.time() - cached[0] < ttl:
            return cached[1]
        params = {
            "latitude": place.latitude, "longitude": place.longitude, "timezone": self.rt.config.general.timezone,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,"
                       "wind_gusts_10m,precipitation",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
                     "precipitation_sum,wind_speed_10m_max,sunrise,sunset,uv_index_max",
            "hourly": "precipitation_probability,temperature_2m",
            "forecast_days": 7,
            "wind_speed_unit": "mph" if self.rt.config.weather.wind_unit == "mph" else "kmh",
        }
        try:
            data = await get_json(FORECAST_URL, params, timeout=10)
        except HttpError as exc:
            if cached:
                stale = dict(cached[1])
                stale["_stale_minutes"] = int((time.time() - cached[0]) / 60)
                return stale
            if exc.status == 429:
                raise WeatherError("The weather service is busy right now. Try again in a minute.") from exc
            raise WeatherError("I can't get the weather at the moment.") from exc
        if "daily" not in data:
            raise WeatherError("The weather service returned an unexpected response.")
        self._cache[key] = (time.time(), data)
        return data

    # ------------------------------------------------------------------ speech
    async def answer(self, day: str = "today", aspect: str = "general", location: str | None = None) -> dict[str, Any]:
        place = await self.locate(location)
        data = await self.forecast(place)
        tz = ZoneInfo(self.rt.config.general.timezone)
        today = datetime.now(tz).date()
        speech = describe(data, place.name, day, aspect, today, self.rt.config.weather.wind_unit)
        if data.get("_stale_minutes"):
            speech += f" (That forecast is from about {data['_stale_minutes']} minutes ago.)"
        return {"speech": speech, "place": place.name, "attribution": ATTRIBUTION, "data": _slim(data)}


def _slim(data: dict) -> dict:
    return {"current": data.get("current"), "daily": data.get("daily")}


def _round(v: float | None) -> int | None:
    return None if v is None else int(round(v))


def _day_index(daily: dict, target: date) -> int | None:
    dates = daily.get("time") or []
    iso = target.isoformat()
    return dates.index(iso) if iso in dates else None


def _target_dates(day: str, today: date) -> list[date]:
    names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    if day in ("today", "now", "tonight"):
        return [today]
    if day == "tomorrow":
        return [today + timedelta(days=1)]
    if day == "weekend":
        sat = today + timedelta(days=(5 - today.weekday()) % 7)
        if today.weekday() == 6:
            return [today]
        return [sat, sat + timedelta(days=1)]
    if day == "week":
        return [today + timedelta(days=i) for i in range(7)]
    if day in names:
        delta = (names.index(day) - today.weekday()) % 7
        return [today + timedelta(days=delta)]
    return [today]


def describe(data: dict, place: str, day: str, aspect: str, today: date, wind_unit: str = "mph") -> str:
    daily = data["daily"]
    cur = data.get("current") or {}
    unit = "miles per hour" if wind_unit == "mph" else "kilometres per hour"
    targets = _target_dates(day, today)
    if day == "now" or (day == "today" and aspect in ("general", "temperature", "feels_like", "humidity") and cur):
        cond = WMO.get(cur.get("weather_code"), "mixed conditions")
        temp, feels = _round(cur.get("temperature_2m")), _round(cur.get("apparent_temperature"))
        i = _day_index(daily, today)
        hi = _round(daily["temperature_2m_max"][i]) if i is not None else None
        lo = _round(daily["temperature_2m_min"][i]) if i is not None else None
        rain = daily["precipitation_probability_max"][i] if i is not None else None
        if aspect == "humidity":
            return f"Humidity in {place} is {cur.get('relative_humidity_2m')} percent."
        if aspect == "feels_like":
            return f"It's {temp} degrees in {place}, but it feels like {feels}."
        s = f"Right now in {place} it's {temp} degrees with {cond}"
        if feels is not None and abs(feels - temp) >= 3:
            s += f", feeling like {feels}"
        s += "."
        if hi is not None and day != "now":
            s += f" Today's high is {hi} and the low {lo} degrees"
            s += f", with a {rain} percent chance of rain." if rain is not None else "."
        return s
    idxs = [i for i in (_day_index(daily, d) for d in targets) if i is not None]
    if not idxs:
        return "I only have a forecast for the next seven days."
    if day == "week":
        hi = max(_round(daily["temperature_2m_max"][i]) for i in idxs)
        lo = min(_round(daily["temperature_2m_min"][i]) for i in idxs)
        wet = [datetime.fromisoformat(daily["time"][i]).strftime("%A") for i in idxs
               if (daily["precipitation_probability_max"][i] or 0) >= 50]
        s = f"This week in {place}, temperatures range from {lo} to {hi} degrees."
        s += f" Rain is likely on {', '.join(wet[:-1]) + ' and ' + wet[-1] if len(wet) > 1 else wet[0]}." if wet \
            else " It looks mostly dry."
        return s
    parts = []
    for i in idxs:
        label = _label(datetime.fromisoformat(daily["time"][i]).date(), today)
        cond = WMO.get(daily["weather_code"][i], "mixed conditions")
        hi, lo = _round(daily["temperature_2m_max"][i]), _round(daily["temperature_2m_min"][i])
        rain = daily["precipitation_probability_max"][i]
        wind = _round(daily["wind_speed_10m_max"][i])
        if aspect == "rain":
            if rain is None:
                parts.append(f"I don't have a rain forecast for {label}.")
            elif rain >= 60:
                parts.append(f"Yes, rain is likely {label} in {place}, about {rain} percent. Take an umbrella.")
            elif rain >= 30:
                parts.append(f"There's a {rain} percent chance of rain {label} in {place}. An umbrella might be wise.")
            else:
                parts.append(f"Rain looks unlikely {label} in {place}, only {rain} percent.")
        elif aspect == "snow":
            snowy = daily["weather_code"][i] in (71, 73, 75, 77, 85, 86)
            parts.append(f"{'Yes, snow is forecast' if snowy else 'No snow is forecast'} {label} in {place}.")
        elif aspect == "wind":
            parts.append(f"Winds {label} in {place} reach about {wind} {unit}.")
        elif aspect == "temperature":
            parts.append(f"{_cap(label)} in {place}: a high of {hi} and a low of {lo} degrees.")
        elif aspect == "sunrise":
            parts.append(f"Sunrise {label} is at {_clock(daily['sunrise'][i])}.")
        elif aspect == "sunset":
            parts.append(f"Sunset {label} is at {_clock(daily['sunset'][i])}.")
        else:
            s = f"{_cap(label)} in {place}: {cond}, with a high of {hi} and a low of {lo} degrees"
            s += f", and a {rain} percent chance of rain." if rain is not None else "."
            if wind and wind >= (25 if wind_unit == "mph" else 40):
                s += f" It'll be windy, with gusts around {wind} {unit}."
            parts.append(s)
    return " ".join(parts)


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _label(d: date, today: date) -> str:
    if d == today:
        return "today"
    if d == today + timedelta(days=1):
        return "tomorrow"
    return "on " + d.strftime("%A")


def _clock(iso_local: str) -> str:
    dt = datetime.fromisoformat(iso_local)
    h = dt.hour % 12 or 12
    return f"{h}:{dt.minute:02d}{'am' if dt.hour < 12 else 'pm'}"
