"""Unit converter: an example JARVIS plugin.

"Jarvis, convert 5 miles to kilometres" / "how many grams in 3 pounds" /
"what is 180 fahrenheit in celsius". Works offline. Also offers Claude a ``convert`` tool.
"""

from __future__ import annotations

import re

from jarvis_sdk import Plugin, Request, Response, intent, tool

# unit -> (dimension, factor to the base unit)
UNITS: dict[str, tuple[str, float]] = {}


def _add(dimension: str, factor: float, *names: str) -> None:
    for n in names:
        UNITS[n] = (dimension, factor)


_add("length", 1.0, "metre", "metres", "meter", "meters", "m")
_add("length", 1000.0, "kilometre", "kilometres", "kilometer", "kilometers", "km", "k")
_add("length", 0.01, "centimetre", "centimetres", "centimeter", "centimeters", "cm")
_add("length", 0.001, "millimetre", "millimetres", "millimeter", "millimeters", "mm")
_add("length", 1609.344, "mile", "miles")
_add("length", 0.9144, "yard", "yards")
_add("length", 0.3048, "foot", "feet", "ft")
_add("length", 0.0254, "inch", "inches")
_add("mass", 1.0, "kilogram", "kilograms", "kilo", "kilos", "kg")
_add("mass", 0.001, "gram", "grams", "g")
_add("mass", 0.45359237, "pound", "pounds", "lb", "lbs")
_add("mass", 0.028349523125, "ounce", "ounces", "oz")
_add("mass", 6.35029318, "stone", "stones")
_add("volume", 1.0, "litre", "litres", "liter", "liters", "l")
_add("volume", 0.001, "millilitre", "millilitres", "milliliter", "milliliters", "ml")
_add("volume", 0.56826125, "pint", "pints")  # imperial
_add("volume", 4.54609, "gallon", "gallons")  # imperial
_add("volume", 0.24, "cup", "cups")  # metric cup
_add("volume", 0.015, "tablespoon", "tablespoons", "tbsp")
_add("volume", 0.005, "teaspoon", "teaspoons", "tsp")
_add("speed", 1.0, "kilometres per hour", "kilometers per hour", "kph", "km/h")
_add("speed", 1.609344, "miles per hour", "mph")
_add("speed", 3.6, "metres per second", "meters per second")
_add("temperature", 0.0, "celsius", "centigrade", "degrees celsius", "c")
_add("temperature", 0.0, "fahrenheit", "degrees fahrenheit", "f")
_add("temperature", 0.0, "kelvin")

WORD_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
                "thirty": 30, "forty": 40, "fifty": 50, "hundred": 100, "half": 0.5, "a half": 0.5}


class ConversionError(ValueError):
    pass


def _unit(name: str) -> tuple[str, str, float]:
    key = name.strip().lower()
    if key not in UNITS:
        key = key.removeprefix("degrees ").strip()
    if key not in UNITS:
        raise ConversionError(f"I don't know the unit {name}.")
    dim, factor = UNITS[key]
    return key, dim, factor


def _to_celsius(v: float, unit: str) -> float:
    if unit.endswith("fahrenheit") or unit == "f":
        return (v - 32) * 5 / 9
    if unit == "kelvin":
        return v - 273.15
    return v


def _from_celsius(v: float, unit: str) -> float:
    if unit.endswith("fahrenheit") or unit == "f":
        return v * 9 / 5 + 32
    if unit == "kelvin":
        return v + 273.15
    return v


def convert(value: float, src: str, dst: str) -> float:
    s, sdim, sf = _unit(src)
    d, ddim, df = _unit(dst)
    if sdim != ddim:
        raise ConversionError(f"I can't convert {sdim} into {ddim}.")
    if sdim == "temperature":
        return _from_celsius(_to_celsius(value, s), d)
    return value * sf / df


def number(text: str) -> float:
    t = text.strip().lower().replace(",", "")
    try:
        return float(t)
    except ValueError:
        pass
    if t in WORD_NUMBERS:
        return float(WORD_NUMBERS[t])
    m = re.fullmatch(r"(\w+) and a half", t)
    if m and m.group(1) in WORD_NUMBERS:
        return WORD_NUMBERS[m.group(1)] + 0.5
    raise ConversionError(f"I didn't catch the number {text}.")


def speak_number(v: float, decimals: int) -> str:
    rounded = round(v, decimals)
    if rounded == int(rounded):
        return f"{int(rounded):,}"
    return f"{rounded:,.{decimals}f}".rstrip("0").rstrip(".")


def unit_label(name: str, value: float) -> str:
    key = name.lower()
    short = {"km": "kilometres", "k": "kilometres", "m": "metres", "cm": "centimetres", "mm": "millimetres",
             "ft": "feet", "kg": "kilograms", "g": "grams", "lb": "pounds", "lbs": "pounds", "oz": "ounces",
             "l": "litres", "ml": "millilitres", "mph": "miles per hour", "kph": "kilometres per hour",
             "km/h": "kilometres per hour", "c": "degrees Celsius", "f": "degrees Fahrenheit",
             "celsius": "degrees Celsius", "fahrenheit": "degrees Fahrenheit", "centigrade": "degrees Celsius",
             "tbsp": "tablespoons", "tsp": "teaspoons"}
    label = short.get(key, key)
    if value == 1 and label.endswith("s") and not label.startswith("degrees") and " per " not in label:
        label = {"feet": "foot", "inches": "inch"}.get(label, label[:-1])
    return label


UNIT_RX = r"(?P<{name}>[a-z/]+(?: per (?:hour|second))?|degrees [a-z]+)"
NUM_RX = r"(?P<value>-?[\d.,]+|[a-z]+(?: and a half)?)"


class UnitConverter(Plugin):
    def setup(self, ctx) -> None:
        self.ctx = ctx
        self.decimals = int(ctx.settings.get("decimals", 2))
        src, dst = UNIT_RX.format(name="src"), UNIT_RX.format(name="dst")
        ctx.register_command(rf"^convert {NUM_RX} {src} (?:in|to|into) {dst}$", "unit_converter.convert")
        ctx.register_command(rf"^(?:what is|what's|how much is) {NUM_RX} {src} (?:in|to|into) {dst}$",
                             "unit_converter.convert")
        ctx.register_command(rf"^how many {dst} (?:are )?(?:in|is) {NUM_RX} {src}$", "unit_converter.convert")

    @intent("unit_converter.convert")
    def convert_command(self, req: Request) -> Response:
        try:
            value = number(req.slots["value"])
            result = convert(value, req.slots["src"], req.slots["dst"])
        except ConversionError as exc:
            return Response(str(exc), error=True)
        src, dst = req.slots["src"], req.slots["dst"]
        return Response(f"{speak_number(value, self.decimals)} {unit_label(src, value)} is "
                        f"{speak_number(result, self.decimals)} {unit_label(dst, result)}.",
                        data={"value": value, "from": src, "to": dst, "result": result})

    @tool("convert", "Convert a quantity between units of length, mass, volume, speed or temperature.",
          {"type": "object", "properties": {"value": {"type": "number"}, "from_unit": {"type": "string"},
                                            "to_unit": {"type": "string"}},
           "required": ["value", "from_unit", "to_unit"], "additionalProperties": False})
    def convert_tool(self, inp: dict) -> dict:
        try:
            return {"result": convert(float(inp["value"]), inp["from_unit"], inp["to_unit"])}
        except ConversionError as exc:
            return {"error": str(exc)}
