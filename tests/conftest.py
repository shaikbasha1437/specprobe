from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE = ROOT / "src" / "specprobe" / "data" / "petshelter.yaml"


def mini_doc(**overrides: Any) -> dict[str, Any]:
    """A small valid OpenAPI 3.0 document, with keys replaced by the overrides."""
    doc: dict[str, Any] = {
        "openapi": "3.0.3",
        "info": {"title": "Mini", "version": "1"},
        "paths": {},
    }
    doc.update(overrides)
    return doc


def op_doc(path: str, method: str, operation: dict[str, Any], **doc_extra: Any) -> dict[str, Any]:
    return mini_doc(paths={path: {method: operation}}, **doc_extra)


@pytest.fixture
def sample_doc() -> dict[str, Any]:
    from specprobe.specio import load_spec

    return load_spec(str(SAMPLE))
