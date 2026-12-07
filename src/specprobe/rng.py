"""A tiny deterministic random generator that the browser demo reproduces exactly.

mulberry32 seeded from an FNV-1a hash, using 32-bit arithmetic only. Python's own `random` is not
used so that the Python package and docs/specprobe.js produce identical values for a seed.
"""

from __future__ import annotations

from typing import Sequence, TypeVar

M = 0xFFFFFFFF
T = TypeVar("T")


def fnv1a(text: str) -> int:
    h = 0x811C9DC5
    for byte in text.encode("utf-8"):
        h ^= byte
        h = (h * 0x01000193) & M
    return h


class Rng:
    def __init__(self, seed_text: str) -> None:
        self.state = fnv1a(seed_text)

    def u32(self) -> int:
        self.state = (self.state + 0x6D2B79F5) & M
        t = self.state
        t = ((t ^ (t >> 15)) * (t | 1)) & M
        t = (t ^ ((t + (((t ^ (t >> 7)) * (t | 61)) & M)) & M)) & M
        return (t ^ (t >> 14)) & M

    def below(self, n: int) -> int:
        return self.u32() % n

    def between(self, lo: int, hi: int) -> int:
        """An integer in lo..hi inclusive (a span over 2**31 is clamped)."""
        span = min(hi - lo + 1, 2147483648)
        if span < 1:
            return lo
        return lo + self.u32() % span

    def pick(self, items: Sequence[T]) -> T:
        return items[self.u32() % len(items)]
