"""Answers JARVIS works out exactly itself, never with a language model: sums and spellings."""

from __future__ import annotations

import pytest

from jarvis.nlu import maths
from jarvis.nlu.parser import normalise


@pytest.mark.parametrize("question,answer", [
    ("What is 23 times 17?", "23 times 17 is 391."),
    ("Jarvis, what's twenty three times seventeen", "Twenty three times seventeen is 391."),
    ("what is 15 percent of 80", "15 percent of 80 is 12."),
    ("what is the square root of 144", "The square root of 144 is 12."),
    ("what is 7 cubed", "7 cubed is 343."),
    ("work out 2 to the power of 10", "2 to the power of 10 is 1,024."),
    ("what is 10 divided by 3", "10 divided by 3 is about 3.333."),
    ("what is 5 divided by 0", "You can't divide by zero."),
    ("how much is 12 plus 30 minus 2", "12 plus 30 minus 2 is 40."),
])
def test_sums_are_worked_out_exactly(question, answer):
    expr = maths.parse_sum(normalise(question))
    assert expr is not None
    assert maths.answer(expr) == answer


@pytest.mark.parametrize("question", ["what is the capital of peru", "what is a prime number", "what is 7",
                                      "what is the time", "what is 2 to the power of 999999", "what is __import__"])
def test_things_that_are_not_sums_are_left_alone(question):
    assert maths.parse_sum(question) is None


async def test_sums_go_to_the_maths_skill_not_claude(runtime):
    r = await runtime.assistant.handle("Jarvis, what is 23 times 17?")
    assert r.intent == "maths.calculate" and r.speech == "23 times 17 is 391."


@pytest.mark.parametrize("question,answer", [
    ("How do you spell necessary?", "Necessary is spelt N, E, C, E, double S, A, R, Y."),
    ("Jarvis, spell accommodation", "Accommodation is spelt A, double C, O, double M, O, D, A, T, I, O, N."),
    ("how is rhythm spelt", "Rhythm is spelt R, H, Y, T, H, M."),
    ("Can you spell the word well-being?", "Well-being is spelt W, E, double L, hyphen, B, E, I, N, G."),
])
async def test_spelling_is_exact(runtime, question, answer):
    r = await runtime.assistant.handle(question)
    assert r.intent == "words.spell" and r.speech == answer
