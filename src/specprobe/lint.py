"""Find gaps in an OpenAPI document that make an API harder to test."""

from __future__ import annotations

from typing import Any

from .model import (
    collect_operations,
    flatten,
    op_label,
    schema_type,
)

SEVERITIES = ["info", "warn", "error"]

RULES = {
    "no-servers": ("info", "no servers are listed, so a base URL has to be supplied when testing"),
    "no-operation-id": ("info", "no operationId, so test names are built from the method and path"),
    "no-tags": ("info", "no tag, so the tests land in the default file"),
    "unsupported-body": ("warn", "the request body type is not supported, so no tests are generated"),
    "no-request-example": ("warn", "the JSON request body has no example, so a synthetic payload is generated"),
    "no-param-example": ("info", "a required parameter has no example, default or enum, so a synthetic value is used"),
    "no-required-fields": ("info", "the request body schema lists no required fields, so no missing-field tests can be made"),
    "no-success-response": ("error", "no 2xx response is documented, so there is nothing to check a happy path against"),
    "no-response-schema": ("warn", "a 2xx response has a body but no JSON schema to validate it against"),
    "no-response-body": ("info", "a 200 or 201 response describes no body at all"),
    "no-response-example": ("info", "a 2xx JSON response has no example"),
    "no-error-responses": ("warn", "no 4xx or default response is documented, so errors are undocumented"),
    "no-error-schema": ("info", "a 4xx response has no schema for its body"),
    "unprotected-write": ("info", "a write operation declares no security although the spec defines security schemes"),
    "auth-without-401": ("info", "the operation needs credentials but documents no 401 or 403 response"),
}  # fmt: skip


def _finding(code: str, where: str, detail: str = "") -> dict[str, str]:
    severity, message = RULES[code]
    return {
        "severity": severity,
        "code": code,
        "where": where,
        "message": message + (f" ({detail})" if detail else ""),
    }


def lint_document(doc: dict[str, Any]) -> dict[str, Any]:
    """Return {"findings": [...], "coverage": {...}} for the document."""
    findings: list[dict[str, str]] = []
    ops = collect_operations(doc)
    if not (isinstance(doc.get("servers"), list) and doc["servers"]):
        findings.append(_finding("no-servers", "(document)"))
    comps = doc.get("components") if isinstance(doc.get("components"), dict) else {}
    has_schemes = (
        isinstance(comps.get("securitySchemes"), dict) and len(comps["securitySchemes"]) > 0
    )
    cov = {
        "operations": len(ops),
        "with_operation_id": 0,
        "with_tag": 0,
        "with_request_example": 0,
        "with_request_body": 0,
        "with_success_body": 0,
        "with_success_schema": 0,
        "with_error_response": 0,
        "requiring_auth": 0,
    }
    for op in ops:
        where = op_label(op)
        if op["operation_id"]:
            cov["with_operation_id"] += 1
        else:
            findings.append(_finding("no-operation-id", where))
        if op["tag"]:
            cov["with_tag"] += 1
        else:
            findings.append(_finding("no-tags", where))
        body = op["body"]
        if body is not None:
            if not body["supported"]:
                findings.append(_finding("unsupported-body", where, body["content_type"]))
            else:
                cov["with_request_body"] += 1
                if body["has_example"]:
                    cov["with_request_example"] += 1
                elif body["kind"] == "json":
                    findings.append(_finding("no-request-example", where))
                s = flatten(doc, body["schema"])
                if schema_type(s) == "object" and s.get("properties") and not s.get("required"):
                    findings.append(_finding("no-required-fields", where))
        for p in op["parameters"]:
            if p["required"] and p["in"] in ("path", "query") and not p["has_example"]:
                s = flatten(doc, p["schema"])
                if not (p["has_default"] or "enum" in s or "const" in s):
                    findings.append(
                        _finding("no-param-example", where, f"{p['in']} parameter {p['name']}")
                    )
        success = [r for c, r in op["responses"].items() if c.startswith("2")]
        if not success:
            findings.append(_finding("no-success-response", where))
        else:
            if any(r["has_content"] for r in success):
                cov["with_success_body"] += 1
                if any(r["json"] and r["schema"] is not None for r in success):
                    cov["with_success_schema"] += 1
            for code, r in op["responses"].items():
                if not code.startswith("2"):
                    continue
                if r["has_content"] and not (r["json"] and r["schema"] is not None):
                    findings.append(_finding("no-response-schema", where, code))
                elif code in ("200", "201") and not r["has_content"]:
                    findings.append(_finding("no-response-body", where, code))
                elif r["json"] and not r["has_example"]:
                    findings.append(_finding("no-response-example", where, code))
        errors = [c for c in op["responses"] if c.startswith("4")]
        if errors or "default" in op["responses"]:
            cov["with_error_response"] += 1
        if not errors and "default" not in op["responses"]:
            findings.append(_finding("no-error-responses", where))
        for code in errors:
            r = op["responses"][code]
            if not (r["json"] and r["schema"] is not None):
                findings.append(_finding("no-error-schema", where, code))
        if op["requires_auth"]:
            cov["requiring_auth"] += 1
            if not any(c in op["responses"] for c in ("401", "403", "default")):
                findings.append(_finding("auth-without-401", where))
        elif (
            has_schemes
            and op["method"] in ("POST", "PUT", "PATCH", "DELETE")
            and not op["security"]
        ):
            findings.append(_finding("unprotected-write", where))
    return {"findings": findings, "coverage": cov}


