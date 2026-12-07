"""Turn an OpenAPI document into the files of a pytest suite."""

from __future__ import annotations

import json
from typing import Any

from . import __version__
from .cases import format_path, plan_operation, unique_names
from .errors import SpecError
from .model import collect_operations, deref, op_label, slug
from .pyfmt import flat, literal
from .templates import CONFTEST, apicheck_source

SCHEMA_MAP = ("properties", "patternProperties", "$defs", "definitions", "dependentSchemas")
SCHEMA_ONE = (
    "items", "additionalProperties", "not", "contains", "propertyNames", "if", "then", "else",
    "unevaluatedItems", "unevaluatedProperties", "additionalItems",
)  # fmt: skip
SCHEMA_LIST = ("allOf", "anyOf", "oneOf", "prefixItems")
DROP = {
    "example", "examples", "xml", "externalDocs", "discriminator", "readOnly", "writeOnly",
    "deprecated", "description", "title",
}  # fmt: skip
LINE = 88


def safe_text(text: Any) -> str:
    """Keep a title or name from breaking out of a generated docstring."""
    return str(text).replace("\\", "/").replace('"', "'").replace("\n", " ").replace("\r", " ")


def to_jsonschema(node: Any, v30: bool) -> Any:
    """Convert an OpenAPI schema to plain JSON Schema (3.0 nullable and exclusive bounds)."""
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for k, v in node.items():
        if k in DROP or (v30 and k == "nullable"):
            continue
        if k == "$ref":
            if not isinstance(v, str) or not v.startswith("#/components/schemas/"):
                raise SpecError(
                    f"schema $ref {json.dumps(v)} is not supported; use #/components/schemas/..."
                )
            out[k] = v
        elif k in SCHEMA_MAP and isinstance(v, dict):
            out[k] = {pk: to_jsonschema(pv, v30) for pk, pv in v.items()}
        elif k in SCHEMA_ONE:
            out[k] = to_jsonschema(v, v30)
        elif k in SCHEMA_LIST and isinstance(v, list):
            out[k] = [to_jsonschema(x, v30) for x in v]
        elif v30 and k == "minimum" and node.get("exclusiveMinimum") is True:
            out["exclusiveMinimum"] = v
        elif v30 and k == "maximum" and node.get("exclusiveMaximum") is True:
            out["exclusiveMaximum"] = v
        elif v30 and k in ("exclusiveMinimum", "exclusiveMaximum") and isinstance(v, bool):
            continue
        else:
            out[k] = v
    if v30 and node.get("nullable") is True:
        t = out.get("type")
        if isinstance(t, str):
            out["type"] = [t, "null"]
        elif isinstance(t, list) and "null" not in t:
            out["type"] = t + ["null"]
        if isinstance(out.get("enum"), list) and None not in out["enum"]:
            out["enum"] = out["enum"] + [None]
        if t is None:
            out = {"anyOf": [out, {"type": "null"}]}
    return out


def auth_schemes(doc: dict[str, Any]) -> list[dict[str, Any]]:
    comps = doc.get("components")
    raw = comps.get("securitySchemes") if isinstance(comps, dict) else None
    found: list[tuple[str, dict[str, Any]]] = []
    if isinstance(raw, dict):
        for name, item in raw.items():
            s = deref(doc, item)
            if not isinstance(s, dict):
                continue
            kind = None
            if s.get("type") == "http" and str(s.get("scheme", "")).lower() == "basic":
                kind = "basic"
            elif s.get("type") in ("http", "oauth2", "openIdConnect"):
                kind = "bearer"
            elif s.get("type") == "apiKey" and s.get("in") in ("header", "query", "cookie"):
                kind = "apikey"
            if kind:
                found.append((kind, {"name": str(name), "scheme": s}))
    out: list[dict[str, Any]] = []
    for kind, info in found:
        many = sum(1 for k, _ in found if k == kind) > 1
        suffix = "_" + slug(info["name"]).upper() if many else ""
        if kind == "bearer":
            out.append({"kind": "bearer", "env": "API_BEARER_TOKEN" + suffix})
        elif kind == "basic":
            out.append(
                {
                    "kind": "basic",
                    "env_user": "API_BASIC_USER" + suffix,
                    "env_password": "API_BASIC_PASSWORD" + suffix,
                }  # fmt: skip
            )
        else:
            s = info["scheme"]
            out.append(
                {
                    "kind": "apikey",
                    "in": s["in"],
                    "name": str(s.get("name", "api_key")),
                    "env": "API_KEY" + suffix,
                }  # fmt: skip
            )
    return out


