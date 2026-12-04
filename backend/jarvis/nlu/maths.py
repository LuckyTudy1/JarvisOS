"""Spoken arithmetic: "what's twenty three times seventeen", "15 percent of 80", "square root of 144".

Small language models get sums wrong, so JARVIS works them out itself. This is a tiny
recursive-descent parser over a fixed vocabulary. Nothing is passed to ``eval``. Anything it
doesn't fully understand returns ``None`` and is left for the question-answering path.
"""

from __future__ import annotations

import math
import re

from .numbers import words_to_number

_NUMBER_WORDS = set(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million "
    "and a half quarter point".split())

# Longest phrases first. Each becomes one operator token.
_OPERATORS = [
    ("to the power of", "^"), ("multiplied by", "*"), ("divided by", "/"), ("square root of", "sqrt"),
    ("the square root of", "sqrt"), ("percent of", "%of"), ("per cent of", "%of"), ("% of", "%of"),
    ("take away", "-"), ("subtract", "-"), ("minus", "-"), ("plus", "+"), ("add", "+"), ("times", "*"),
    ("x", "*"), ("over", "/"), ("squared", "sq"), ("cubed", "cube"), ("+", "+"), ("-", "-"), ("*", "*"),
    ("×", "*"), ("/", "/"), ("÷", "/"), ("^", "^"), ("(", "("), (")", ")"),
]
_PREFIX = re.compile(r"^(?:what is|what does|how much is|calculate|work out|compute|what are) (?P<expr>.+?)"
                     r"(?: equal| make| come to)?$")
MAX_ABS = 1e15


class MathsError(ValueError):
    pass


def _tokenise(expr: str) -> list[str | float]:
    text = expr.lower().replace(",", "")
    text = re.sub(r"(\d)\s*%", r"\1 %", text)
    text = re.sub(r"([()+*/^×÷-])", r" \1 ", text)
    words = text.split()
    tokens: list[str | float] = []
    i = 0
    while i < len(words):
        for phrase, op in _OPERATORS:
            n = len(phrase.split())
            if words[i:i + n] == phrase.split():
                if op == "-" and phrase == "-" and (not tokens or isinstance(tokens[-1], str) and tokens[-1] != ")"):
                    op = "neg"
                tokens.append(op)
                i += n
                break
        else:
            j = i
            while j < len(words) and (re.fullmatch(r"\d+(\.\d+)?", words[j]) or words[j] in _NUMBER_WORDS):
                j += 1
            if j == i:
                raise MathsError(f"not a sum: {words[i]!r}")
            chunk = words[i:j]
            while chunk and chunk[-1] in ("and", "a"):  # "seven and" belongs to the next operator
                chunk.pop()
                j -= 1
            value = words_to_number(" ".join(chunk).replace(" point ", "."))
            if value is None:
                raise MathsError(f"not a number: {' '.join(chunk)!r}")
            tokens.append(float(value))
            i = j
    return tokens


class _Parser:
    def __init__(self, tokens: list[str | float]):
        self.t = tokens
        self.i = 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def expr(self) -> float:
        value = self.term()
        while self.peek() in ("+", "-"):
            op = self.take()
            rhs = self.term()
            value = value + rhs if op == "+" else value - rhs
        return value

    def term(self) -> float:
        value = self.power()
        while self.peek() in ("*", "/", "%of"):
            op = self.take()
            rhs = self.power()
            if op == "*":
                value *= rhs
            elif op == "/":
                if rhs == 0:
                    raise ZeroDivisionError
                value /= rhs
            else:
                value = value / 100 * rhs
        return value

    def power(self) -> float:
        base = self.unary()
        if self.peek() == "^":
            self.take()
            exponent = self.power()
            if abs(exponent) > 64:
                raise MathsError("exponent too large")
            base = base ** exponent
        return base

    def unary(self) -> float:
        tok = self.peek()
        if tok == "neg":
            self.take()
            return -self.unary()
        if tok == "sqrt":
            self.take()
            value = self.unary()
            if value < 0:
                raise MathsError("square root of a negative number")
            return math.sqrt(value)
        return self.postfix()

    def postfix(self) -> float:
        value = self.atom()
        while self.peek() in ("sq", "cube"):
            value = value ** (2 if self.take() == "sq" else 3)
        return value

    def atom(self) -> float:
        tok = self.take()
        if isinstance(tok, float):
            return tok
        if tok == "(":
            value = self.expr()
            if self.take() != ")":
                raise MathsError("unbalanced brackets")
            return value
        raise MathsError(f"unexpected {tok!r}")


def evaluate(expr: str) -> float:
    tokens = _tokenise(expr)
    if not any(isinstance(t, str) and t not in ("(", ")") for t in tokens):
        raise MathsError("no operation")  # a bare number is not a sum
    p = _Parser(tokens)
    value = p.expr()
    if p.peek() is not None:
        raise MathsError("trailing words")
    if not math.isfinite(value) or abs(value) > MAX_ABS:
        raise MathsError("number too large")
    return value


def parse_sum(normalised: str) -> str | None:
    """The expression in a request like "what is 23 times 17", if it is a sum JARVIS can do."""
    m = _PREFIX.match(normalised)
    if not m:
        return None
    expr = m.group("expr").strip()
    try:
        evaluate(expr)
    except ZeroDivisionError:
        return expr
    except (MathsError, OverflowError):
        return None
    return expr


def say_number(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return f"{int(round(value)):,}"
    text = f"{value:,.3f}".rstrip("0").rstrip(".")
    return text


def answer(expr: str) -> str:
    try:
        value = evaluate(expr)
    except ZeroDivisionError:
        return "You can't divide by zero."
    spoken = re.sub(r"\s+", " ", expr).strip()
    approx = "" if abs(value - round(value, 3)) < 1e-12 else "about "
    return f"{spoken[0].upper() + spoken[1:]} is {approx}{say_number(value)}."
