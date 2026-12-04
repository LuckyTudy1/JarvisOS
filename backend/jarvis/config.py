"""Typed configuration for JARVIS OS.

Configuration is layered: built-in defaults (this file) -> ``<data>/config.yaml`` (only the
values the owner changed are stored there, so new defaults reach existing installs) ->
environment variables ``JARVIS__SECTION__KEY=value``.

Secrets (API keys, tokens, passwords) never live here; they go to the encrypted secret store.
"""

from __future__ import annotations

import copy
import logging
import os
import threading
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


# --------------------------------------------------------------------------- general
class LocationConfig(_Section):
    name: str = "London"
    country_code: str = "GB"
    # Optional fixed coordinates (approximate town centre is enough; never precise tracking).
    latitude: float | None = None
    longitude: float | None = None


class GeneralConfig(_Section):
    assistant_name: str = "Jarvis"
    language: str = "en-GB"
    timezone: str = "Europe/London"
    currency: str = "GBP"
    units: Literal["metric", "imperial"] = "metric"
    location: LocationConfig = Field(default_factory=LocationConfig)

    @field_validator("timezone")
    @classmethod
    def _valid_tz(cls, v: str) -> str:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown timezone {v!r}") from exc
        return v


class ServerConfig(_Section):
    host: str = "0.0.0.0"
    port: int = 8780
    # Only clients from these networks may reach the dashboard/API. Loopback + private ranges.
    allow_networks: list[str] = Field(default_factory=lambda: [
        "127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
        "fc00::/7", "fe80::/10",
    ])
    mdns: bool = True
    hostname: str = "jarvis"  # advertised as jarvis.local
    cors_origins: list[str] = Field(default_factory=list)
    # Optional HTTPS with a certificate you provide (PEM files readable by the JARVIS user).
    # Devices then connect with wss:// and must trust that certificate.
    tls_certfile: str | None = None
    tls_keyfile: str | None = None


# --------------------------------------------------------------------------- voice
class WakeWordConfig(_Section):
    engine: Literal["openwakeword", "wyoming", "device", "disabled"] = "openwakeword"
    model: str = "hey_jarvis"  # stock openWakeWord model name or path to a custom .onnx
    phrase: str = "Jarvis"
    threshold: float = Field(0.5, ge=0.05, le=0.99)
    # Consecutive 80 ms frames above threshold required (reduces false activations).
    min_frames: int = Field(2, ge=1, le=10)
    refractory_seconds: float = 2.0
    wyoming_uri: str = "tcp://127.0.0.1:10400"


class VadConfig(_Section):
    engine: Literal["energy", "silero"] = "energy"
    silence_ms: int = Field(800, ge=200, le=4000)
    min_speech_ms: int = Field(250, ge=50, le=3000)
    start_timeout_seconds: float = Field(6.0, ge=1, le=30)
    max_listen_seconds: float = Field(12.0, ge=2, le=60)
    # Energy VAD: speech when RMS exceeds noise_floor * ratio.
    energy_ratio: float = Field(3.0, ge=1.2, le=20)
    mic_gain_db: float = Field(0.0, ge=-20, le=30)


class AsrConfig(_Section):
    engine: Literal["faster-whisper", "wyoming", "vosk", "disabled"] = "faster-whisper"
    model: str = "base.en"
    compute_type: str = "int8"
    beam_size: int = Field(1, ge=1, le=10)
    language: str = "en"
    wyoming_uri: str = "tcp://127.0.0.1:10300"
    vosk_model_path: str | None = None
    noise_reduction: bool = True


class TtsConfig(_Section):
    engine: Literal["piper", "wyoming", "tone"] = "piper"
    voice: str = "en_GB-alan-medium"
    speed: float = Field(1.0, ge=0.5, le=2.0)
    volume: float = Field(1.0, ge=0.0, le=2.0)
    pitch_semitones: float = Field(0.0, ge=-6, le=6)  # Piper only; Wyoming voices and tones ignore it
    wyoming_uri: str = "tcp://127.0.0.1:10200"