def _call(indent: str, head: str, args: list[str]) -> str:
    one = f"{indent}{head}({', '.join(args)})"
    if len(one) <= LINE or not args:
        return one
    inner = "\n".join(f"{indent}    {a}," for a in args)
    return f"{indent}{head}(\n{inner}\n{indent})"


def _statuses_call(statuses: list[Any], v30: bool) -> str:
    if not statuses:
        return "    check_response(response)"
    entries = [(k, None if s is None else to_jsonschema(s, v30)) for k, s in statuses]
    text = "{" + ", ".join(f"{flat_key(k)}: {flat(s)}" for k, s in entries) + "}"
    one = f"    check_response(response, {text})"
    if len(one) <= LINE:
        return one
    lines = "\n".join(f"            {flat_key(k)}: {literal(s, 12)}," for k, s in entries)
    return f"    check_response(\n        response,\n        {{\n{lines}\n        }},\n    )"


def flat_key(k: Any) -> str:
    return json.dumps(k) if isinstance(k, str) else str(k)


def render_case(
    op: dict[str, Any], case: dict[str, Any], destructive: set[str], v30: bool, used: set[str]
) -> str:
    req = case["request"]
    lines: list[str] = []
    if op["method"] in destructive:
        lines.append("@pytest.mark.destructive")
    lines.append("@pytest.mark." + case["kind"])
    lines.append(f"def {case['name']}(api):")
    lines.append(f'    """{safe_text(case["doc"])}"""')
    args = [json.dumps(format_path(op["path"], req["path_values"]), ensure_ascii=False)]
    if req["query"]:
        args.append(f"params={literal(req['query'], 4)}")
    if req["headers"]:
        args.append(f"headers={literal(req['headers'], 4)}")
    if req["has_body"]:
        keyword = "json" if op["body"]["kind"] == "json" else "data"
        lines.append(f"    body = {literal(req['body'], 4)}")
        args.append(f"{keyword}=body")
    if case.get("no_auth"):
        args.append("auth=False")
    lines.append(_call("    ", "response = api." + op["method"].lower(), args))
    if case["kind"] == "happy":
        lines.append(_statuses_call(case["statuses"], v30))
        used.add("check_response")
    elif case["kind"] == "auth":
        lines.append("    assert_auth_rejected(response)")
        used.add("assert_auth_rejected")
    else:
        lines.append("    assert_client_error(response)")
        used.add("assert_client_error")
    return "\n".join(lines)


