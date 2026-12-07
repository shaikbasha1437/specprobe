"""Reference resolution and the operation model built from an OpenAPI document."""

from __future__ import annotations

import json
import re
from typing import Any

from .errors import SpecError

METHODS = ["get", "post", "put", "patch", "delete"]
JSON_TYPE = re.compile(r"^application/([a-z0-9.+-]+\+)?json(;.*)?$", re.I)
FORM_TYPE = "application/x-www-form-urlencoded"


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def slug(text: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")
    return out or "x"


def ref_target(doc: dict[str, Any], ref: str) -> Any:
    """Follow a local JSON pointer such as #/components/schemas/Pet."""
    if not ref.startswith("#"):
        raise SpecError(f"only local $ref values are supported, found {json.dumps(ref)}")
    node: Any = doc
    pointer = ref[1:]
    if pointer in ("", "/"):
        return doc
    if not pointer.startswith("/"):
        raise SpecError(f"unsupported $ref {json.dumps(ref)}")
    for raw in pointer[1:].split("/"):
        part = re.sub(r"%([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), raw)
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            raise SpecError(f"$ref {json.dumps(ref)} does not point to anything in the document")
    return node


def deref(doc: dict[str, Any], node: Any) -> Any:
    """Resolve a chain of $ref objects (a $ref to a $ref is allowed, a loop is not)."""
    for _ in range(30):
        if isinstance(node, dict) and isinstance(node.get("$ref"), str):
            node = ref_target(doc, node["$ref"])
        else:
            return node
    raise SpecError("a $ref chain is circular or too long")


def merge_schemas(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Combine two flattened schemas; keys of the first win, properties and required are joined."""
    out = dict(a)
    for key, value in b.items():
        if key == "properties" and isinstance(value, dict):
            props = dict(out.get("properties") or {})
            for pk, pv in value.items():
                if pk not in props:
                    props[pk] = pv
            out["properties"] = props
        elif key == "required" and isinstance(value, list):
            req = list(out.get("required") or [])
            for item in value:
                if item not in req:
                    req.append(item)
            out["required"] = req
        elif key not in out:
            out[key] = value
    return out


def flatten(doc: dict[str, Any], schema: Any, depth: int = 0) -> dict[str, Any]:
    """Resolve $ref and fold allOf (and the first oneOf/anyOf branch) into one plain schema."""
    if depth > 20:
        raise SpecError("a schema is nested or composed too deeply (circular allOf?)")
    s = deref(doc, schema)
    if not isinstance(s, dict):
        return {}
    for key in ("allOf", "oneOf", "anyOf"):
        parts = s.get(key)
        if isinstance(parts, list) and parts:
            base = {k: v for k, v in s.items() if k not in ("allOf", "oneOf", "anyOf")}
            chosen = parts if key == "allOf" else parts[:1]
            for part in chosen:
                base = merge_schemas(base, flatten(doc, part, depth + 1))
            return base
    return s


def schema_type(s: dict[str, Any]) -> str | None:
    """The single JSON type of a flattened schema (3.1 type arrays lose their null)."""
    t = s.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), None)
    if isinstance(t, str):
        return t
    if "properties" in s:
        return "object"
    if "items" in s:
        return "array"
    return None


def effective_security(doc: dict[str, Any], op: dict[str, Any]) -> list[Any]:
    if "security" in op:
        sec = op["security"]
    else:
        sec = doc.get("security")
    return sec if isinstance(sec, list) else []


def requires_auth(security: list[Any]) -> bool:
    if not security:
        return False
    return all(isinstance(req, dict) and len(req) > 0 for req in security)


def _example_of(doc: dict[str, Any], media: dict[str, Any]) -> tuple[bool, Any]:
    if "example" in media:
        return True, media["example"]
    examples = media.get("examples")
    if isinstance(examples, dict):
        for item in examples.values():
            item = deref(doc, item)
            if isinstance(item, dict) and "value" in item:
                return True, item["value"]
    return False, None


def _param_example(doc: dict[str, Any], p: dict[str, Any]) -> tuple[bool, Any]:
    found, value = _example_of(doc, p)
    if found:
        return True, value
    schema = flatten(doc, p.get("schema"))
    if "example" in schema:
        return True, schema["example"]
    if isinstance(schema.get("examples"), list) and schema["examples"]:
        return True, schema["examples"][0]
    return False, None


def _parameters(
    doc: dict[str, Any], path_item: dict[str, Any], op: dict[str, Any]
) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for source in (path_item.get("parameters"), op.get("parameters")):
        if not isinstance(source, list):
            continue
        for raw in source:
            p = deref(doc, raw)
            if not isinstance(p, dict) or not isinstance(p.get("name"), str):
                continue
            where = p.get("in")
            if where not in ("path", "query", "header", "cookie"):
                continue
            has_example, example = _param_example(doc, p)
            merged[where + ":" + p["name"]] = {
                "name": p["name"],
                "in": where,
                "required": bool(p.get("required")) or where == "path",
                "schema": p.get("schema") if isinstance(p.get("schema"), dict) else {},
                "has_example": has_example,
                "example": example,
                "has_default": "default" in flatten(doc, p.get("schema")),
            }
    return list(merged.values())


def _body(doc: dict[str, Any], op: dict[str, Any]) -> dict[str, Any] | None:
    rb = deref(doc, op.get("requestBody"))
    if not isinstance(rb, dict) or not isinstance(rb.get("content"), dict):
        return None
    content = rb["content"]
    chosen = next((k for k in content if JSON_TYPE.match(k)), None)
    if chosen is None and FORM_TYPE in content:
        chosen = FORM_TYPE
    supported = chosen is not None
    if chosen is None:
        chosen = next(iter(content), None)
        if chosen is None:
            return None
    media = deref(doc, content[chosen])
    media = media if isinstance(media, dict) else {}
    has_example, example = _example_of(doc, media)
    schema = media.get("schema") if isinstance(media.get("schema"), dict) else {}
    if not has_example:
        flat = flatten(doc, schema)
        if "example" in flat:
            has_example, example = True, flat["example"]
    return {
        "content_type": chosen,
        "kind": "json" if JSON_TYPE.match(chosen) else ("form" if chosen == FORM_TYPE else "other"),
        "supported": supported,
        "schema": schema,
        "required": bool(rb.get("required")),
        "has_example": has_example,
        "example": example,
    }


def _responses(doc: dict[str, Any], op: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = op.get("responses")
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(raw, dict):
        return out
    for code in sorted(raw, key=lambda c: str(c)):
        resp = deref(doc, raw[code])
        resp = resp if isinstance(resp, dict) else {}
        content = resp.get("content") if isinstance(resp.get("content"), dict) else {}
        key = next((k for k in content if JSON_TYPE.match(k)), None)
        media = deref(doc, content[key]) if key else {}
        media = media if isinstance(media, dict) else {}
        has_example, _ = _example_of(doc, media)
        schema = media.get("schema") if isinstance(media.get("schema"), dict) else None
        if schema is not None and not has_example and "example" in flatten(doc, schema):
            has_example = True
        out[str(code)] = {
            "code": str(code),
            "has_content": len(content) > 0,
            "json": key is not None,
            "schema": schema,
            "has_example": has_example,
        }
    return out


def collect_operations(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """All GET/POST/PUT/PATCH/DELETE operations in document order."""
    ops: list[dict[str, Any]] = []
    for path, raw_item in doc["paths"].items():
        item = deref(doc, raw_item)
        if not isinstance(item, dict) or not str(path).startswith("/"):
            continue
        for method in METHODS:
            op = item.get(method)
            if not isinstance(op, dict):
                continue
            tags = op.get("tags")
            tag = tags[0] if isinstance(tags, list) and tags and isinstance(tags[0], str) else None
            security = effective_security(doc, op)
            ops.append(
                {
                    "method": method.upper(),
                    "path": str(path),
                    "tag": tag,
                    "operation_id": op.get("operationId")
                    if isinstance(op.get("operationId"), str)
                    else None,
                    "parameters": _parameters(doc, item, op),
                    "body": _body(doc, op),
                    "responses": _responses(doc, op),
                    "security": security,
                    "requires_auth": requires_auth(security),
                    "deprecated": bool(op.get("deprecated")),
                }
            )
    return ops


def op_label(op: dict[str, Any]) -> str:
    return f"{op['method']} {op['path']}"


def op_name(op: dict[str, Any]) -> str:
    if op["operation_id"]:
        return slug(re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", op["operation_id"]))
    parts = [p for p in op["path"].split("/") if p]
    words = []
    for part in parts:
        m = re.match(r"^\{(.*)\}$", part)
        words.append("by_" + slug(m.group(1)) if m else slug(part))
    return (
        slug(op["method"].lower() + "_" + "_".join(words))
        if words
        else op["method"].lower() + "_root"
    )
