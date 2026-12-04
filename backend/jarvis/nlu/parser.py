"""Deterministic British-English intent parser (routing Level 1).

Rules are tried in order; the first match wins. Anything unmatched returns ``None`` and is
routed to Claude (if connected). Plugins can add rules at runtime via ``add_rule``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from collections.abc import Callable

from .maths import parse_sum
from .numbers import parse_duration, parse_recurrence, parse_time, strip_time_phrases, words_to_number


@dataclass
class Intent:
    name: str
    slots: dict[str, Any] = field(default_factory=dict)
    text: str = ""
    confidence: float = 1.0
    source: str = "core"

    def to_dict(self) -> dict[str, Any]:
        slots = {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in self.slots.items()}
        return {"name": self.name, "slots": slots, "text": self.text, "confidence": self.confidence,
                "source": self.source}


CONTRACTIONS = {
    "what's": "what is", "whats": "what is", "it's": "it is", "how's": "how is", "where's": "where is",
    "who's": "who is", "i'm": "i am", "i've": "i have", "don't": "do not", "can't": "cannot",
    "won't": "will not", "isn't": "is not", "there's": "there is", "that's": "that is", "let's": "let us",
    "i'd": "i would", "you're": "you are", "o'clock": "oclock",
}
WAKE_PREFIX = re.compile(r"^(?:(?:hey|ok|okay|hi)\s+)?jarvis\b[\s,.!:]*", re.I)
POLITE = re.compile(r"^(?:please\s+|could you\s+|can you\s+|would you\s+|will you\s+)+|(?:\s+please)$")

COLOURS = {
    "red": "#ff0000", "green": "#00ff00", "blue": "#0000ff", "white": "#ffffff", "warm white": "#ffd8a8",
    "cool white": "#e8f0ff", "yellow": "#ffff00", "orange": "#ff8000", "purple": "#8000ff", "pink": "#ff40a0",
    "cyan": "#00ffff", "turquoise": "#40e0d0", "teal": "#008080", "magenta": "#ff00ff", "lilac": "#c8a2c8",
    "lavender": "#b57edc", "amber": "#ffbf00", "gold": "#ffd700", "violet": "#8f00ff", "indigo": "#4b0082",
}
NEWS_CATEGORIES = {"uk": "uk", "british": "uk", "world": "world", "international": "world", "global": "world",
                   "tech": "technology", "technology": "technology", "ai": "ai", "artificial intelligence": "ai",
                   "gaming": "gaming", "games": "gaming", "video game": "gaming", "sport": "sport",
                   "sports": "sport", "football": "sport", "science": "science", "general": "general"}
MODEL_FAMILIES = {"haiku": "haiku", "sonnet": "sonnet", "opus": "opus"}


def normalise(text: str) -> str:
    t = text.strip().lower()
    t = t.replace("’", "'").replace("‘", "'")
    t = WAKE_PREFIX.sub("", t)
    for k, v in CONTRACTIONS.items():
        t = re.sub(r"(?<![a-z'])" + re.escape(k) + r"(?![a-z'])", v, t)
    t = re.sub(r"[?!]+", "", t)
    t = re.sub(r"(?<=[a-z])[.,;:]+(?=\s|$)", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = POLITE.sub("", t).strip()
    return t


Rule = tuple[re.Pattern, Callable[[re.Match, str, datetime], Intent | None]]


class IntentParser:
    def __init__(self, now_fn: Callable[[], datetime]):
        self.now_fn = now_fn
        self._rules: list[Rule] = []
        self._plugin_rules: list[tuple[str, re.Pattern, Callable[[re.Match, str, datetime], Intent | None]]] = []
        _build_rules(self)

    def rule(self, pattern: str, handler: Callable[[re.Match, str, datetime], Intent | None]) -> None:
        self._rules.append((re.compile(pattern), handler))

    def add_rule(self, pattern: str, intent_name: str, source: str) -> None:
        """Register a plugin voice command (matched against normalised text). Named groups become slots."""
        rx = re.compile(pattern, re.I)

        def handler(m: re.Match, t: str, n: datetime) -> Intent:
            return Intent(intent_name, {k: v for k, v in m.groupdict().items() if v is not None}, t, 0.9, source)

        self._plugin_rules.append((source, rx, handler))

    def remove_rules(self, source: str) -> None:
        self._plugin_rules = [r for r in self._plugin_rules if r[0] != source]

    def parse(self, text: str) -> Intent | None:
        norm = normalise(text)
        if not norm:
            return Intent("wake.only", {}, text)
        now = self.now_fn()
        rules = self._rules + [(rx, h) for _s, rx, h in self._plugin_rules]
        for rx, handler in rules:
            m = rx.search(norm)
            if m:
                intent = handler(m, norm, now)
                if intent is not None:
                    intent.text = text
                    return intent
        return None


def _i(intent_name: str, **slots: Any) -> Intent:
    return Intent(intent_name, {k: v for k, v in slots.items() if v is not None})


def _clean_name(name: str | None) -> str | None:
    if not name:
        return None
    name = re.sub(r"\b(the|my|a|an|timer)\b", " ", name).strip()
    return re.sub(r"\s+", " ", name) or None


def _build_rules(p: IntentParser) -> None:  # noqa: C901 - a flat rule table is clearer than indirection
    r = p.rule

    # ---- interruption / control (highest priority)
    r(r"^(stop|stop it|stop that|be quiet|quiet|shut up|silence|enough|that is enough|stop talking|hush)$",
      lambda m, t, n: _i("control.stop"))
    r(r"^(cancel|cancel that|never ?mind|forget it|ignore that|scratch that)$", lambda m, t, n: _i("control.cancel"))
    r(r"^(repeat|repeat that|say that again|pardon|what did you say|come again|sorry what)$",
      lambda m, t, n: _i("control.repeat"))
    r(r"^(yes|yeah|yep|correct|that is right|that is correct|right|affirmative|yes please)$",
      lambda m, t, n: _i("confirm.yes"))
    r(r"^(no|nope|no that is wrong|that is wrong|wrong|incorrect|negative|no thanks)$",
      lambda m, t, n: _i("confirm.no"))
    r(r"^snooze( (it|the alarm|alarm))?( for (?P<d>.+))?$",
      lambda m, t, n: _i("alarm.snooze", seconds=parse_duration(m.group("d")) if m.group("d") else None))

    # ---- voice training
    r(r"\b(start|begin|enter|continue|resume) (voice |speech )?training( mode)?\b", lambda m, t, n: _i("training.start"))
    r(r"\b(stop|end|exit|finish|cancel|quit) (voice |speech )?training( mode)?\b", lambda m, t, n: _i("training.stop"))

    # ---- model routing
    def model_use(m, t, n):
        fam = MODEL_FAMILIES[m.group("fam")]
        rest = (m.group("rest") or "").strip(" ,:-")
        permanent = bool(re.search(r"\b(from now on|by default|permanently|always)\b", t))
        return _i("model.use", family=fam, query=rest or None, permanent=permanent)

    r(r"^(?:change|set|make) (?:the |your )?default model (?:to )?(?:the latest )?(?:claude )?(?P<fam>haiku|sonnet|opus)$",
      lambda m, t, n: _i("model.set_default", family=MODEL_FAMILIES[m.group("fam")]))
    r(r"^(?:change|set) (?:the |your )?default model$", lambda m, t, n: _i("model.set_default"))
    r(r"^(?:switch back to|go back to|return to|revert to) (?:the )?(?:latest )?(?:claude )?(?:haiku|the default( model)?|default)$",
      lambda m, t, n: _i("model.reset"))
    r(r"^(?:use|switch to|ask) (?:the latest |claude )?(?P<fam>haiku|sonnet|opus)"
      r"(?: (?:for|on) (?:this|that|the next)(?: question| task| one| request)?)?"
      r"(?: (?:from now on|by default|permanently))?(?:[,:]? ?(?:and )?(?P<rest>.+))?$", model_use)
    r(r"^(?:think (?:deeply|hard|carefully)|have a (?:proper |good )?think)(?: about (?:this|that|it))?(?:[,:]? ?(?P<rest>.+))?$",
      lambda m, t, n: _i("model.deep", query=(m.group("rest") or "").strip(" ,:") or None))
    r(r"\b(?:what|which) (?:ai |language )?model (?:are you|is) (?:using|running|in use|this)\b|\bwhat model are you\b",
      lambda m, t, n: _i("model.query"))

    # ---- conversation & memory
    r(r"^(forget (this|that|our|the) conversation|forget what i (just )?said|clear (the |this )?conversation)$",
      lambda m, t, n: _i("conversation.forget"))
    r(r"^(start (a )?new conversation|new conversation|start over|let us start again)$",
      lambda m, t, n: _i("conversation.new"))
    r(r"^(?:save|remember) (?:this|that)(?: information)?$", lambda m, t, n: _i("memory.save"))
    r(r"^remember (?:that )?(?P<fact>.+)$", lambda m, t, n: _i("memory.save", fact=m.group("fact")))
    r(r"^(what (information|things|stuff) have you (saved|remembered|stored)|what do you remember( about me)?|"
      r"what have you saved)$", lambda m, t, n: _i("memory.list"))
    r(r"^(forget|delete|clear|erase) (everything|all) (?:that )?(?:you(?: have)? )?(saved|remembered|stored)( about me)?$", lambda m, t, n: _i("memory.clear"))

    # ---- tasks
    r(r"\bwhat (background )?tasks (are|is) (currently )?running\b|\b(list|show) (my |the )?tasks\b",
      lambda m, t, n: _i("tasks.list"))
    r(r"\bhas (my |the )?(?P<what>.+?) task (finished|completed|done)\b|\bis (my |the )?(?P<what2>.+?) task (finished|done|complete)\b",
      lambda m, t, n: _i("tasks.status", name=(m.group("what") or m.group("what2"))))
    r(r"^cancel (the |my )?(current|running|last) task$", lambda m, t, n: _i("tasks.cancel"))
    r(r"^(?:research|investigate|do (?:some )?research on|start (?:a )?research task (?:on|about)) (?P<topic>.+)$",
      lambda m, t, n: _i("research.start", topic=m.group("topic")))

    # ---- time & date
    r(r"\b(what is the time|what time is it|tell me the time|got the time|time please|current time)\b",
      lambda m, t, n: _i("time.now"))
    r(r"\bwhat time is it in (?P<place>.+)$", lambda m, t, n: _i("time.now", place=m.group("place")))
    r(r"\b(what is (the date|today'?s date)|what day is it|what is the day|which day is it|what is today)\b",
      lambda m, t, n: _i("date.today"))
    r(r"\bwhat (?:is the date|day is it|date is it) tomorrow\b|\bwhat is tomorrow'?s date\b",
      lambda m, t, n: _i("date.today", offset_days=1))

    # ---- timers
    def timer_set(m, t, n):
        secs = parse_duration(t)
        if not secs:
            return None
        name = m.groupdict().get("name") or (re.search(r"\b(?:called|named|for the|labelled) (?P<n>[a-z ]+?)(?: timer)?$", t)
                                             or _DummyGroup()).group("n")
        name = _clean_name(name)
        if name and parse_duration(name):
            name = None
        return _i("timer.set", seconds=secs, name=name)

    r(r"^(?:set|start|create|make|put on) (?:a |an |the )?(?:(?P<name>[a-z]+(?: [a-z]+)?) )?timer (?:for|of) .+", timer_set)
    r(r"^(?:set|start) (?:a |an )?timer (?:for|of) .+", timer_set)
    r(r"^(?:a |an )?(?:[a-z0-9 .]+) (?:minute|second|hour)s? timer(?: called (?P<name>.+))?$", timer_set)
    r(r"^(?:time|timer) (?:for )?[a-z0-9 .]+ (?:minutes?|seconds?|hours?)$", timer_set)
    r(r"\bhow (?:long|much time) (?:is )?(?:left|remaining) on (?:the |my )?(?P<name>.*?)\s*timers?\b|"
      r"\bhow (?:long|much time) (?:is )?(?:left|remaining)\b|\bhow is (?:my |the )?timer( doing)?\b|\btime left\b",
      lambda m, t, n: _i("timer.query", name=_clean_name(m.groupdict().get("name"))))
    r(r"^(?:cancel|stop|delete|remove|clear) (?:all )?(?:(?:the|my) )?(?P<name>.*?)\s*timers?$",
      lambda m, t, n: _i("timer.cancel", name=_clean_name(m.group("name")), all="all" in t.split()[:3] or "timers" in t))
    r(r"^pause (?:the |my )?(?P<name>.*?)\s*timer$", lambda m, t, n: _i("timer.pause", name=_clean_name(m.group("name"))))
    r(r"^(?:resume|continue|unpause|restart) (?:the |my )?(?P<name>.*?)\s*timer$",
      lambda m, t, n: _i("timer.resume", name=_clean_name(m.group("name"))))
    r(r"\b(what|which|list|show|how many) (?:my |the )?timers\b|\bwhat timers\b", lambda m, t, n: _i("timer.list"))

    # ---- alarms
    def alarm_set(m, t, n):
        ts = parse_time(t, n, prefer="morning")
        rec = parse_recurrence(t)
        if ts is None:
            return _i("alarm.set", missing="time", recurrence=rec)
        return _i("alarm.set", when=ts.when, recurrence=rec, label=None)

    r(r"^(?:wake me(?: up)?|get me up)\b.*", alarm_set)
    r(r"^(?:set|create|make|add) (?:an? |my )?(?:\w+ )?alarm\b.*", alarm_set)
    r(r"^alarm (?:for|at) .+", alarm_set)
    r(r"^(?:cancel|delete|remove|turn off|switch off|clear) (?:all )?(?:my |the )?(?:(?P<when>.+?) )?alarms?$",
      lambda m, t, n: _i("alarm.cancel", all=" all " in f" {t} " or t.endswith("alarms"),
                         when=(parse_time(m.group("when"), n, "morning").when if m.group("when") and
                               parse_time(m.group("when"), n, "morning") else None)))
    r(r"\b(what|which|list|show|any|when is) (?:my |the )?(?:next )?alarms?\b|\bwhat alarms\b|\bwhen is my alarm\b",
      lambda m, t, n: _i("alarm.list"))

    # ---- reminders
    def reminder_set(m, t, n):
        body = m.group("body").strip()
        rec = parse_recurrence(body)
        ts = parse_time(body, n, prefer="next")
        msg = strip_time_phrases(body)
        msg = re.sub(r"^(to|that|about)\s+", "", msg.strip())
        msg = re.sub(r"\s+(to|that)$", "", msg)
        msg = re.sub(r"\s+", " ", msg).strip(" ,.")
        msg = re.sub(r"\bmy\b", "your", msg)
        msg = re.sub(r"\bi am\b", "you are", msg)
        msg = re.sub(r"\bi\b", "you", msg)
        msg = re.sub(r"\bme\b", "you", msg)
        if not msg:
            msg = "your reminder"
        if ts is None:
            return _i("reminder.set", missing="time", message=msg, recurrence=rec)
        return _i("reminder.set", when=ts.when, message=msg, recurrence=rec)

    r(r"^remind me (?P<body>.+)$", reminder_set)
    r(r"^(?:set|create|add) (?:a )?reminder (?P<body>.+)$", reminder_set)
    r(r"\b(what|which|list|show|any) (?:are )?(?:my |the )?reminders\b|\bwhat reminders\b|\bwhat have i got coming up\b",
      lambda m, t, n: _i("reminder.list"))
    r(r"^(?:cancel|delete|remove|clear) (?:all )?(?:my |the )?(?P<what>.*?)\s*reminders?$",
      lambda m, t, n: _i("reminder.cancel", query=m.group("what") or None, all="all" in t))

    # ---- quiet mode and routine settings (before volume and smart home, which also say "turn on/off")
    r(r"^(?:(?:turn|switch|put) on|activate|enable|start|go into|go to) (?:the )?(?:quiet|night) mode$|"
      r"^(?:quiet|night) mode(?: on)?$", lambda m, t, n: _i("quiet.on"))
    r(r"^(?:(?:turn|switch) off|deactivate|disable|end|stop|cancel|leave|come out of) (?:the )?(?:quiet|night) mode$|"
      r"^(?:quiet|night) mode off$", lambda m, t, n: _i("quiet.off"))
    r(r"^(?:is|are you in) (?:the )?(?:quiet|night) mode(?: on)?$", lambda m, t, n: _i("quiet.status"))
    r(r"^(?:what|which) routines (?:do (?:i|we) have|are there|have (?:i|we) got)$|"
      r"^(?:list|tell me|what are) (?:my |the |all |all my |all the )?routines$", lambda m, t, n: _i("routine.list"))
    r(r"^(?:(?:turn|switch) (?P<on>on|off)|(?P<en>enable|disable|pause|resume)) (?:my |the )?(?P<name>.+?) routine$",
      lambda m, t, n: _i("routine.enable", name=m.group("name"),
                         enabled=m.group("on") == "on" if m.group("on") else m.group("en") in ("enable", "resume")))

    # ---- volume
    def vol_set(m, t, n):
        level_txt = m.group("level")
        pct = "percent" in t or "%" in t
        val = words_to_number(level_txt.replace("%", "").replace("percent", "").strip())
        if val is None:
            return None
        level = int(val) if pct or val > 10 else int(val * 10)
        return _i("volume.set", level=max(0, min(100, level)))

    r(r"\b(?:set |change |turn )?(?:the )?volume (?:to|at) (?P<level>[a-z0-9 %]+?)(?: percent)?$", vol_set)
    r(r"^volume (?P<level>[a-z0-9 %]+?)(?: percent)?$", vol_set)
    r(r"\b(turn (it|the volume|the music|this) (up|louder)|volume up|louder|increase (the )?volume|speak up|turn up)\b",
      lambda m, t, n: _i("volume.up"))
    r(r"\b(turn (it|the volume|the music|this) down|volume down|quieter|softer|decrease (the )?volume|lower (the )?volume|turn down)\b",
      lambda m, t, n: _i("volume.down"))
    r(r"\bwhat is (the|your) volume\b|\bhow loud are you\b", lambda m, t, n: _i("volume.query"))

    # ---- music
    r(r"^(?:pause|pause (?:the )?music|pause playback|hold the music)$", lambda m, t, n: _i("music.pause"))
    r(r"^(?:resume|resume (?:the )?music|continue (?:the )?music|unpause|carry on playing|play again)$",
      lambda m, t, n: _i("music.resume"))
    r(r"^(?:stop|turn off|switch off|kill) (?:the )?(?:music|radio|playback|song|podcast)$", lambda m, t, n: _i("music.stop"))
    r(r"^(?:skip|next|skip (?:this |the )?(?:song|track)|next (?:song|track)|play the next (?:song|track))$",
      lambda m, t, n: _i("music.next"))
    r(r"^(?:previous|go back|previous (?:song|track)|play the previous (?:song|track)|last (?:song|track))$",
      lambda m, t, n: _i("music.previous"))
    r(r"\b(what is this song|what song is this|what is playing|what is this track|who is this|who sings this|"
      r"what am i listening to|name this song)\b", lambda m, t, n: _i("music.now_playing"))
    r(r"^(?:turn )?shuffle (?P<state>on|off)$|^(?P<state2>shuffle)(?: (?:my |the )?(?:music|playlist))?$",
      lambda m, t, n: _i("music.shuffle", on=(m.group("state") or "on") != "off"))
    r(r"^(?:turn )?repeat (?P<state>on|off)$|^repeat (?:this|the) (?:song|track|playlist)$",
      lambda m, t, n: _i("music.repeat", on=(m.groupdict().get("state") or "on") != "off"))

    def music_play(m, t, n):
        q = (m.group("q") or "").strip()
        source = None
        for word, src in (("on spotify", "spotify"), ("from spotify", "spotify"), ("on the radio", "radio"),
                          ("radio", "radio"), ("podcast", "podcast"), ("from my library", "local"),
                          ("my music", "local"), ("local music", "local")):
            if word in q:
                source = src
                break
        # The source is a slot of its own; leave only what to search for ("some jazz on the radio" -> "jazz").
        for phrase in ("on spotify", "from spotify", "on the radio", "from my library", "from my music",
                       "from my local music", "my music", "local music"):
            q = q.replace(phrase, " ")
        q = " ".join(q.split())
        kind = None
        km = re.match(r"^(?:my |the )?(playlist|album|artist|song|track|station|podcast)s? (?:called |named )?(?P<rest>.+)$", q)
        if km:
            kind, q = km.group(1), km.group("rest")
        km2 = re.match(r"^(?:my )?(?P<rest>.+?) (playlist|album|station|podcast)$", q)
        if not km and km2:
            kind, q = km2.group(2), km2.group("rest")
        if q in ("some music", "music", "something", "some tunes", "tunes", "anything", ""):
            q = ""
        q = re.sub(r"^some ", "", q)
        return _i("music.play", query=q or None, source=source, kind=kind)

    r(r"^play (?P<q>.+)$", music_play)
    r(r"^(?:put on|start playing|listen to) (?P<q>.+)$", music_play)

    # ---- weather
    # Questions *about* weather words, not about today's weather: these are for the local model or Claude.
    not_forecast = re.compile(
        r"\b(?:difference between|what causes|what is (?:a |an )?(?:weather|forecast|humidity)\b|why (?:does|do|is|are)\b"
        r"|how (?:does|do|is|are) (?:a |an |the )?(?:rain|snow|weather|forecast|rainbow|sunset|sunrise)\b|made of|formed\b"
        r"|explain|temperature (?:should|does|do|of|for|to)\b|what temperature (?:should|does|do|to)\b"
        r"|how (?:hot|cold|warm) (?:is|are|does|do|should|can) (?!it\b))")
    forecast_context = re.compile(
        r"\b(?:outside|today|tomorrow|tonight|this weekend|this week|right now|later|this (?:morning|afternoon|evening)"
        r"|on (?:mon|tues|wednes|thurs|fri|satur|sun)day)\b")

    def weather(m, t, n):
        if not_forecast.search(t) and not forecast_context.search(t):
            return None
        day = "today"
        for word in ("tomorrow", "this weekend", "weekend", "tonight", "right now", "now", "this week", "today"):
            if word in t:
                day = {"this weekend": "weekend", "right now": "now", "this week": "week"}.get(word, word)
                break
        dm = re.search(r"\bon (monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", t)
        if dm:
            day = dm.group(1)
        aspect = "general"
        for words, a in ((("rain", "umbrella", "wet", "shower", "drizzle"), "rain"),
                         (("snow",), "snow"), (("wind", "windy", "gust"), "wind"),
                         (("temperature", "hot", "cold", "warm", "chilly", "degrees", "freezing"), "temperature"),
                         (("sunrise", "sun rise", "sun come up"), "sunrise"), (("sunset", "sun set", "dark"), "sunset"),
                         (("humid", "humidity"), "humidity"), (("feel like", "feels like"), "feels_like")):
            if any(w in t for w in words):
                aspect = a
                break
        lm = re.search(r"\bin (?P<loc>[a-z][a-z .'-]+?)(?: today| tomorrow| this weekend| at the weekend| on \w+day|$)", t)
        loc = lm.group("loc").strip() if lm and lm.group("loc") not in ("the morning", "the afternoon", "the evening") else None
        return _i("weather.query", day=day, aspect=aspect, location=loc)

    r(r"\b(weather|forecast|rain|raining|umbrella|temperature|how (hot|cold|warm)|sunrise|sunset|windy|snow|"
      r"degrees outside|humid)\b", weather)

    # ---- news
    def news(m, t, n):
        cat = "general"
        for word, c in NEWS_CATEGORIES.items():
            if re.search(r"\b" + re.escape(word) + r"\b", t):
                cat = c
                break
        return _i("news.headlines", category=cat)

    r(r"\b(news|headlines)\b", news)

    # ---- smart home
    def power(m, t, n):
        target = m.group("target").strip()
        target = re.sub(r"^(the|my)\s+", "", target)
        g = m.groupdict()
        state = g.get("state") or g.get("state2")
        return _i("smarthome.power", target=target, on=state == "on")

    r(r"^(?:turn|switch|put) (?P<state>on|off) (?:the |my )?(?P<target>.+)$", power)
    r(r"^(?:turn|switch|put) (?:the |my )?(?P<target>.+?) (?P<state2>on|off)$", power)

    def brightness(m, t, n):
        val = words_to_number((m.group("pct") or "").strip())
        if val is None:
            return None
        target = re.sub(r"^(the|my)\s+", "", m.group("target").strip())
        return _i("smarthome.brightness", target=target, percent=int(max(0, min(100, val))))

    r(r"^(?:turn|set|dim|bring|put) (?:the |my )?(?P<target>.+?) (?:down |up )?(?:to |at )(?P<pct>[a-z0-9 ]+?)(?: ?percent| ?%)$",
      brightness)
    r(r"^(?:set|make|turn|change) (?:the |my )?(?P<target>.+?) (?:to |)(?P<colour>" + "|".join(sorted(COLOURS, key=len, reverse=True)) + r")$",
      lambda m, t, n: _i("smarthome.colour", target=re.sub(r"^(the|my)\s+", "", m.group("target")),
                         colour=m.group("colour"), hex=COLOURS[m.group("colour")]))
    r(r"^(?:dim|brighten) (?:the |my )?(?P<target>.+)$",
      lambda m, t, n: _i("smarthome.brightness", target=m.group("target"),
                         percent=30 if t.startswith("dim") else 100))
    r(r"^(?:is|are) (?:the |my )?(?P<target>.+?) (?:on|off)$", lambda m, t, n: _i("smarthome.state", target=m.group("target")))

    # ---- routines
    r(r"^(good ?morning|morning)$", lambda m, t, n: _i("routine.run", name="good morning", trigger=t))
    r(r"^(good ?night|night night|i am going to bed|bedtime)$", lambda m, t, n: _i("routine.run", name="goodnight", trigger=t))
    r(r"^(?:run|start|do|activate) (?:my |the )?(?P<name>.+?)(?: routine)$",
      lambda m, t, n: _i("routine.run", name=m.group("name"), trigger=t))

    # ---- computer companion
    r(r"^(?:open|launch|start|load) (?:up )?(?P<app>.+?)(?: on (?:my |the )?(?P<pc>computer|pc|laptop|desktop|[a-z0-9]+(?: [a-z0-9]+){0,2}))?$",
      lambda m, t, n: None if re.search(r"\b(timer|alarm|routine|conversation|training)\b", t) else
      _i("computer.open", app=m.group("app"), computer=m.group("pc")))
    r(r"\bhow much (?P<what>ram|memory|cpu|storage|disk space|disk|gpu)\b.*\b(?:using|used|left|free|available)\b|"
      r"\b(?P<what2>cpu|ram|memory|gpu|disk|storage) usage\b|\bcomputer performance\b|\bhow is my computer\b",
      lambda m, t, n: _i("computer.stats", metric=(m.group("what") or m.group("what2") or "all")))
    r(r"^lock (?:my |the )?(?:computer|pc|laptop|screen)$", lambda m, t, n: _i("computer.lock"))

    # ---- calendar & email
    r(r"\b(?:what is|what has|what have i got|anything) (?:on )?(?:my )?(?:calendar|diary|schedule|agenda)|"
      r"\bmy (?:calendar|schedule|agenda|diary)\b|\bwhat am i doing (?:today|tomorrow)\b|\bany (?:meetings|events)\b",
      lambda m, t, n: _i("calendar.agenda", day="tomorrow" if "tomorrow" in t else "today"))
    r(r"\b(?:new |any |unread |read |check )(?:my )?e-?mails?\b|\bdo i have (?:any )?(?:new )?e-?mails?\b|\bmy inbox\b",
      lambda m, t, n: _i("email.check"))
    r(r"^(?:send|write) (?:an )?e-?mail to (?P<to>.+?) (?:saying|about|that) (?P<body>.+)$",
      lambda m, t, n: _i("email.draft", to=m.group("to"), body=m.group("body")))
    r(r"^(?:send|write) (?:an )?e-?mail to (?P<to>\S+) (?P<body>.+)$",
      lambda m, t, n: _i("email.draft", to=m.group("to"), body=m.group("body")))

    # ---- arithmetic (worked out exactly, never by a language model)
    def maths(m, t, n):
        expr = parse_sum(t)
        return _i("maths.calculate", expression=expr) if expr else None

    r(r"^(?:what is|what does|how much is|calculate|work out|compute|what are) ", maths)

    # ---- spelling (letter by letter, exactly: small language models are poor at this)
    r(r"^(?:how (?:do|does|would|should|can) (?:you|i|one|we) spell|spell)(?: the word)? (?P<word>[a-z][a-z'-]{0,39})$",
      lambda m, t, n: _i("words.spell", word=m.group("word")))
    r(r"^how (?:is|do you write|do you spell) (?:the word )?(?P<word>[a-z][a-z'-]{0,39}) (?:spelt|spelled|spelt out)$",
      lambda m, t, n: _i("words.spell", word=m.group("word")))

    # ---- search (explicit)
    r(r"^(?:search|look up|search the web|search wikipedia|google|find information) (?:for |about |on )?(?P<q>.+)$",
      lambda m, t, n: _i("search.query", query=m.group("q")))

    # ---- status & help
    r(r"\b(system status|status report|how are you( doing)?|are you (ok|working|online)|diagnostics)\b",
      lambda m, t, n: _i("system.status"))
    r(r"\b(what can you do|help me|what are your (features|commands)|list (your )?commands)\b|^help$",
      lambda m, t, n: _i("help"))
    r(r"^(thanks|thank you|cheers|ta|thank you jarvis|nice one|good job|well done)$", lambda m, t, n: _i("smalltalk.thanks"))
    r(r"^(hello|hi|hey|hiya|good (afternoon|evening))$", lambda m, t, n: _i("smalltalk.greeting"))
    r(r"^(who are you|what are you|what is your name|introduce yourself)$", lambda m, t, n: _i("smalltalk.identity"))


class _DummyGroup:
    def group(self, _name):
        return None
