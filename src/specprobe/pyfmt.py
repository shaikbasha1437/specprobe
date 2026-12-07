"""Render JSON-like data as readable Python source (the browser demo does the same)."""

from __future__ import annotations

import json
from typing import Any

WIDTH = 84


def scalar(value: Any) -> str:
    if value is None:
        return "None"
    if value is True:
        return "True"
    if value is False:
        return "False"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value == int(value) and abs(value) < 1e15:
            return str(int(value))
        return repr(value)
    return json.dumps(str(value), ensure_ascii=False)


def flat(value: Any) -> str:
    if isinstance(value, dict):
        return "{" + ", ".join(f"{key(k)}: {flat(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(flat(v) for v in value) + "]"
    return scalar(value)


def key(k: Any) -> str:
    return scalar(k) if not isinstance(k, str) else json.dumps(k, ensure_ascii=False)


def literal(value: Any, indent: int = 0) -> str:
    """One line when it fits, otherwise one entry per line with trailing commas."""
    one = flat(value)
    if not isinstance(value, (dict, list)) or not value or indent + len(one) <= WIDTH:
        return one
    pad = " " * (indent + 4)
    lines = []
    if isinstance(value, dict):
        for k, v in value.items():
            lines.append(f"{pad}{key(k)}: {literal(v, indent + 4)},")
        return "{\n" + "\n".join(lines) + "\n" + " " * indent + "}"
    for v in value:
        lines.append(f"{pad}{literal(v, indent + 4)},")
    return "[\n" + "\n".join(lines) + "\n" + " " * indent + "]"
