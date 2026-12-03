"""Voice training: corrections, custom vocabulary and accuracy tracking.

What this does (and does not do): it does NOT retrain or fine-tune the speech-recognition
model. It improves results with three honest mechanisms:

1. **Corrections** - phrases the recogniser repeatedly mishears are rewritten after
   recognition ("jervis" -> "Jarvis", "set a time for" -> "set a timer for").
2. **Vocabulary hints** - names and terms are passed to the recogniser as a prompt/hotword
   list, which biases Whisper towards them.
3. **Measurement** - every confirmed or corrected example is logged so recognition accuracy
   (word error rate) can be tracked over time on the training dashboard.

Audio is not stored unless ``privacy.retain_training_audio`` is enabled by the owner.
"""

from __future__ import annotations

import difflib
import re
from typing import Any

from ..db import Database, utcnow

# Phrases offered during guided training: they cover the wake word, numbers, times and the
# commands people use most, in British English.
TEST_PHRASES = [
    "Jarvis, set a timer for ten minutes",
    "Jarvis, what's the weather like tomorrow",
    "Jarvis, wake me up at half past six",
    "Jarvis, remind me to put the bins out at eight",
    "Jarvis, turn the living room lights down to thirty percent",
    "Jarvis, play Radio 4",
    "Jarvis, what time is it",
    "Jarvis, how long is left on my timer",
    "Jarvis, use Sonnet for this question",
    "Jarvis, what's the latest technology news",
    "Jarvis, turn the volume up",
    "Jarvis, cancel the pasta timer",
]


_NUMBER_WORDS = {w: str(n) for n, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())} | {"twenty": "20", "thirty": "30", "forty": "40", "fifty": "50",
                                               "sixty": "60", "hundred": "100"}


def words(text: str, numbers_as_digits: bool = True) -> list[str]:
    """Lower-case words with punctuation removed; number words become digits ("ten" == "10") for scoring."""
    raw = re.sub(r"[^\w\s']", " ", text.lower()).split()
    return [_NUMBER_WORDS.get(w, w) for w in raw] if numbers_as_digits else raw


def word_error_rate(reference: str, hypothesis: str) -> float:
    ref, hyp = words(reference), words(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    # Levenshtein distance over words
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1] / len(ref)


def _phrase_key(text: str) -> tuple[str, ...]:
    """Words of a sentence without a leading "Jarvis" (the wake word may or may not be transcribed)."""
    w = words(text)
    return tuple(w[1:] if w[:1] == ["jarvis"] else w)


_TEST_KEYS = {_phrase_key(p): p for p in TEST_PHRASES}


def test_phrase_for(text: str | None) -> str | None:
    """The test phrase this sentence is, if it is one ("ten" and "10" count as the same)."""
    return _TEST_KEYS.get(_phrase_key(text)) if text else None


def diff_phrases(heard: str, meant: str) -> list[tuple[str, str]]:
    """Find the differing word spans between what was heard and what was meant."""
    a, b = words(heard, False), words(meant, False)
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b).get_opcodes():
        if tag == "replace" and 0 < i2 - i1 <= 3 and 0 < j2 - j1 <= 3:
            out.append((" ".join(a[i1:i2]), " ".join(b[j1:j2])))
    return out


