from __future__ import annotations

import ast

import pytest

from conftest import FIXTURES, SAMPLE, mini_doc, op_doc
from specprobe.errors import SpecError
from specprobe.pyfmt import literal
from specprobe.render import auth_schemes, generate, to_jsonschema, write_files
from specprobe.specio import load_spec


def test_literal_formatting():
    assert (
        literal({"a": [1, 2.0, 2.5, None, True, "é\n"]}) == '{"a": [1, 2, 2.5, None, True, "é\\n"]}'
    )
    assert literal({}) == "{}" and literal([]) == "[]"
    long = {"k" + str(i): "v" * 10 for i in range(12)}
    text = literal(long)
    assert text.startswith("{\n    ") and text.endswith(",\n}")
    assert ast.literal_eval(text) == long
    assert ast.literal_eval(literal([{"a": "x" * 90}, 2])) == [{"a": "x" * 90}, 2]


def test_to_jsonschema_30():
    schema = {
        "type": "object",
        "description": "dropped",
        "properties": {
            "example": {"type": "string", "example": "x", "nullable": True},
            "n": {
                "type": "integer",
                "minimum": 1,
                "exclusiveMinimum": True,
                "maximum": 9,
                "exclusiveMaximum": False,
            },
            "e": {"type": "string", "nullable": True, "enum": ["a"]},
            "r": {"$ref": "#/components/schemas/R", "nullable": True},
            "list": {"type": "array", "items": {"type": "number", "readOnly": True}},
        },
        "additionalProperties": False,
        "allOf": [{"title": "t", "type": "object"}],
    }
    out = to_jsonschema(schema, True)
    props = out["properties"]
    assert "description" not in out and out["additionalProperties"] is False
    assert out["allOf"] == [{"type": "object"}]
    assert list(props)[0] == "example" and props["example"] == {"type": ["string", "null"]}
    assert props["n"] == {"type": "integer", "exclusiveMinimum": 1, "maximum": 9}
    assert props["e"] == {"type": ["string", "null"], "enum": ["a", None]}
    assert props["r"] == {"anyOf": [{"$ref": "#/components/schemas/R"}, {"type": "null"}]}
    assert props["list"]["items"] == {"type": "number"}


def test_to_jsonschema_31_is_left_alone_apart_from_annotations():
    schema = {"type": ["string", "null"], "exclusiveMinimum": 2, "nullable": True, "example": 1}
    assert to_jsonschema(schema, False) == {
        "type": ["string", "null"],
        "exclusiveMinimum": 2,
        "nullable": True,
    }


def test_only_component_schema_refs_are_supported():
    with pytest.raises(SpecError, match="not supported"):
        to_jsonschema({"$ref": "#/paths/~1x/get"}, True)


def test_auth_schemes_naming():
    doc = mini_doc(components={"securitySchemes": {
        "one": {"type": "http", "scheme": "bearer"},
        "two": {"type": "oauth2", "flows": {}},
        "basic": {"type": "http", "scheme": "Basic"},
        "key": {"type": "apiKey", "in": "header", "name": "X-K"},
        "bad": {"type": "apiKey", "in": "nowhere"},
        "x": 5,
    }})  # fmt: skip
    assert auth_schemes(doc) == [
        {"kind": "bearer", "env": "API_BEARER_TOKEN_ONE"},
        {"kind": "bearer", "env": "API_BEARER_TOKEN_TWO"},
        {"kind": "basic", "env_user": "API_BASIC_USER", "env_password": "API_BASIC_PASSWORD"},
        {"kind": "apikey", "in": "header", "name": "X-K", "env": "API_KEY"},
    ]  # fmt: skip
    assert auth_schemes(mini_doc()) == []


def test_generated_files_are_valid_python(sample_doc):
    result = generate(sample_doc)
    assert sorted(result["files"]) == [
        "apicheck.py", "conftest.py", "spec_schemas.py",
        "test_adoptions.py", "test_pets.py", "test_system.py",
    ]  # fmt: skip
    for name, text in result["files"].items():
        ast.parse(text, filename=name)
        assert text.endswith("\n") and not text.endswith("\n\n")
    c = result["counts"]
    assert c["tests"] == c["happy"] + c["negative"] + c["auth"] == 53
    functions = sum(
        t.count("\ndef test_") + t.startswith("def test_")
        for n, t in result["files"].items()
        if n.startswith("test_")
    )
    assert functions == c["tests"]