class SoundsConfig(_Section):
    activation: str = "chime"
    confirmation: str = "soft"
    startup: str = "startup"
    notification: str = "ding"
    error: str = "error"
    alarm: str = "alarm"
    enabled: bool = True
    volume: float = Field(0.6, ge=0, le=1)


class VoiceConfig(_Section):
    wake: WakeWordConfig = Field(default_factory=WakeWordConfig)
    vad: VadConfig = Field(default_factory=VadConfig)
    asr: AsrConfig = Field(default_factory=AsrConfig)
    tts: TtsConfig = Field(default_factory=TtsConfig)
    sounds: SoundsConfig = Field(default_factory=SoundsConfig)
    response_length: Literal["concise", "normal", "detailed"] = "concise"
    personality: Literal["professional", "professional_witty", "friendly"] = "professional_witty"
    follow_up_seconds: float = Field(0.0, ge=0, le=15)  # >0 keeps mic open for a follow-up
    duck_music_db: float = Field(-18.0, ge=-60, le=0)
    # Quiet mode ("Jarvis, quiet mode", or a routine) ends by itself at this time (24-hour clock).
    quiet_until: str = Field("07:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    training_completed: bool = False
    # A new installation starts in voice training mode (brief §7) until someone finishes or stops
    # training once. Training can always be started again by asking.
    initial_training: bool = True
    clarify_below_confidence: float = Field(0.35, ge=0, le=1)


# --------------------------------------------------------------------------- LEDs
class LedConfig(_Section):
    brightness: float = Field(0.7, ge=0.05, le=1.0)
    music_animation: bool = False
    colours: dict[str, str] = Field(default_factory=lambda: {
        "wake": "#0050ff", "listening": "#00e5ff", "processing": "#0050ff",
        "speaking": "#00e5ff", "music": "#103050", "notification": "#ffc400",
        "success": "#00c853", "error": "#ff1744", "muted": "#ff0000",
        "updating": "#7c4dff", "training": "#9c27b0", "offline": "#ffab00",
    })


# --------------------------------------------------------------------------- AI
class LocalAIConfig(_Section):
    """The small language model that runs on the JARVIS computer for everyday questions (ADR-0008)."""
    enabled: bool = True  # still inactive until the model file and llama-cpp-python are installed
    # A file name in <data>/models/llm/, or a full path to a GGUF file. Empty: the default model.
    model: str = ""
    threads: int = Field(0, ge=0, le=64)  # 0: one per CPU core, at most 4
    context_tokens: int = Field(2048, ge=512, le=32768)
    max_answer_tokens: int = Field(160, ge=16, le=1024)
    temperature: float = Field(0.2, ge=0, le=1.5)
    check_wikipedia: bool = True  # look facts up first when online, and give the model the summary
    # Questions that look like big jobs (essays, plans, code) go to Claude. With this on they are
    # tried locally when Claude isn't available, with a warning that the answer may be weak.
    answer_big_questions: bool = False
    timeout_seconds: float = Field(60.0, ge=5, le=600)
    load_at_start: bool = True  # load the model in the background at start-up, not on the first question


class AIConfig(_Section):
    provider: Literal["claude"] = "claude"  # Claude is the only cloud LLM provider.
    local: LocalAIConfig = Field(default_factory=LocalAIConfig)
    enabled: bool = True  # still inactive until an owner-supplied credential exists
    models_file: str | None = None  # override for config/models.yaml
    discover_models: bool = True
    # Local guard on *estimated* spend (USD) per calendar month. 0 disables Claude calls.
    monthly_spend_limit_usd: float = Field(1.0, ge=0)
    request_timeout_seconds: float = Field(30.0, ge=5, le=600)
    allow_tools: bool = True
    # Routing Level 2 model: a model id or an alias such as "latest:haiku" (newest Haiku).
    default_model: str = "latest:haiku"
    max_tool_iterations: int = Field(4, ge=0, le=10)
    data_retention_notice_url: str = "https://www.anthropic.com/legal/privacy"


class ConversationConfig(_Section):
    timeout_seconds: int = Field(120, ge=10, le=3600)
    max_turns: int = Field(10, ge=1, le=100)


# --------------------------------------------------------------------------- features
class SchedulerConfig(_Section):
    default_snooze_minutes: int = Field(9, ge=1, le=60)
    alarm_ring_minutes: int = Field(10, ge=1, le=60)
    reminder_repeat_seconds: int = Field(0, ge=0, le=3600)


class WeatherConfig(_Section):
    provider: Literal["open-meteo"] = "open-meteo"
    cache_minutes: int = Field(15, ge=1, le=180)
    warnings_feed_url: str | None = None  # e.g. a Met Office regional RSS warnings feed
    wind_unit: Literal["mph", "kmh"] = "mph"  # UK convention: temperatures in °C, wind in mph


class NewsConfig(_Section):
    max_headlines: int = Field(5, ge=1, le=20)
    cache_minutes: int = Field(15, ge=1, le=240)
    feeds: dict[str, list[str]] = Field(default_factory=lambda: {
        "general": ["https://feeds.bbci.co.uk/news/rss.xml"],
        "uk": ["https://feeds.bbci.co.uk/news/uk/rss.xml"],
        "world": ["https://feeds.bbci.co.uk/news/world/rss.xml"],
        "technology": ["https://feeds.bbci.co.uk/news/technology/rss.xml"],
        "ai": ["https://www.theguardian.com/technology/artificialintelligenceai/rss"],
        "gaming": ["https://www.theguardian.com/games/rss"],
        "sport": ["https://feeds.bbci.co.uk/sport/rss.xml"],
        "science": ["https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"],
    })


class RadioStation(_Section):
    name: str
    url: str


class MusicConfig(_Section):
    default_source: Literal["local", "radio", "spotify"] = "radio"
    library_paths: list[str] = Field(default_factory=list)
    player: Literal["device", "host"] = "device"  # stream to the JARVIS device or play on host
    favourite_stations: list[RadioStation] = Field(default_factory=list)
    podcasts: dict[str, str] = Field(default_factory=dict)  # name -> RSS URL
    default_volume: int = Field(40, ge=0, le=100)


class HomeAssistantConfig(_Section):
    url: str | None = None  # e.g. http://homeassistant.local:8123 (token in secret store)
    verify_tls: bool = True
    # Only these entity ids (or domain.* wildcards) may be controlled by voice/AI.
    allowed_entities: list[str] = Field(default_factory=list)
    # Never controllable by voice/AI, regardless of allow-list.
    blocked_domains: list[str] = Field(default_factory=lambda: [
        "lock", "alarm_control_panel", "cover", "valve", "water_heater", "siren", "camera",
    ])
    aliases: dict[str, str] = Field(default_factory=dict)  # "bedroom lights" -> light.bedroom


class CalendarConfig(_Section):
    ics_feeds: dict[str, str] = Field(default_factory=dict)  # name -> URL (secret URLs: secret store)
    lookahead_days: int = Field(7, ge=1, le=60)


class EmailConfig(_Section):
    auth: Literal["password", "google", "microsoft"] = "password"  # app password or OAuth (XOAUTH2)
    imap_host: str | None = None       # optional with google/microsoft
    imap_port: int = 993
    imap_username: str | None = None   # the account address; the password lives in the secret store
    smtp_host: str | None = None
    smtp_port: int = 587
    display_name: str | None = None
    max_messages: int = Field(10, ge=1, le=50)
    contacts: dict[str, str] = Field(default_factory=dict)  # "mum" -> "mum@example.com"


class CompanionEntry(_Section):
    name: str                          # e.g. "computer", "laptop"
    url: str                           # e.g. http://192.168.1.20:8790 (pairing secret in the secret store)


class IntegrationsConfig(_Section):
    homeassistant: HomeAssistantConfig = Field(default_factory=HomeAssistantConfig)
    calendar: CalendarConfig = Field(default_factory=CalendarConfig)
    email: EmailConfig = Field(default_factory=EmailConfig)
    companions: list[CompanionEntry] = Field(default_factory=list)
    spotify_device: str | None = None  # preferred Spotify Connect device name
    search_enabled: bool = True


# --------------------------------------------------------------------------- platform
class DevicesConfig(_Section):
    echolink_enabled: bool = True
    arbitration_window_ms: int = Field(250, ge=0, le=2000)
    require_approval: bool = True
    require_token: bool = False  # True: devices must present the per-device token JARVIS issued
    speaker_rate: int = Field(48000, ge=8000, le=48000)  # Echo Link speaker plane sample rate
    offline_after_seconds: int = Field(60, ge=10, le=3600)


class PrivacyConfig(_Section):
    retain_training_audio: bool = False
    record_activity: bool = True  # short summaries only, never transcripts of AI questions
    activity_retention_days: int = Field(30, ge=0, le=3650)
    log_retention_days: int = Field(14, ge=1, le=3650)


class SecurityConfig(_Section):
    session_ttl_minutes: int = Field(720, ge=5, le=43200)
    login_attempts_per_minute: int = Field(5, ge=1, le=100)
    api_requests_per_second: float = Field(20.0, ge=1, le=1000)
    approval_ttl_seconds: int = Field(300, ge=30, le=3600)
    # Let anyone speaking to a device hear calendar and email summaries. Off by default:
    # voice is not authentication, and private information would be read aloud.
    voice_personal_data: bool = False
    # Members (by username) who may read the linked calendar and email in the Control Centre and
    # through the assistant. Owners and admins always can; children and guests never.
    personal_data_users: list[str] = Field(default_factory=list)


class PluginsConfig(_Section):
    allow_untrusted: bool = False  # install from any folder (still needs an approval)
    trusted_sources: list[str] = Field(default_factory=list)  # folders installs may come from
    extra_directories: list[str] = Field(default_factory=list)


class UpdatesConfig(_Section):
    channel: Literal["stable", "beta"] = "stable"
    source: str | None = None  # directory or https URL with releases index
    auto_check: bool = True  # look once a day and tell the owner; installing always needs an approval
    keep_releases: int = Field(2, ge=1, le=10)


class JarvisConfig(_Section):
    general: GeneralConfig = Field(default_factory=GeneralConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    leds: LedConfig = Field(default_factory=LedConfig)
    ai: AIConfig = Field(default_factory=AIConfig)
    conversation: ConversationConfig = Field(default_factory=ConversationConfig)
    scheduler: SchedulerConfig = Field(default_factory=SchedulerConfig)
    weather: WeatherConfig = Field(default_factory=WeatherConfig)
    news: NewsConfig = Field(default_factory=NewsConfig)
    music: MusicConfig = Field(default_factory=MusicConfig)
    integrations: IntegrationsConfig = Field(default_factory=IntegrationsConfig)
    devices: DevicesConfig = Field(default_factory=DevicesConfig)
    privacy: PrivacyConfig = Field(default_factory=PrivacyConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    plugins: PluginsConfig = Field(default_factory=PluginsConfig)
    updates: UpdatesConfig = Field(default_factory=UpdatesConfig)


# --------------------------------------------------------------------------- helpers
def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _coerce_env(value: str) -> Any:
    try:
        return yaml.safe_load(value)
    except yaml.YAMLError:
        return value


def env_overrides(environ: dict[str, str] | None = None) -> dict:
    environ = os.environ if environ is None else environ
    result: dict = {}
    for key, value in environ.items():
        if not key.startswith("JARVIS__"):
            continue
        parts = [p.lower() for p in key[len("JARVIS__"):].split("__") if p]
        if not parts:
            continue
        node = result
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        node[parts[-1]] = _coerce_env(value)
    return result


def set_dotted(data: dict, path: str, value: Any) -> dict:
    out = copy.deepcopy(data)
    node = out
    parts = path.split(".")
    for p in parts[:-1]:
        nxt = node.get(p)
        if not isinstance(nxt, dict):
            nxt = {}
            node[p] = nxt
        node = nxt
    node[parts[-1]] = value
    return out


def get_dotted(data: Any, path: str) -> Any:
    node = data
    for p in path.split("."):
        if isinstance(node, BaseModel):
            node = getattr(node, p)
        elif isinstance(node, dict):
            node = node[p]
        else:
            raise KeyError(path)
    return node


class ConfigError(ValueError):
    pass


# Changing these weakens or widens what JARVIS trusts, so they need a fresh password or PIN
# (and only owners and admins may change them). Shared by the API and the terminal.
SENSITIVE_SETTINGS = ("security", "server", "plugins", "devices", "updates.source", "updates.channel",
                      # which smart-home devices voice and Claude may control (a permission change)
                      "integrations.homeassistant.allowed_entities", "integrations.homeassistant.blocked_domains",
                      # which file the local model loads: native code parses it
                      "ai.local.model")


def is_sensitive_setting(path: str) -> bool:
    """True for a sensitive setting, anything inside one, or a section that contains one."""
    path = path.strip(".")
    return not path or any(path == s or path.startswith(s + ".") or s.startswith(path + ".")
                           for s in SENSITIVE_SETTINGS)


# Settings that existed in earlier versions. A config file that still has them keeps loading.
RETIRED_KEYS = ("updates.auto_install", "security.require_approval_for_sensitive")


def _drop_retired(data: dict) -> dict:
    for key in RETIRED_KEYS:
        section, _, name = key.partition(".")
        if isinstance(data.get(section), dict) and name in data[section]:
            data[section].pop(name)
            logging.getLogger(__name__).warning("ignoring retired setting %s", key)
    return data


class ConfigManager:
    """Loads, validates, updates and persists the configuration."""

    def __init__(self, path: Path, environ: dict[str, str] | None = None):
        self.path = path
        self._lock = threading.RLock()
        self._environ = environ
        self._user: dict = {}
        self.config = self._load()
        self._listeners: list = []

    def _load(self) -> JarvisConfig:
        user: dict = {}
        if self.path.exists():
            loaded = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
            if not isinstance(loaded, dict):
                raise ConfigError(f"{self.path} must contain a mapping")
            user = _drop_retired(loaded)
        self._user = user
        merged = deep_merge(user, env_overrides(self._environ))
        try:
            return JarvisConfig.model_validate(merged)
        except ValidationError as exc:
            raise ConfigError(str(exc)) from exc

    def reload(self) -> JarvisConfig:
        with self._lock:
            self.config = self._load()
        self._notify(None)
        return self.config

    def on_change(self, callback) -> None:
        self._listeners.append(callback)

    def _notify(self, path: str | None) -> None:
        for cb in list(self._listeners):
            try:
                cb(path, self.config)
            except Exception:  # noqa: BLE001  # pragma: no cover - listeners must not break config
                pass

    def update(self, path: str, value: Any) -> JarvisConfig:
        """Set one dotted setting (e.g. ``voice.wake.threshold``) and persist it."""
        with self._lock:
            current = self.config.model_dump(mode="json")
            try:
                get_dotted(current, path)
            except (KeyError, TypeError) as exc:
                raise ConfigError(f"unknown setting: {path}") from exc
            candidate = set_dotted(current, path, value)
            try:
                new = JarvisConfig.model_validate(candidate)
            except ValidationError as exc:
                raise ConfigError(str(exc)) from exc
            self.config = new
            self._user = set_dotted(self._user, path, get_dotted(new.model_dump(mode="json"), path))
            self.save()
        self._notify(path)
        return self.config

    def save(self) -> None:
        with self._lock:
            # Persist only values that differ from defaults so new defaults apply after upgrades.
            data = self.config.model_dump(mode="json", exclude_defaults=True)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(
                "# JARVIS OS configuration - only values changed from the defaults are stored.\n"
                + yaml.safe_dump(data, sort_keys=True, allow_unicode=True),
                encoding="utf-8",
            )
            os.replace(tmp, self.path)

    def schema(self) -> dict:
        return JarvisConfig.model_json_schema()