def generate(
    doc: dict[str, Any],
    seed: int = 0,
    client: str = "requests",
    base_url: str | None = None,
    auth_checks: bool = True,
    destructive: tuple[str, ...] = ("DELETE", "PUT", "PATCH"),
) -> dict[str, Any]:
    """Return {"files": {name: text}, "counts": {...}, "skipped": [...]} for the document."""
    if client not in ("requests", "httpx"):
        raise SpecError(f"unknown client {json.dumps(client)}; use requests or httpx")
    v30 = str(doc.get("openapi", "")).startswith("3.0")
    info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
    title = safe_text(info.get("title") or "the API")
    version = safe_text(info.get("version") or "")
    api_name = (title + " " + version).strip()
    dset = {m.upper() for m in destructive}

    plans: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    skipped: list[dict[str, str]] = []
    for op in collect_operations(doc):
        body = op["body"]
        if body is not None and not body["supported"]:
            skipped.append(
                {
                    "operation": op_label(op),
                    "reason": f"request body type {body['content_type']} is not supported",
                }
            )
            continue
        plans.append((op, plan_operation(doc, op, seed, auth_checks)))
    unique_names(plans)

    by_tag: dict[str, list[tuple[dict[str, Any], list[dict[str, Any]]]]] = {}
    tag_names: dict[str, str] = {}
    for op, cases in plans:
        tag = op["tag"] or "default"
        key = slug(tag)
        by_tag.setdefault(key, []).append((op, cases))
        tag_names.setdefault(key, tag)

    files: dict[str, str] = {}
    counts = {"tests": 0, "happy": 0, "negative": 0, "auth": 0, "destructive": 0}
    stamp = f"Generated by specprobe {__version__} (seed {seed}). Re-generate instead of editing."
    for key in sorted(by_tag):
        used: set[str] = set()
        blocks: list[str] = []
        for op, cases in by_tag[key]:
            for case in cases:
                blocks.append(render_case(op, case, dset, v30, used))
                counts["tests"] += 1
                counts[case["kind"]] += 1
                if op["method"] in dset:
                    counts["destructive"] += 1
        head = (
            f'"""Tests for the "{safe_text(tag_names[key])}" tag of {api_name}.\n\n{stamp}\n"""\n\n'
            f"import pytest\n\nfrom apicheck import {', '.join(sorted(used))}\n"
        )
        files[f"test_{key}.py"] = head + "\n\n" + "\n\n\n".join(blocks) + "\n"

    comps = doc.get("components") if isinstance(doc.get("components"), dict) else {}
    raw_schemas = comps.get("schemas") if isinstance(comps.get("schemas"), dict) else {}
    schemas = {name: to_jsonschema(s, v30) for name, s in raw_schemas.items()}
    files["spec_schemas.py"] = (
        f'"""JSON Schemas of the components of {api_name}, converted for jsonschema.\n\n{stamp}\n"""\n\n'
        f"COMPONENTS = {literal({'schemas': schemas}, 0)}\n"
    )
    files["apicheck.py"] = apicheck_source(client)

    servers = doc.get("servers") if isinstance(doc.get("servers"), list) else []
    default_url = base_url
    if default_url is None and servers and isinstance(servers[0], dict):
        url = str(servers[0].get("url", ""))
        host = url.split("://", 1)[1].split("/", 1)[0] if "://" in url else ""
        host = host.rsplit("@", 1)[-1]
        if host.split(":")[0] in ("localhost", "127.0.0.1", "[::1]", "0.0.0.0") and "{" not in url:
            default_url = url
    schemes = auth_schemes(doc)
    env_doc = ""
    for s in schemes:
        if s["kind"] == "bearer":
            env_doc += f"  {s['env']}  bearer token placeholder for protected operations\n"
        elif s["kind"] == "basic":
            env_doc += f"  {s['env_user']} / {s['env_password']}  basic credentials placeholders\n"
        else:
            env_doc += f"  {s['env']}  API key sent in the {s['in']} as {s['name']}\n"
    methods = sorted(dset)
    conftest = (
        CONFTEST.replace("__ENV_DOC__", env_doc)
        .replace("__DESTRUCTIVE_DOC__", "/".join(methods) if methods else "destructive")
        .replace("__BASE_URL__", json.dumps(default_url) if default_url else "None")
        .replace("__METHODS__", flat(methods))
        .replace("__SCHEMES__", literal(schemes, 0))
    )
    files["conftest.py"] = conftest
    return {"files": files, "counts": counts, "skipped": skipped}


def write_files(result: dict[str, Any], out_dir: str, force: bool) -> list[str]:
    """Write the generated files; refuse to touch a directory with other content unless forced."""
    import os

    os.makedirs(out_dir, exist_ok=True)
    existing = [n for n in os.listdir(out_dir) if not n.startswith(".") and n != "__pycache__"]
    if existing and not force:
        raise SpecError(f"{out_dir} is not empty; use --force to overwrite the generated files")
    written = []
    if force:
        for name in existing:
            path = os.path.join(out_dir, name)
            if name.startswith("test_") and name.endswith(".py") and name not in result["files"]:
                with open(path, encoding="utf-8") as handle:
                    if "Generated by specprobe" in handle.read(600):
                        os.remove(path)
    for name, text in result["files"].items():
        with open(os.path.join(out_dir, name), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        written.append(name)
    return written