def test_destructive_marking_and_options(sample_doc):
    text = generate(sample_doc)["files"]["test_pets.py"]
    block = text.split("def test_delete_pet_happy_path")[0].rsplit("\n\n\n", 1)[1]
    assert "@pytest.mark.destructive" in block
    assert "@pytest.mark.destructive\n@pytest.mark.happy\ndef test_list_pets_happy_path" not in text
    none = generate(sample_doc, destructive=())
    assert (
        none["counts"]["destructive"] == 0
        and "pytest.mark.destructive" not in none["files"]["test_pets.py"]
    )
    no_auth = generate(sample_doc, auth_checks=False)
    assert no_auth["counts"]["auth"] == 0
    assert "requires_auth" not in "".join(no_auth["files"].values())
    assert "import httpx" in generate(sample_doc, client="httpx")["files"]["apicheck.py"]
    with pytest.raises(SpecError, match="unknown client"):
        generate(sample_doc, client="urllib3")


def test_base_url_defaults_only_for_local_servers(sample_doc):
    assert (
        'DEFAULT_BASE_URL = "http://localhost:8080"' in generate(sample_doc)["files"]["conftest.py"]
    )
    remote = mini_doc(servers=[{"url": "https://api.example.com/v1"}])
    assert "DEFAULT_BASE_URL = None" in generate(remote)["files"]["conftest.py"]
    templated = mini_doc(servers=[{"url": "http://localhost:{port}"}])
    assert "DEFAULT_BASE_URL = None" in generate(templated)["files"]["conftest.py"]
    forced = generate(remote, base_url="http://127.0.0.1:1")["files"]["conftest.py"]
    assert 'DEFAULT_BASE_URL = "http://127.0.0.1:1"' in forced
    assert "DEFAULT_BASE_URL = None" in generate(mini_doc())["files"]["conftest.py"]


def test_no_credentials_are_written_into_the_files(sample_doc):
    text = "\n".join(generate(sample_doc)["files"].values())
    assert "demo-token" not in text and "Bearer " in text and "os.environ.get" in text


def test_unsupported_bodies_are_skipped_and_listed():
    doc = op_doc(
        "/up",
        "post",
        {"requestBody": {"content": {"multipart/form-data": {"schema": {}}}}, "responses": {}},
    )
    result = generate(doc)
    assert result["counts"]["tests"] == 0
    assert result["skipped"] == [
        {
            "operation": "POST /up",
            "reason": "request body type multipart/form-data is not supported",
        }
    ]


def test_generation_is_repeatable_and_titles_cannot_break_docstrings():
    doc = op_doc(
        "/x", "get", {"tags": ['we"ird\\tag'], "responses": {"200": {"description": "ok"}}}
    )
    doc["info"]["title"] = 'Has """ quotes'
    first, second = generate(doc), generate(doc)
    assert first == second
    for name, text in first["files"].items():
        ast.parse(text)


def test_fixture_with_every_feature_generates_valid_python():
    for name, expected in [("orders31.yaml", 43), ("legacy30.json", 29), ("minimal.yaml", 1)]:
        result = generate(load_spec(str(FIXTURES / name)))
        assert result["counts"]["tests"] == expected
        for text in result["files"].values():
            ast.parse(text)


def test_write_files_protects_existing_directories(tmp_path, sample_doc):
    result = generate(sample_doc)
    out = tmp_path / "suite"
    written = write_files(result, str(out), force=False)
    assert "conftest.py" in written and (out / "test_pets.py").is_file()
    with pytest.raises(SpecError, match="not empty"):
        write_files(result, str(out), force=False)
    (out / "test_old_tag.py").write_text('"""Tests.\n\nGenerated by specprobe 0.0.1\n"""\n')
    (out / "test_mine.py").write_text("def test_mine():\n    pass\n")
    write_files(result, str(out), force=True)
    assert not (out / "test_old_tag.py").exists()
    assert (out / "test_mine.py").exists()


def test_the_bundled_example_is_the_packaged_sample():
    assert SAMPLE.read_text(encoding="utf-8") == (
        SAMPLE.parents[3] / "examples" / "petshelter.yaml"
    ).read_text(encoding="utf-8")
