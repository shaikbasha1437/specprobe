from __future__ import annotations

import pytest

from conftest import mini_doc, op_doc
from specprobe.errors import SpecError
from specprobe.model import (
    collect_operations,
    deref,
    effective_security,
    flatten,
    op_label,
    op_name,
    ref_target,
    requires_auth,
    schema_type,
    slug,
)


def test_slug():
    assert slug("Pet Shelter/API v2!") == "pet_shelter_api_v2"
    assert slug("***") == "x"


def test_ref_target_follows_pointers_with_escapes():
    doc = {"a": {"b/c": {"d~e": [10, 20]}}, "sp ace": 1}
    assert ref_target(doc, "#/a/b~1c/d~0e/1") == 20
    assert ref_target(doc, "#/sp%20ace") == 1
    assert ref_target(doc, "#") is doc


@pytest.mark.parametrize("ref", ["other.yaml#/x", "http://x/y#/z", "#/missing", "#/a/zzz", "#x"])
def test_ref_errors(ref):
    with pytest.raises(SpecError):
        ref_target({"a": {}}, ref)


def test_deref_follows_chains_and_detects_loops():
    doc = {
        "a": {"$ref": "#/b"},
        "b": {"$ref": "#/c"},
        "c": {"x": 1},
        "l1": {"$ref": "#/l2"},
        "l2": {"$ref": "#/l1"},
    }
    assert deref(doc, {"$ref": "#/a"}) == {"x": 1}
    assert deref(doc, 5) == 5
    with pytest.raises(SpecError, match="circular"):
        deref(doc, {"$ref": "#/l1"})


def test_flatten_merges_allof_and_takes_the_first_one_of_branch():
    doc = {
        "components": {
            "schemas": {
                "Base": {
                    "type": "object",
                    "required": ["a"],
                    "properties": {"a": {"type": "string"}},
                }
            }
        }
    }
    schema = {
        "allOf": [
            {"$ref": "#/components/schemas/Base"},
            {
                "required": ["b", "a"],
                "properties": {"b": {"type": "integer"}, "a": {"type": "integer"}},
            },
        ],
        "description": "x",
    }
    flat = flatten(doc, schema)
    assert flat["required"] == ["a", "b"]
    assert flat["properties"]["a"] == {"type": "string"}  # the first definition wins
    assert list(flat["properties"]) == ["a", "b"]
    one = flatten(doc, {"oneOf": [{"type": "string"}, {"type": "integer"}]})
    assert one["type"] == "string"
    assert flatten(doc, "nonsense") == {}


def test_flatten_detects_circular_allof():
    doc = {"components": {"schemas": {"A": {"allOf": [{"$ref": "#/components/schemas/A"}]}}}}
    with pytest.raises(SpecError, match="too deeply"):
        flatten(doc, {"$ref": "#/components/schemas/A"})


def test_schema_type():
    assert schema_type({"type": "string"}) == "string"
    assert schema_type({"type": ["null", "integer"]}) == "integer"
    assert schema_type({"properties": {}}) == "object"
    assert schema_type({"items": {}}) == "array"
    assert schema_type({}) is None


def test_security_rules():
    doc = {"security": [{"a": []}]}
    assert effective_security(doc, {}) == [{"a": []}]
    assert effective_security(doc, {"security": []}) == []
    assert effective_security({}, {"security": "bad"}) == []
    assert requires_auth([{"a": []}])
    assert not requires_auth([])
    assert not requires_auth([{"a": []}, {}])  # an empty requirement makes auth optional


def test_collects_operations_in_order_with_path_level_parameters():
    doc = mini_doc(
        paths={
            "/a/{id}": {
                "parameters": [
                    {"name": "id", "in": "path", "schema": {"type": "integer"}, "example": 5}
                ],
                "delete": {"responses": {"204": {"description": "x"}}},
                "get": {
                    "tags": ["t1", "t2"],
                    "parameters": [
                        {"name": "id", "in": "path", "schema": {"type": "integer"}, "example": 9}
                    ],
                    "responses": {"404": {"description": "x"}, "200": {"description": "y"}},
                },
                "options": {"responses": {}},
            },
            "nothing": {"get": {}},
        }
    )
    ops = collect_operations(doc)
    assert [op_label(o) for o in ops] == ["GET /a/{id}", "DELETE /a/{id}"]
    get, delete = ops
    assert get["tag"] == "t1" and delete["tag"] is None
    assert get["parameters"][0]["example"] == 9 and delete["parameters"][0]["example"] == 5
    assert list(get["responses"]) == ["200", "404"]


def test_body_selection():
    def body_of(content):
        doc = op_doc("/x", "post", {"requestBody": {"content": content}, "responses": {}})
        return collect_operations(doc)[0]["body"]

    assert body_of({"application/vnd.api+json": {"schema": {"type": "object"}}})["kind"] == "json"
    assert body_of({"application/x-www-form-urlencoded": {"schema": {}}})["kind"] == "form"
    other = body_of({"text/plain": {"schema": {"type": "string"}}})
    assert other["kind"] == "other" and not other["supported"]
    assert body_of({}) is None
    prefers_json = body_of({"text/plain": {}, "application/json": {"example": {"a": 1}}})
    assert prefers_json["content_type"] == "application/json" and prefers_json["example"] == {
        "a": 1
    }
    from_schema = body_of({"application/json": {"schema": {"type": "object", "example": {"b": 2}}}})
    assert from_schema["has_example"] and from_schema["example"] == {"b": 2}
    named = body_of({"application/json": {"examples": {"one": {"value": [1]}}}})
    assert named["example"] == [1]


def test_param_examples_come_from_the_schema_too():
    doc = op_doc(
        "/x", "get",
        {"parameters": [
            {"name": "a", "in": "query", "schema": {"type": "string", "example": "ex"}},
            {"name": "b", "in": "query", "schema": {"type": "string", "examples": ["first"]}},
            {"name": "c", "in": "query", "examples": {"k": {"value": 3}}},
            {"name": "d", "in": "bad", "schema": {}},
            {"in": "query"},
         ], "responses": {}},
    )  # fmt: skip
    params = collect_operations(doc)[0]["parameters"]
    assert [(p["name"], p["has_example"], p["example"]) for p in params] == [
        ("a", True, "ex"),
        ("b", True, "first"),
        ("c", True, 3),
    ]


def test_op_name_uses_operation_id_or_the_path():
    def name(path, method, op_id=None):
        op = {"responses": {}}
        if op_id:
            op["operationId"] = op_id
        return op_name(collect_operations(op_doc(path, method, op))[0])

    assert name("/pets/{petId}", "get") == "get_pets_by_petid"
    assert name("/", "post") == "post_root"
    assert name("/x", "get", "getPetByID") == "get_pet_by_id"
    assert name("/x", "get", "list-all.items") == "list_all_items"
