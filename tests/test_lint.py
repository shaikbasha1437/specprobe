from __future__ import annotations

import json

from conftest import FIXTURES, mini_doc, op_doc
from specprobe.lint import (
    count_by_severity,
    coverage_rows,
    lint_document,
    render_markdown,
    render_text,
)
from specprobe.specio import load_spec


def codes(doc):
    return [(f["code"], f["where"]) for f in lint_document(doc)["findings"]]


def test_a_bare_operation_reports_the_basic_gaps():
    doc = op_doc("/x", "get", {"responses": {"200": {"description": "ok"}}})
    found = {c for c, _ in codes(doc)}
    assert {
        "no-servers",
        "no-operation-id",
        "no-tags",
        "no-response-body",
        "no-error-responses",
    } <= found


def test_request_body_findings():
    doc = op_doc("/x", "post", {"requestBody": {"content": {"application/json": {"schema": {
        "type": "object", "properties": {"a": {"type": "string"}}}}}}, "responses": {"201": {"description": "ok"}}})  # fmt: skip
    found = {c for c, _ in codes(doc)}
    assert {"no-request-example", "no-required-fields"} <= found
    with_example = op_doc("/x", "post", {"requestBody": {"content": {"application/json": {
        "example": {"a": "b"}, "schema": {"type": "object", "required": ["a"], "properties": {"a": {}}}}}},
        "responses": {}})  # fmt: skip
    assert "no-request-example" not in {c for c, _ in codes(with_example)}
    other = op_doc("/x", "post", {"requestBody": {"content": {"text/plain": {}}}, "responses": {}})
    assert ("unsupported-body", "POST /x") in codes(other)


def test_response_findings():
    doc = op_doc("/x", "get", {"responses": {
        "200": {"description": "ok", "content": {"text/plain": {}}},
        "400": {"description": "bad"},
    }})  # fmt: skip
    found = codes(doc)
    assert ("no-response-schema", "GET /x") in found and ("no-error-schema", "GET /x") in found
    assert ("no-success-response", "GET /x") in codes(
        op_doc("/x", "get", {"responses": {"404": {"description": "x"}}})
    )
    default_only = op_doc(
        "/x", "get", {"responses": {"200": {"description": "ok"}, "default": {"description": "e"}}}
    )
    assert "no-error-responses" not in {c for c, _ in codes(default_only)}


def test_parameter_examples():
    doc = op_doc("/x/{id}", "get", {"parameters": [
        {"name": "id", "in": "path", "schema": {"type": "integer"}},
        {"name": "kind", "in": "query", "required": True, "schema": {"type": "string", "enum": ["a"]}},
        {"name": "page", "in": "query", "required": True, "schema": {"type": "integer", "default": 1}},
        {"name": "q", "in": "query", "required": True, "schema": {"type": "string"}},
    ], "responses": {}})  # fmt: skip
    where = [
        f["message"] for f in lint_document(doc)["findings"] if f["code"] == "no-param-example"
    ]
    assert len(where) == 2 and "path parameter id" in where[0] and "query parameter q" in where[1]


def test_security_findings():
    doc = mini_doc(
        components={"securitySchemes": {"k": {"type": "apiKey", "in": "header", "name": "K"}}},
        paths={
            "/a": {"post": {"responses": {}}},
            "/b": {"post": {"security": [{"k": []}], "responses": {"201": {"description": "x"}}}},
            "/c": {"get": {"responses": {}}},
        },
    )
    found = codes(doc)
    assert ("unprotected-write", "POST /a") in found
    assert ("auth-without-401", "POST /b") in found
    assert ("unprotected-write", "GET /c") not in found


def test_sample_report_and_coverage(sample_doc):
    result = lint_document(sample_doc)
    counts = count_by_severity(result["findings"])
    assert counts == {"error": 0, "warn": 3, "info": 11}
    rows = {label: (n, of) for label, n, of in coverage_rows(result["coverage"])}
    assert rows["request bodies with an example"] == (1, 3)
    assert rows["operations with an operationId"] == (7, 7)


def test_text_markdown_and_json_renderings(sample_doc):
    result = lint_document(sample_doc)
    text = render_text(sample_doc, result)
    assert text.startswith("Pet Shelter API 1.0.0 (OpenAPI 3.0.3): 7 operations")
    assert "WARN  no-request-example" in text and "0 errors, 3 warnings, 11 notes" in text
    only = render_text(sample_doc, result, coverage_only=True)
    assert "WARN" not in only and "Testability coverage" in only
    md = render_markdown(sample_doc, result)
    assert (
        md.startswith("## Spec gaps for Pet Shelter API 1.0.0")
        and "| warn | no-request-example |" in md
    )
    assert "No findings." in render_text(
        sample_doc, {"findings": [], "coverage": result["coverage"]}
    )
    json.dumps(result)


def test_rounding_is_half_up_and_empty_denominators_are_n_a():
    doc = load_spec(str(FIXTURES / "minimal.yaml"))
    text = render_text(doc, lint_document(doc))
    assert "request bodies with an example: 0/0 (n/a)" in text
    cov = {"operations": 8, "with_operation_id": 1, "with_tag": 0, "with_request_example": 0,
           "with_request_body": 0, "with_success_body": 0, "with_success_schema": 0, "with_error_response": 0}  # fmt: skip
    assert "(13%)" in render_text(doc, {"findings": [], "coverage": cov})  # 12.5 rounds up
