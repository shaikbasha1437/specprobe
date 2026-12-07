"""The bundled sample specification (the Pet Shelter API served by `specprobe demo-server`)."""

from __future__ import annotations

from importlib import resources


def sample_spec_text() -> str:
    return resources.files("specprobe").joinpath("data/petshelter.yaml").read_text(encoding="utf-8")
