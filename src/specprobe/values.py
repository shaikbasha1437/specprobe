"""Deterministic valid values for a schema, and the invalid values used by negative tests."""

from __future__ import annotations

import copy
import math
from typing import Any

from .errors import SpecError
from .model import flatten, is_number, schema_type
from .rng import Rng

WORDS = [
    "alpha", "bravo", "charlie", "delta", "echo", "foxtrot",
    "golf", "hotel", "india", "juliet", "kilo", "lima",
]  # fmt: skip
MAX_DEPTH = 4
CYCLE = object()  # returned for a $ref that is already being expanded


def _words(rng: Rng) -> str:
    return rng.pick(WORDS)


def _hex(rng: Rng, digits: int) -> str:
    out = ""
    while len(out) < digits:
        out += format(rng.u32(), "08x")
    return out[:digits]


def string_for_format(fmt: str, rng: Rng) -> str | None:
    if fmt == "date-time":
        month, day, hour = rng.between(1, 12), rng.between(1, 28), rng.between(0, 23)
        return f"2026-{month:02d}-{day:02d}T{hour:02d}:00:00Z"
    if fmt == "date":
        return f"2026-{rng.between(1, 12):02d}-{rng.between(1, 28):02d}"
    if fmt == "time":
        return f"{rng.between(0, 23):02d}:00:00"
    if fmt == "email":
        return f"{_words(rng)}{rng.between(1, 99)}@example.com"
    if fmt == "uuid":
        h = _hex(rng, 32)
        return f"{h[:8]}-{h[8:12]}-4{h[13:16]}-8{h[17:20]}-{h[20:32]}"
    if fmt in ("uri", "url", "iri"):
        return f"https://example.com/{_words(rng)}"
    if fmt == "hostname":
        return f"{_words(rng)}.example.com"
    if fmt == "ipv4":
        return f"192.0.2.{rng.between(1, 254)}"
    if fmt == "ipv6":
        return f"2001:db8::{rng.between(1, 255):x}"
    if fmt == "byte":
        return "c3BlY3Byb2Jl"
    return None


def _atoms(pattern: str) -> list[tuple[list[str], int, int]] | None:
    """Parse a small regex subset into (choices, min, max) atoms, or None when unsupported."""
    atoms: list[tuple[list[str], int, int]] = []
    i, n = 0, len(pattern)
    digits = list("0123456789")
    word = list("abcdefghijklmnopqrstuvwxyz0123456789_")
    while i < n:
        c = pattern[i]
        if c in "^$":
            i += 1
            continue
        if c in "()|":
            return None
        if c == "[":
            j = pattern.find("]", i + 2)
            if j < 0:
                return None
            body = pattern[i + 1 : j]
            if body.startswith("^"):
                return None
            choices: list[str] = []
            k = 0
            while k < len(body):
                if k + 2 < len(body) and body[k + 1] == "-":
                    lo, hi = ord(body[k]), ord(body[k + 2])
                    if hi < lo or hi - lo > 200:
                        return None
                    choices.extend(chr(x) for x in range(lo, hi + 1))
                    k += 3
                elif body[k] == "\\" and k + 1 < len(body):
                    esc = body[k + 1]
                    choices.extend(digits if esc == "d" else word if esc == "w" else [esc])
                    k += 2
                else:
                    choices.append(body[k])
                    k += 1
            if not choices:
                return None
            atom = choices
            i = j + 1
        elif c == "\\":
            if i + 1 >= n:
                return None
            esc = pattern[i + 1]
            atom = digits if esc == "d" else word if esc == "w" else [" "] if esc == "s" else [esc]
            if esc in "DWSbB":
                return None
            i += 2
        elif c == ".":
            atom = list("abcdefghijklmnopqrstuvwxyz")
            i += 1
        elif c in "*+?{":
            return None
        else:
            atom = [c]
            i += 1
        lo_n, hi_n = 1, 1
        if i < n and pattern[i] in "*+?":
            lo_n, hi_n = {"*": (0, 3), "+": (1, 3), "?": (0, 1)}[pattern[i]]
            i += 1
        elif i < n and pattern[i] == "{":
            j = pattern.find("}", i)
            if j < 0:
                return None
            spec = pattern[i + 1 : j]
            parts = spec.split(",")
            if not all(p == "" or p.isdigit() for p in parts) or parts[0] == "" or len(parts) > 2:
                return None
            lo_n = int(parts[0])
            hi_n = lo_n if len(parts) == 1 else (int(parts[1]) if parts[1] != "" else lo_n + 3)
            if hi_n < lo_n or hi_n > 64:
                return None
            i = j + 1
        atoms.append((atom, lo_n, hi_n))
    return atoms


