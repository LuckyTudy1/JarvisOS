"""Intent parser and spoken number/time parsing (British English)."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from jarvis.nlu.numbers import (parse_duration, parse_recurrence, parse_time, speak_duration, speak_time,
                                strip_time_phrases, words_to_number)
from jarvis.nlu.parser import IntentParser, normalise

LONDON = ZoneInfo("Europe/London")
NOW = datetime(2026, 12, 3, 15, 0, tzinfo=LONDON)  # a Thursday afternoon


@pytest.fixture
def parser():
    return IntentParser(lambda: NOW)


@pytest.mark.parametrize("text,seconds", [
    ("ten minutes", 600), ("10 minutes", 600), ("an hour and a half", 5400), ("half an hour", 1800),
    ("1h 30m", 5400), ("a couple of minutes", 120), ("ninety seconds", 90), ("a quarter of an hour", 900),
    ("set a 5 minute timer", 300), ("two and a half hours", 9000), ("twenty five minutes", 1500),
])
def test_durations(text, seconds):
    assert parse_duration(text) == seconds


def test_words_to_number():
    assert words_to_number("twenty five") == 25
    assert words_to_number("one hundred") == 100
    assert words_to_number("banana") is None


@pytest.mark.parametrize("text,prefer,expected", [
    ("wake me up at seven tomorrow morning", "morning", datetime(2026, 12, 4, 7, 0)),
    ("at six", "next", datetime(2026, 12, 3, 18, 0)),
    ("at half past six", "next", datetime(2026, 12, 3, 18, 30)),
    ("at quarter to eight", "next", datetime(2026, 12, 3, 19, 45)),
    ("at twenty past seven", "next", datetime(2026, 12, 3, 19, 20)),
    ("at 25 to 9", "next", datetime(2026, 12, 3, 20, 35)),
    ("quarter past 9 tomorrow", "next", datetime(2026, 12, 4, 9, 15)),
    ("for 6:30", "morning", datetime(2026, 12, 4, 6, 30)),
    ("tomorrow at 3", "next", datetime(2026, 12, 4, 15, 0)),
    ("at noon", "next", datetime(2026, 12, 4, 12, 0)),
    ("on friday at 9am", "next", datetime(2026, 12, 4, 9, 0)),
    ("in 20 minutes", "next", datetime(2026, 12, 3, 15, 20)),
])
def test_parse_time(text, prefer, expected):
    ts = parse_time(text, NOW, prefer)
    assert ts is not None, text
    assert ts.when.replace(tzinfo=None) == expected


def test_parse_time_rejects_bare_numbers():
    assert parse_time("I have 3 cats", NOW) is None


def test_recurrence():
    assert parse_recurrence("every weekday") == {"type": "weekdays"}
    assert parse_recurrence("every day at 8") == {"type": "daily"}
    assert parse_recurrence("every monday and friday") == {"type": "weekly", "days": [0, 4]}
    assert parse_recurrence("every monday, wednesday and friday") == {"type": "weekly", "days": [0, 2, 4]}
    assert parse_recurrence("on mondays and fridays") == {"type": "weekly", "days": [0, 4]}
    assert parse_recurrence("tomorrow") is None


def test_speech_helpers():
    assert speak_time(datetime(2026, 12, 4, 7, 0, tzinfo=LONDON), NOW) == "7am tomorrow"
    assert speak_time(datetime(2026, 12, 3, 18, 30, tzinfo=LONDON), NOW) == "6:30pm"
    assert speak_time(datetime(2026, 12, 3, 12, 0, tzinfo=LONDON)) == "midday"
    assert speak_duration(5400) == "1 hour and 30 minutes"
    assert speak_duration(45) == "45 seconds"
    assert strip_time_phrases("every day at 8am to take my tablets") == "to take my tablets"


def test_normalise():
    assert normalise("Jarvis, what's the time?") == "what is the time"
    assert normalise("Hey Jarvis could you please set a timer for 5 minutes") == "set a timer for 5 minutes"


# The example phrases from the product brief
@pytest.mark.parametrize("text,intent,slots", [
    ("Jarvis, set a timer for ten minutes.", "timer.set", {"seconds": 600}),
    ("Jarvis, wake me up at seven tomorrow morning.", "alarm.set", {}),
    ("Jarvis, remind me to do my homework at six.", "reminder.set", {"message": "do your homework"}),
    ("Jarvis, how long is left on my timer?", "timer.query", {}),
    ("Jarvis, use Sonnet for this question.", "model.use", {"family": "sonnet"}),
    ("Jarvis, what model are you using?", "model.query", {}),
    ("Jarvis, forget this conversation.", "conversation.forget", {}),
    ("Jarvis, turn my lights down to 30 percent.", "smarthome.brightness", {"target": "lights", "percent": 30}),
    ("Jarvis, think deeply about this.", "model.deep", {}),
    ("Jarvis, switch back to Haiku.", "model.reset", {}),
    ("Jarvis, change the default model to Sonnet.", "model.set_default", {"family": "sonnet"}),
    ("Jarvis, what's the weather like tomorrow?", "weather.query", {"day": "tomorrow"}),
    ("Jarvis, do I need an umbrella?", "weather.query", {"aspect": "rain"}),
    ("Jarvis, what's the latest tech news?", "news.headlines", {"category": "technology"}),
    ("Jarvis, play Radio 4", "music.play", {"query": "radio 4", "source": "radio"}),
    # the source is its own slot, so it isn't searched for as part of the name
    ("Jarvis, play some jazz on the radio", "music.play", {"query": "jazz", "source": "radio"}),
    ("Jarvis, play some jazz from my music", "music.play", {"query": "jazz", "source": "local"}),
    ("Jarvis, play my music", "music.play", {"query": None, "source": "local"}),
    ("Jarvis, open Firefox on the study PC", "computer.open", {"app": "firefox", "computer": "study pc"}),
    ("Jarvis, stop", "control.stop", {}),
    ("Jarvis, be quiet", "control.stop", {}),
    ("Jarvis, repeat that", "control.repeat", {}),
    ("Jarvis, cancel the pasta timer", "timer.cancel", {"name": "pasta"}),
    ("Jarvis, set a pasta timer for 8 minutes", "timer.set", {"seconds": 480, "name": "pasta"}),
    ("Jarvis, snooze", "alarm.snooze", {}),
    ("Jarvis, start voice training", "training.start", {}),
    ("Jarvis, remember that the spare key is under the plant pot", "memory.save",
     {"fact": "the spare key is under the plant pot"}),
    ("Jarvis, what tasks are currently running?", "tasks.list", {}),
    ("Jarvis, how much RAM is my computer using?", "computer.stats", {"metric": "ram"}),
    ("Jarvis, turn the volume up", "volume.up", {}),
    ("Jarvis, set the volume to 7", "volume.set", {"level": 70}),
    ("Jarvis, good morning", "routine.run", {"name": "good morning"}),
    ("Jarvis", "wake.only", {}),
])
def test_brief_phrases(parser, text, intent, slots):
    got = parser.parse(text)
    assert got is not None, text
    assert got.name == intent, (text, got.name, got.slots)
    for k, v in slots.items():
        assert got.slots.get(k) == v, (text, got.slots)


def test_alarm_and_reminder_times(parser):
    alarm = parser.parse("wake me up at seven tomorrow morning")
    assert alarm.slots["when"].replace(tzinfo=None) == datetime(2026, 12, 4, 7, 0)
    rem = parser.parse("remind me every day at 8am to take my tablets")
    assert rem.slots["message"] == "take your tablets"
    assert rem.slots["recurrence"] == {"type": "daily"}
    missing = parser.parse("set an alarm")
    assert missing.slots.get("missing") == "time"


def test_questions_fall_through_to_claude(parser):
    for q in ("explain how black holes form", "what's the capital of Australia",
              "write me a short poem about Leeds"):
        assert parser.parse(q) is None, q


def test_model_use_with_inline_question(parser):
    i = parser.parse("use opus for this: explain quantum tunnelling")
    assert i.slots == {"family": "opus", "query": "explain quantum tunnelling", "permanent": False}


def test_plugin_rules(parser):
    parser.add_rule(r"^convert (?P<amount>\d+) (?P<src>\w+) to (?P<dst>\w+)$", "units.convert", "unit_converter")
    i = parser.parse("Jarvis, convert 5 miles to kilometres")
    assert i.name == "units.convert" and i.source == "unit_converter" and i.slots["src"] == "miles"
    parser.remove_rules("unit_converter")
    assert parser.parse("convert 5 miles to kilometres") is None


@pytest.mark.parametrize("text,is_weather", [
    ("what's the weather like", True), ("will it rain tomorrow", True), ("what's the temperature outside", True),
    ("how hot is it today", True), ("how cold will it be tonight", True), ("what's the temperature in Leeds", True),
    ("is it going to snow on Saturday", True), ("do I need an umbrella", True),
    ("what temperature should a fridge be", False), ("what's the difference between weather and climate", False),
    ("what is the temperature of the sun", False), ("how hot is the sun", False), ("why does it rain", False),
    ("what causes snow", False), ("how is rain formed", False), ("what temperature does water boil at", False),
])
def test_questions_about_weather_words_are_not_forecasts(parser, text, is_weather):
    intent = parser.parse(text)
    assert (intent is not None and intent.name == "weather.query") is is_weather
