from __future__ import annotations

import re

import pytest

from specprobe.errors import SpecError
from specprobe.rng import Rng, fnv1a
from specprobe.values import (
    CYCLE,
    gen_value,
    string_for_format,
    string_for_pattern,
    violations,
    wrong_type_value,
)

DOC: dict = {"components": {"schemas": {}}}


def gen(schema, seed="s", depth=0):
    return gen_value(DOC, schema, Rng(seed), depth)


def test_rng_has_known_values():
    assert fnv1a("abc") == 0x1A47E90B
    r = Rng("0|GET|/pets")
    assert [r.u32() for _ in range(3)] == [561425949, 1504826952, 494614455]


def test_rng_is_deterministic_and_bounded():
    a, b = Rng("x"), Rng("x")
    assert [a.u32() for _ in range(20)] == [b.u32() for _ in range(20)]
    r = Rng("bounds")
    assert all(5 <= r.between(5, 9) <= 9 for _ in range(200))
    assert r.between(3, 3) == 3 and r.between(5, 4) == 5
    assert r.pick(["only"]) == "only" and 0 <= r.below(7) < 7
    assert Rng("a").u32() != Rng("b").u32()


def test_example_default_const_enum_take_priority():
    assert gen({"type": "string", "example": "e", "default": "d"}) == "e"
    assert gen({"type": "string", "examples": ["first", "second"]}) == "first"
    assert gen({"type": "string", "default": "d", "enum": ["x"]}) == "d"
    assert gen({"const": 4}) == 4
    assert gen({"enum": ["a", "b"]}) == "a"


def test_integers_respect_bounds():
    for seed in range(60):
        assert 5 <= gen({"type": "integer", "minimum": 5, "maximum": 9}, str(seed)) <= 9
        assert (
            6
            <= gen({"type": "integer", "exclusiveMinimum": 5, "exclusiveMaximum": 8}, str(seed))
            <= 7
        )
        assert (
            6 <= gen({"type": "integer", "minimum": 5, "exclusiveMinimum": True}, str(seed)) <= 105
        )
        assert -119 <= gen({"type": "integer", "maximum": -20}, str(seed)) <= -20
        assert (
            gen({"type": "integer", "minimum": 1, "maximum": 99, "multipleOf": 7}, str(seed)) % 7
            == 0
        )
        v = gen({"type": "number", "minimum": 0.5, "exclusiveMaximum": 2}, str(seed))
        assert 0.5 <= v < 2 and v * 4 == int(v * 4)
    assert isinstance(gen({"type": "integer"}), int)


def test_strings_formats_patterns_and_lengths():
    for seed in range(40):
        s = str(seed)
        assert re.fullmatch(
            r"[a-z]+\d+@example\.com", gen({"type": "string", "format": "email"}, s)
        )
        assert re.fullmatch(
            r"2026-\d\d-\d\dT\d\d:00:00Z", gen({"type": "string", "format": "date-time"}, s)
        )
        assert re.fullmatch(r"2026-\d\d-\d\d", gen({"type": "string", "format": "date"}, s))
        assert re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-8[0-9a-f]{3}-[0-9a-f]{12}",
            gen({"type": "string", "format": "uuid"}, s),
        )
        assert re.fullmatch(
            r"[A-Z]{3}-\d{4}", gen({"type": "string", "pattern": "^[A-Z]{3}-\\d{4}$"}, s)
        )
        assert re.fullmatch(r"[a-c]+x?", gen({"type": "string", "pattern": "[a-c]+x?"}, s))
        assert 8 <= len(gen({"type": "string", "minLength": 8}, s))
        assert len(gen({"type": "string", "maxLength": 2}, s)) == 2
    for fmt in ["uri", "hostname", "ipv4", "ipv6", "byte", "time"]:
        assert string_for_format(fmt, Rng("f"))
    assert string_for_format("nope", Rng("f")) is None


@pytest.mark.parametrize(
    "pattern", ["(a|b)", "a++", "[^a]", "\\D", "a{x}", "[z-a]", "[", "a{2,1}", "*a", "a\\"]
)
def test_unsupported_patterns_fall_back_to_a_word(pattern):
    assert string_for_pattern(pattern, Rng("p")) is None
    assert re.fullmatch(r"[a-z]+", gen({"type": "string", "pattern": pattern}))


def test_objects_arrays_and_nesting():
    schema = {
        "type": "object",
        "required": ["a"],
        "properties": {
            "a": {"type": "integer", "minimum": 1, "maximum": 3},
            "ro": {"type": "string", "readOnly": True},
            "list": {"type": "array", "minItems": 2, "items": {"type": "boolean"}},
            "none": {"type": "null"},
            "tuple": {"type": "array", "maxItems": 0, "items": {"type": "string"}},
        },
    }
    out = gen(schema)
    assert set(out) == {"a", "list", "none", "tuple"}
    assert out["list"] == [True, True] and out["none"] is None and out["tuple"] == []
    assert list(gen({"properties": {"x": {"type": "string"}}})) == ["x"]


def test_recursive_schemas_stop_at_the_cycle():
    doc = {
        "components": {"schemas": {"Node": {
            "type": "object", "required": ["name"],
            "properties": {
                "name": {"type": "string"},
                "next": {"$ref": "#/components/schemas/Node"},
                "kids": {"type": "array", "items": {"$ref": "#/components/schemas/Node"}},
            },
        }}}
    }  # fmt: skip
    out = gen_value(doc, {"$ref": "#/components/schemas/Node"}, Rng("n"))
    assert set(out) == {"name", "kids"} and out["kids"] == []


def test_a_schema_that_requires_itself_is_an_error():
    doc = {"components": {"schemas": {"Loop": {
        "type": "object", "required": ["me"],
        "properties": {"me": {"$ref": "#/components/schemas/Loop"}},
    }}}}  # fmt: skip
    with pytest.raises(SpecError, match="requires itself"):
        gen_value(doc, {"$ref": "#/components/schemas/Loop"}, Rng("n"))


def test_cycle_marker_is_unique():
    assert CYCLE is not None and CYCLE != {}


def test_wrong_types():
    assert wrong_type_value({"type": "string"}) == 12345
    assert wrong_type_value({"type": "integer"}) == "not-a-number"
    assert wrong_type_value({"type": "boolean"}) == "not-a-boolean"
    assert wrong_type_value({"type": "array"}) == "not-a-list"
    assert wrong_type_value({"type": "object"}) == "not-an-object"
    assert wrong_type_value({}) is None


def test_violations():
    rng = Rng("v")
    got = dict(violations(DOC, {"type": "integer", "minimum": 0, "maximum": 30}, rng))
    assert got == {"below_minimum": -1, "above_maximum": 31}
    got = dict(
        violations(DOC, {"type": "integer", "exclusiveMinimum": 0, "exclusiveMaximum": 5}, rng)
    )
    assert got == {"below_minimum": 0, "above_maximum": 5}
    got = dict(
        violations(DOC, {"type": "string", "minLength": 2, "maxLength": 4, "enum": ["a"]}, rng)
    )
    assert got == {"not_in_enum": "invalid-value", "too_short": "x", "too_long": "xxxxx"}
    got = dict(
        violations(
            DOC, {"type": "array", "minItems": 1, "maxItems": 2, "items": {"type": "string"}}, rng
        )
    )
    assert got["too_few_items"] == [] and len(got["too_many_items"]) == 3
    assert violations(DOC, {"type": "string"}, rng) == []
    assert violations(DOC, {"type": "integer", "enum": [1, 2]}, rng) == []