class TrainingManager:
    def __init__(self, db: Database, config_getter):
        self.db = db
        self._config = config_getter
        self._cache: list[tuple[re.Pattern, str]] | None = None

    # ------------------------------------------------------------------ corrections
    def _compiled(self) -> list[tuple[re.Pattern, str]]:
        if self._cache is None:
            rows = self.db.query("SELECT heard, replacement FROM corrections WHERE enabled = 1 "
                                 "ORDER BY length(heard) DESC")
            self._cache = [(re.compile(r"(?<!\w)" + re.escape(r["heard"]) + r"(?!\w)", re.I), r["replacement"])
                           for r in rows]
        return self._cache

    def apply(self, text: str) -> str:
        for rx, repl in self._compiled():
            text = rx.sub(repl, text)
        return text

    def add_correction(self, heard: str, replacement: str) -> int:
        heard, replacement = heard.strip(), replacement.strip()
        if not heard or not replacement or heard.lower() == replacement.lower():
            raise ValueError("a correction needs different 'heard' and 'replacement' text")
        if len(heard) > 120 or len(replacement) > 120:
            raise ValueError("corrections are limited to 120 characters")
        existing = self.db.query_one("SELECT id, count FROM corrections WHERE heard = ?", (heard,))
        self._cache = None
        if existing:
            self.db.update("corrections", "id", existing["id"],
                           {"replacement": replacement, "count": existing["count"] + 1, "enabled": 1})
            return existing["id"]
        return self.db.insert("corrections", {"heard": heard, "replacement": replacement, "created_at": utcnow()})

    def corrections(self) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM corrections ORDER BY count DESC, id DESC")

    def set_correction_enabled(self, cid: int, enabled: bool) -> None:
        self.db.update("corrections", "id", cid, {"enabled": enabled})
        self._cache = None

    def delete_correction(self, cid: int) -> None:
        self.db.execute("DELETE FROM corrections WHERE id = ?", (cid,))
        self._cache = None

    # ------------------------------------------------------------------ vocabulary
    def add_vocabulary(self, phrase: str, kind: str = "term", pronunciation: str | None = None) -> int:
        phrase = phrase.strip()
        if not phrase or len(phrase) > 80:
            raise ValueError("vocabulary entries must be 1-80 characters")
        row = self.db.query_one("SELECT id FROM vocabulary WHERE phrase = ?", (phrase,))
        if row:
            return row["id"]
        return self.db.insert("vocabulary", {"phrase": phrase, "kind": kind, "pronunciation": pronunciation,
                                             "created_at": utcnow()})

    def vocabulary(self) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM vocabulary ORDER BY phrase")

    def delete_vocabulary(self, vid: int) -> None:
        self.db.execute("DELETE FROM vocabulary WHERE id = ?", (vid,))

    def hotwords(self) -> list[str]:
        return [r["phrase"] for r in self.db.query("SELECT phrase FROM vocabulary ORDER BY id LIMIT 60")]

    # ------------------------------------------------------------------ examples
    def record(self, recognised: str, confirmed: str | None, outcome: str, source: str = "voice",
               is_test: bool = False, audio_path: str | None = None) -> int:
        """outcome: confirmed | corrected | manual | rejected. An example whose confirmed text is one of
        the test phrases is kept apart as a test example, so accuracy on those can be shown separately."""
        is_test = bool(is_test or test_phrase_for(confirmed))
        ex_id = self.db.insert("training_examples", {
            "ts": utcnow(), "recognised": recognised[:500], "confirmed": (confirmed or "")[:500] or None,
            "outcome": outcome, "source": source, "is_test": is_test, "audio_path": audio_path})
        if outcome in ("corrected", "manual") and confirmed:
            for heard, meant in diff_phrases(recognised, confirmed):
                # Only learn a rewrite once it has been seen at least twice, to avoid one-off noise.
                seen = self.db.scalar("SELECT COUNT(*) FROM training_examples WHERE outcome IN ('corrected','manual') "
                                      "AND lower(recognised) LIKE ? AND lower(confirmed) LIKE ?",
                                      (f"%{heard}%", f"%{meant}%"))
                if seen and seen >= 2:
                    self.add_correction(heard, meant)
        return ex_id

    def correct_example(self, ex_id: int, text: str) -> None:
        row = self.db.query_one("SELECT * FROM training_examples WHERE id = ?", (ex_id,))
        if not row:
            raise KeyError(ex_id)
        self.db.update("training_examples", "id", ex_id, {"confirmed": text.strip(), "outcome": "manual",
                                                          "is_test": bool(row["is_test"] or test_phrase_for(text))})
        for heard, meant in diff_phrases(row["recognised"], text):
            self.add_correction(heard, meant)

    def examples(self, limit: int = 100, test_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM training_examples"
        if test_only:
            sql += " WHERE is_test = 1"
        return self.db.query(sql + " ORDER BY id DESC LIMIT ?", (limit,))

    def stats(self) -> dict[str, Any]:
        rows = self.db.query("SELECT recognised, confirmed, outcome, is_test FROM training_examples")
        total = len(rows)
        confirmed = sum(1 for r in rows if r["outcome"] == "confirmed")
        corrected = sum(1 for r in rows if r["outcome"] in ("corrected", "manual"))
        rejected = sum(1 for r in rows if r["outcome"] == "rejected")
        scored = [r for r in rows if r["confirmed"] or r["outcome"] == "confirmed"]
        wers = [word_error_rate(r["confirmed"] or r["recognised"], r["recognised"]) for r in scored]
        # Accuracy on the fixed test phrases, kept apart from everyday sentences: the reference is the
        # phrase as written, and the hypothesis is the first thing JARVIS heard.
        tests = [r for r in scored if r["is_test"]]
        test_wers = [word_error_rate(" ".join(_phrase_key(r["confirmed"] or r["recognised"])),
                                     " ".join(_phrase_key(r["recognised"]))) for r in tests]
        misheard: dict[tuple[str, str], int] = {}
        for r in rows:
            if r["outcome"] in ("corrected", "manual") and r["confirmed"]:
                for pair in diff_phrases(r["recognised"], r["confirmed"]):
                    misheard[pair] = misheard.get(pair, 0) + 1
        common = sorted(misheard.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        return {
            "examples": total,
            "confirmed": confirmed,
            "corrected": corrected,
            "rejected": rejected,
            "test_phrases": {
                "examples": len(tests),
                "right_first_time_percent": round(100 * sum(1 for r in tests if r["outcome"] == "confirmed") / len(tests), 1)
                if tests else None,
                "word_error_rate": round(sum(test_wers) / len(test_wers), 3) if test_wers else None,
            },
            "misunderstood": [{"heard": h, "meant": m, "count": n} for (h, m), n in common],
            "accuracy_percent": round(100 * confirmed / (confirmed + corrected), 1) if confirmed + corrected else None,
            "word_error_rate": round(sum(wers) / len(wers), 3) if wers else None,
            "corrections": self.db.scalar("SELECT COUNT(*) FROM corrections WHERE enabled = 1"),
            "vocabulary": self.db.scalar("SELECT COUNT(*) FROM vocabulary"),
            "training_completed": self._config().voice.training_completed,
            "initial_training": bool(self._config().voice.initial_training and not self._config().voice.training_completed),
            "note": "Corrections and vocabulary hints are applied after/before recognition; the speech model "
                    "itself is not retrained.",
        }

    def status_summary(self) -> dict[str, Any]:
        return self.stats()