def string_for_pattern(pattern: str, rng: Rng) -> str | None:
    atoms = _atoms(pattern)
    if atoms is None:
        return None
    out = ""
    for choices, lo, hi in atoms:
        for _ in range(rng.between(lo, hi) if hi > lo else lo):
            out += rng.pick(choices)
    return out


def lower_bound(s: dict[str, Any]) -> tuple[Any, bool] | None:
    ex = s.get("exclusiveMinimum")
    if is_number(ex):
        return ex, True
    if "minimum" in s and is_number(s["minimum"]):
        return s["minimum"], ex is True
    return None


def upper_bound(s: dict[str, Any]) -> tuple[Any, bool] | None:
    ex = s.get("exclusiveMaximum")
    if is_number(ex):
        return ex, True
    if "maximum" in s and is_number(s["maximum"]):
        return s["maximum"], ex is True
    return None


def gen_integer(s: dict[str, Any], rng: Rng) -> int:
    low, high = lower_bound(s), upper_bound(s)
    lo = hi = None
    if low is not None:
        lo = math.floor(low[0]) + 1 if low[1] else math.ceil(low[0])
    if high is not None:
        hi = math.ceil(high[0]) - 1 if high[1] else math.floor(high[0])
    if lo is None:
        lo = 1 if hi is None or hi >= 1 else hi - 99
    if hi is None:
        hi = lo + 99
    hi = min(hi, lo + 99)
    mult = s.get("multipleOf")
    if is_number(mult) and mult == int(mult) and mult >= 1:
        mult = int(mult)
        first = -((-lo) // mult) * mult
        if first <= hi:
            return first + mult * rng.between(0, (hi - first) // mult)
    return rng.between(lo, hi)


def gen_number(s: dict[str, Any], rng: Rng) -> int | float:
    low, high = lower_bound(s), upper_bound(s)
    lo = hi = None
    if low is not None:
        lo = math.floor(low[0] * 4) + 1 if low[1] else math.ceil(low[0] * 4)
    if high is not None:
        hi = math.ceil(high[0] * 4) - 1 if high[1] else math.floor(high[0] * 4)
    if lo is None:
        lo = 4 if hi is None or hi >= 4 else hi - 399
    if hi is None:
        hi = lo + 399
    hi = min(hi, lo + 399)
    q = rng.between(lo, hi)
    return q / 4 if q % 4 else q // 4


def gen_string(s: dict[str, Any], rng: Rng) -> str:
    value = None
    fmt = s.get("format")
    if isinstance(fmt, str):
        value = string_for_format(fmt, rng)
    if value is None and isinstance(s.get("pattern"), str):
        value = string_for_pattern(s["pattern"], rng)
    if value is None:
        value = _words(rng)
    lo = s.get("minLength")
    hi = s.get("maxLength")
    if is_number(lo) and len(value) < lo:
        value += "x" * int(lo - len(value))
    if is_number(hi) and len(value) > hi:
        value = value[: int(hi)]
    return value


def gen_value(
    doc: dict[str, Any], schema: Any, rng: Rng, depth: int = 0, stack: tuple[str, ...] = ()
) -> Any:
    """A valid value: example, default, const or enum first, otherwise built from the type.

    A $ref that is already being expanded (a recursive schema) yields CYCLE, so optional
    recursive properties are left out and recursive arrays stay empty.
    """
    if depth > 12:
        raise SpecError("a schema requires itself, so no valid value can be generated")
    if isinstance(schema, dict) and isinstance(schema.get("$ref"), str):
        if schema["$ref"] in stack:
            return CYCLE
        stack = stack + (schema["$ref"],)
    s = flatten(doc, schema)
    if "example" in s:
        return copy.deepcopy(s["example"])
    if isinstance(s.get("examples"), list) and s["examples"]:
        return copy.deepcopy(s["examples"][0])
    if "default" in s:
        return copy.deepcopy(s["default"])
    if "const" in s:
        return copy.deepcopy(s["const"])
    if isinstance(s.get("enum"), list) and s["enum"]:
        return copy.deepcopy(s["enum"][0])
    t = schema_type(s)
    if t == "object" or (t is None and "properties" in s):
        out: dict[str, Any] = {}
        required = s.get("required") if isinstance(s.get("required"), list) else []
        props = s.get("properties") if isinstance(s.get("properties"), dict) else {}
        for key, sub in props.items():
            if flatten(doc, sub).get("readOnly") is True:
                continue
            if depth >= MAX_DEPTH and key not in required:
                continue
            value = gen_value(doc, sub, rng, depth + 1, stack)
            if value is CYCLE:
                if key not in required:
                    continue
                value = gen_value(doc, sub, rng, depth + 1)
            out[key] = value
        return out
    if t == "array":
        lo = s.get("minItems") if is_number(s.get("minItems")) else 0
        hi = s.get("maxItems") if is_number(s.get("maxItems")) else 100
        n = max(int(lo), 1)
        n = min(n, int(hi))
        if depth >= MAX_DEPTH and lo == 0:
            n = 0
        items: list[Any] = []
        for _ in range(n):
            item = gen_value(doc, s.get("items"), rng, depth + 1, stack)
            if item is CYCLE:
                return []
            items.append(item)
        return items
    if t == "integer":
        return gen_integer(s, rng)
    if t == "number":
        return gen_number(s, rng)
    if t == "boolean":
        return True
    if t == "null":
        return None
    return gen_string(s, rng)


def wrong_type_value(s: dict[str, Any]) -> Any:
    """A value of the wrong JSON type for this schema, or the string 'skip' marker None."""
    t = schema_type(s)
    if t == "string":
        return 12345
    if t in ("integer", "number"):
        return "not-a-number"
    if t == "boolean":
        return "not-a-boolean"
    if t == "array":
        return "not-a-list"
    if t == "object":
        return "not-an-object"
    return None


def violations(doc: dict[str, Any], schema: Any, rng: Rng) -> list[tuple[str, Any]]:
    """Out-of-range, out-of-enum and out-of-length values, labelled for test names."""
    s = flatten(doc, schema)
    out: list[tuple[str, Any]] = []
    t = schema_type(s)
    enum = s.get("enum")
    if isinstance(enum, list) and enum and all(isinstance(x, str) for x in enum):
        out.append(("not_in_enum", "invalid-value"))
    if t in ("integer", "number"):
        low, high = lower_bound(s), upper_bound(s)
        if low is not None:
            out.append(("below_minimum", low[0] if low[1] else low[0] - 1))
        if high is not None:
            out.append(("above_maximum", high[0] if high[1] else high[0] + 1))
    if t == "string":
        lo, hi = s.get("minLength"), s.get("maxLength")
        if is_number(lo) and lo >= 1:
            out.append(("too_short", "x" * int(lo - 1)))
        if is_number(hi) and hi <= 1000:
            out.append(("too_long", "x" * int(hi + 1)))
    if t == "array":
        lo, hi = s.get("minItems"), s.get("maxItems")
        if is_number(lo) and lo >= 1:
            out.append(("too_few_items", []))
        if is_number(hi) and hi <= 100:
            item = gen_value(doc, s.get("items"), rng, 1)
            out.append(("too_many_items", [copy.deepcopy(item) for _ in range(int(hi) + 1)]))
    return out
