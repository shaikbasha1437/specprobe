from __future__ import annotations

from conftest import op_doc
from specprobe.cases import (
    encode_segment,
    format_path,
    plan_operation,
    success_statuses,
    unique_names,
    valid_request,
)
from specprobe.model import collect_operations
from specprobe.rng import Rng


def plan(doc, seed=0, auth_checks=True):
    op = collect_operations(doc)[0]
    return op, plan_operation(doc, op, seed, auth_checks)


def suffixes(cases):
    return [c["suffix"] for c in cases]


def test_encode_segment_and_format_path():
    assert (
        encode_segment(5) == "5" and encode_segment(5.0) == "5" and encode_segment(True) == "true"
    )
    assert encode_segment("a b/é") == "a%20b%2F%C3%A9"
    assert encode_segment("A-z_0.9~") == "A-z_0.9~"
    assert format_path("/a/{x}/b/{x}/{y}", {"x": "1 2", "y": 3}) == "/a/1%202/b/1%202/3"


def test_happy_path_uses_examples_and_required_inputs_only():
    doc = op_doc("/items/{id}", "get", {
        "parameters": [
            {"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}, "example": 42},
            {"name": "q", "in": "query", "required": True, "schema": {"type": "string", "enum": ["a"]}},
            {"name": "opt", "in": "query", "schema": {"type": "string"}},
            {"name": "shown", "in": "query", "schema": {"type": "string"}, "example": "yes"},
            {"name": "X-Trace", "in": "header", "required": True, "schema": {"type": "string"}},
            {"name": "Authorization", "in": "header", "required": True, "schema": {"type": "string"}},
        ],
        "responses": {"200": {"description": "ok"}},
    })  # fmt: skip
    op = collect_operations(doc)[0]
    req = valid_request(doc, op, Rng("x"))
    assert req["path_values"] == {"id": 42}
    assert req["query"] == {"q": "a", "shown": "yes"}
    assert list(req["headers"]) == ["X-Trace"]
    assert not req["has_body"]


def test_negative_cases_for_path_query_and_body():
    doc = op_doc("/pets/{petId}", "put", {
        "parameters": [
            {"name": "petId", "in": "path", "required": True, "schema": {"type": "integer", "minimum": 1}},
            {"name": "limit", "in": "query", "required": True, "schema": {"type": "integer", "minimum": 1, "maximum": 5}},
        ],
        "requestBody": {"content": {"application/json": {"schema": {
            "type": "object", "required": ["name", "id"],
            "properties": {
                "id": {"type": "integer", "readOnly": True},
                "name": {"type": "string", "minLength": 1, "maxLength": 3},
                "kind": {"type": "string", "enum": ["a", "b"]},
                "age": {"type": "integer", "minimum": 0},
            },
        }}}},
        "responses": {"200": {"description": "ok"}},
    })  # fmt: skip
    _, cases = plan(doc)
    got = suffixes(cases)
    assert got[0] == "happy_path" and "requires_auth" not in got
    assert {
        "path_petid_unknown", "path_petid_wrong_type", "path_petid_below_minimum",
        "query_limit_missing", "query_limit_wrong_type", "query_limit_below_minimum", "query_limit_above_maximum",
        "body_name_missing", "body_name_wrong_type", "body_name_too_short", "body_name_too_long",
        "body_kind_wrong_type", "body_kind_not_in_enum", "body_age_below_minimum",
    } <= set(got)  # fmt: skip
    assert (
        "body_id_missing" not in got and "body_id_wrong_type" not in got
    )  # readOnly is never sent
    missing = next(c for c in cases if c["suffix"] == "body_name_missing")
    assert "name" not in missing["request"]["body"]
    unknown = next(c for c in cases if c["suffix"] == "path_petid_unknown")
    assert unknown["request"]["path_values"] == {"petId": 987654321}
    assert all(c["kind"] == "negative" for c in cases[1:])


def test_auth_check_only_when_security_is_required_and_enabled():
    secured = op_doc(
        "/x", "get", {"security": [{"k": []}], "responses": {"200": {"description": "ok"}}}
    )
    assert "requires_auth" in suffixes(plan(secured)[1])
    assert "requires_auth" not in suffixes(plan(secured, auth_checks=False)[1])
    optional = op_doc("/x", "get", {"security": [{"k": []}, {}], "responses": {}})
    assert "requires_auth" not in suffixes(plan(optional)[1])


def test_unknown_id_for_uuid_and_string_paths():
    doc = op_doc("/a/{u}/{s}", "get", {"parameters": [
        {"name": "u", "in": "path", "schema": {"type": "string", "format": "uuid"}},
        {"name": "s", "in": "path", "schema": {"type": "string"}},
    ], "responses": {}})  # fmt: skip
    _, cases = plan(doc)
    values = {c["suffix"]: c["request"]["path_values"] for c in cases}
    assert values["path_u_unknown"]["u"] == "00000000-0000-0000-0000-000000000000"
    assert values["path_s_unknown"]["s"] == "nonexistent-0000"
    assert "path_s_wrong_type" not in values


def test_success_statuses():
    doc = op_doc("/x", "get", {"responses": {
        "200": {"description": "a", "content": {"application/json": {"schema": {"type": "object"}}}},
        "204": {"description": "b"},
        "2XX": {"description": "c"},
        "404": {"description": "d"},
        "default": {"description": "e"},
    }})  # fmt: skip
    op = collect_operations(doc)[0]
    assert success_statuses(op) == [(200, {"type": "object"}), (204, None), ("2XX", None)]


def test_unique_names_get_numeric_suffixes():
    doc = op_doc("/x", "get", {"responses": {}})
    op = collect_operations(doc)[0]
    pairs = [(op, [{"suffix": "a"}, {"suffix": "a"}]), (op, [{"suffix": "a"}])]
    unique_names(pairs)
    assert [c["name"] for _, cs in pairs for c in cs] == [
        "test_get_x_a",
        "test_get_x_a_2",
        "test_get_x_a_3",
    ]


def test_generation_is_deterministic_and_seed_dependent():
    doc = op_doc("/x", "post", {
        "requestBody": {"content": {"application/json": {"schema": {
            "type": "object", "required": ["n"], "properties": {"n": {"type": "integer", "minimum": 1, "maximum": 1000000}},
        }}}},
        "responses": {},
    })  # fmt: skip
    a = plan(doc, seed=1)[1][0]["request"]["body"]
    b = plan(doc, seed=1)[1][0]["request"]["body"]
    c = plan(doc, seed=2)[1][0]["request"]["body"]
    assert a == b and a != c