def count_by_severity(findings: list[dict[str, str]]) -> dict[str, int]:
    out = {"error": 0, "warn": 0, "info": 0}
    for f in findings:
        out[f["severity"]] += 1
    return out


def coverage_rows(cov: dict[str, int]) -> list[tuple[str, int, int]]:
    """(label, count, out_of) rows for the coverage summary."""
    ops = cov["operations"]
    return [
        ("operations with an operationId", cov["with_operation_id"], ops),
        ("operations with a tag", cov["with_tag"], ops),
        ("request bodies with an example", cov["with_request_example"], cov["with_request_body"]),
        (
            "operations with a body in a 2xx response that has a schema",
            cov["with_success_schema"],
            cov["with_success_body"],
        ),
        ("operations with a documented 4xx or default response", cov["with_error_response"], ops),
    ]


def render_text(doc: dict[str, Any], result: dict[str, Any], coverage_only: bool = False) -> str:
    info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
    title = f"{info.get('title', 'API')} {info.get('version', '')}".strip()
    cov = result["coverage"]
    counts = count_by_severity(result["findings"])
    lines = [f"{title} (OpenAPI {doc.get('openapi')}): {cov['operations']} operations", ""]
    if coverage_only:
        pass
    elif result["findings"]:
        width = max(len(f["code"]) for f in result["findings"])
        for f in result["findings"]:
            lines.append(
                f"{f['severity'].upper():<5} {f['code']:<{width}}  {f['where']}: {f['message']}"
            )
    else:
        lines.append("No findings.")
    lines += ["Testability coverage"] if coverage_only else ["", "Testability coverage"]
    for label, n, of in coverage_rows(cov):
        pct = f"{(200 * n + of) // (2 * of)}%" if of else "n/a"
        lines.append(f"  {label}: {n}/{of} ({pct})")
    if not coverage_only:
        lines += [
            "",
            f"{counts['error']} errors, {counts['warn']} warnings, {counts['info']} notes",
        ]
    return "\n".join(lines) + "\n"


def render_markdown(doc: dict[str, Any], result: dict[str, Any]) -> str:
    info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
    title = f"{info.get('title', 'API')} {info.get('version', '')}".strip()
    cov = result["coverage"]
    counts = count_by_severity(result["findings"])
    lines = [
        f"## Spec gaps for {title}",
        "",
        f"{cov['operations']} operations: {counts['error']} errors, {counts['warn']} warnings, {counts['info']} notes.",
        "",
        "| Severity | Rule | Where | Detail |",
        "| --- | --- | --- | --- |",
    ]
    for f in result["findings"]:
        lines.append(f"| {f['severity']} | {f['code']} | `{f['where']}` | {f['message']} |")
    lines += ["", "| Coverage | Count | Share |", "| --- | --- | --- |"]
    for label, n, of in coverage_rows(cov):
        pct = f"{(200 * n + of) // (2 * of)}%" if of else "n/a"
        lines.append(f"| {label} | {n}/{of} | {pct} |")
    return "\n".join(lines) + "\n"
