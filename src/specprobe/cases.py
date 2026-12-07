"""Plan the test cases for each operation: happy path, auth check and negative cases."""

from __future__ import annotations

import copy
from typing import Any

from .model import flatten, is_number, op_label, op_name, schema_type, slug
from .rng import Rng
from .values import gen_value, violations, wrong_type_value

SKIP_HEADERS = {"authorization", "accept", "content-type"}


def encode_segment(value: Any) -> str:
    """Percent-encode a path value; unreserved characters stay as they are."""
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif is_number(value) and value == int(value):
        text = str(int(value))
    else:
        text = str(value)
    out = ""
    for byte in text.encode("utf-8"):
        ch = chr(byte)
        if ch.isalnum() and byte < 128 or ch in "-._~":
            out += ch
        else:
            out += "%%%02X" % byte
    return out


def format_path(template: str, values: dict[str, Any]) -> str:
    out = template
    for name, value in values.items():
        out = out.replace("{" + name + "}", encode_segment(value))
    return out


def param_value(doc: dict[str, Any], p: dict[str, Any], rng: Rng) -> Any:
    if p["has_example"]:
        return copy.deepcopy(p["example"])
    return gen_value(doc, p["schema"], rng)


def _path_names(template: str) -> list[str]:
    names: list[str] = []
    i = 0
    while True:
        a = template.find("{", i)
        if a < 0:
            return names
        b = template.find("}", a)
        if b < 0:
            return names
        names.append(template[a + 1 : b])
        i = b + 1


def valid_request(doc: dict[str, Any], op: dict[str, Any], rng: Rng) -> dict[str, Any]:
    """A request built only from valid values: the base every case is derived from."""
    path_params = {p["name"]: p for p in op["parameters"] if p["in"] == "path"}
    path_values: dict[str, Any] = {}
    for name in _path_names(op["path"]):
        p = path_params.get(name) or {"name": name, "has_example": False, "schema": {}}
        path_values[name] = param_value(doc, p, rng)
    query: dict[str, Any] = {}
    headers: dict[str, Any] = {}
    for p in op["parameters"]:
        if p["in"] == "query" and (p["required"] or p["has_example"]):
            query[p["name"]] = param_value(doc, p, rng)
        elif p["in"] == "header" and p["required"] and p["name"].lower() not in SKIP_HEADERS:
            headers[p["name"]] = param_value(doc, p, rng)
    body = op["body"]
    has_body, body_value = False, None
    if body is not None and body["supported"]:
        has_body = True
        body_value = (
            copy.deepcopy(body["example"])
            if body["has_example"]
            else gen_value(doc, body["schema"], rng)
        )
    return {
        "path_values": path_values,
        "query": query,
        "headers": headers,
        "has_body": has_body,
        "body": body_value,
    }


def success_statuses(op: dict[str, Any]) -> list[Any]:
    """Documented 2xx codes as ints (or '2XX'), each with its JSON schema or None."""
    out: list[tuple[Any, Any]] = []
    for code, resp in op["responses"].items():
        if len(code) == 3 and code[0] == "2" and code[1:].isdigit():
            key: Any = int(code)
        elif code == "2XX":
            key = code
        else:
            continue
        schema = resp["schema"] if resp["json"] and resp["schema"] is not None else None
        out.append((key, schema))
    return out


def _case(
    kind: str, suffix: str, doc_line: str, req: dict[str, Any], **extra: Any
) -> dict[str, Any]:
    case = {"kind": kind, "suffix": suffix, "doc": doc_line, "request": req}
    case.update(extra)
    return case


def _with(req: dict[str, Any], **changes: Any) -> dict[str, Any]:
    out = copy.deepcopy(req)
    out.update(changes)
    return out


def plan_operation(
    doc: dict[str, Any], op: dict[str, Any], seed: int, auth_checks: bool
) -> list[dict[str, Any]]:
    """The ordered test cases for one operation."""
    label = op_label(op)
    rng = Rng(f"{seed}|{op['method']}|{op['path']}")
    base = valid_request(doc, op, rng)
    cases: list[dict[str, Any]] = []
    cases.append(
        _case(
            "happy",
            "happy_path",
            f"{label} succeeds and the response matches the spec.",
            base,
            statuses=success_statuses(op),
        )  # fmt: skip
    )
    if auth_checks and op["requires_auth"]:
        cases.append(
            _case(
                "auth",
                "requires_auth",
                f"{label} without credentials is rejected with 401 or 403.",
                base,
                no_auth=True,
            )  # fmt: skip
        )

    # path parameters
    declared = {p["name"]: p for p in op["parameters"] if p["in"] == "path"}
    count = 0
    for name, value in base["path_values"].items():
        if count >= 4:
            break
        p = declared.get(name) or {"schema": {}}
        s = flatten(doc, p["schema"])
        slugged = slug(name)
        t = schema_type(s)
        unknown: Any
        if t in ("integer", "number"):
            unknown = 987654321
        elif s.get("format") == "uuid":
            unknown = "00000000-0000-0000-0000-000000000000"
        else:
            unknown = "nonexistent-0000"
        cases.append(
            _case(
                "negative",
                f"path_{slugged}_unknown",
                f"{label} with a {name} that does not exist is rejected with a 4xx status.",
                _with(base, path_values={**base["path_values"], name: unknown}),
            )  # fmt: skip
        )
        count += 1
        bad = wrong_type_value(s)
        if bad is not None and t != "string":
            cases.append(
                _case(
                    "negative",
                    f"path_{slugged}_wrong_type",
                    f"{label} with a non-{t} {name} is rejected with a 4xx status.",
                    _with(base, path_values={**base["path_values"], name: bad}),
                )  # fmt: skip
            )
            count += 1
        for label2, bad_value in violations(doc, p["schema"], rng):
            if count >= 4:
                break
            if label2 in ("not_in_enum",):
                continue
            cases.append(
                _case(
                    "negative",
                    f"path_{slugged}_{label2}",
                    f"{label} with {name} {label2.replace('_', ' ')} is rejected with a 4xx status.",
                    _with(base, path_values={**base["path_values"], name: bad_value}),
                )  # fmt: skip
            )
            count += 1

    # query parameters
    count = 0
    for p in op["parameters"]:
        if p["in"] != "query" or count >= 4:
            continue
        s = flatten(doc, p["schema"])
        slugged = slug(p["name"])
        if p["required"] and p["name"] in base["query"]:
            q = {k: v for k, v in base["query"].items() if k != p["name"]}
            cases.append(
                _case(
                    "negative",
                    f"query_{slugged}_missing",
                    f'{label} without the required query parameter "{p["name"]}" is rejected with a 4xx status.',
                    _with(base, query=q),
                )  # fmt: skip
            )
            count += 1
        found = []
        bad = wrong_type_value(s)
        if bad is not None and schema_type(s) != "string":
            found.append(("wrong_type", bad))
        found.extend(violations(doc, p["schema"], rng))
        for label2, bad_value in found:
            if count >= 4:
                break
            q = dict(base["query"])
            q[p["name"]] = bad_value
            cases.append(
                _case(
                    "negative",
                    f"query_{slugged}_{label2}",
                    f'{label} with query parameter "{p["name"]}" {label2.replace("_", " ")} is rejected with a 4xx status.',
                    _with(base, query=q),
                )  # fmt: skip
            )
            count += 1

    # request body
    body_op = op["body"]
    if base["has_body"] and isinstance(base["body"], dict) and body_op is not None:
        s = flatten(doc, body_op["schema"])
        props = s.get("properties") if isinstance(s.get("properties"), dict) else {}
        required = s.get("required") if isinstance(s.get("required"), list) else []
        value = base["body"]

        def readonly(key: str) -> bool:
            return flatten(doc, props.get(key)).get("readOnly") is True

        n = 0
        for key in required:
            if n >= 3:
                break
            if key in value and not readonly(key):
                trimmed = {k: v for k, v in value.items() if k != key}
                cases.append(
                    _case(
                        "negative",
                        f"body_{slug(key)}_missing",
                        f'{label} without the required body field "{key}" is rejected with a 4xx status.',
                        _with(base, body=trimmed),
                    )  # fmt: skip
                )
                n += 1
        n = 0
        for key in props:
            if n >= 2:
                break
            if key not in value or readonly(key):
                continue
            bad = wrong_type_value(flatten(doc, props[key]))
            if bad is None:
                continue
            changed = dict(value)
            changed[key] = bad
            cases.append(
                _case(
                    "negative",
                    f"body_{slug(key)}_wrong_type",
                    f'{label} with a wrong type for body field "{key}" is rejected with a 4xx status.',
                    _with(base, body=changed),
                )  # fmt: skip
            )
            n += 1
        n = 0
        for key in props:
            if n >= 6:
                break
            if key not in value or readonly(key):
                continue
            for label2, bad_value in violations(doc, props[key], rng):
                if n >= 6:
                    break
                changed = dict(value)
                changed[key] = bad_value
                cases.append(
                    _case(
                        "negative",
                        f"body_{slug(key)}_{label2}",
                        f'{label} with body field "{key}" {label2.replace("_", " ")} is rejected with a 4xx status.',
                        _with(base, body=changed),
                    )  # fmt: skip
                )
                n += 1
    return cases


def unique_names(ops_cases: list[tuple[dict[str, Any], list[dict[str, Any]]]]) -> None:
    """Give each case a unique test function name (in place)."""
    used: set[str] = set()
    for op, cases in ops_cases:
        base = op_name(op)
        for case in cases:
            name = f"test_{base}_{case['suffix']}"
            candidate, i = name, 2
            while candidate in used:
                candidate = f"{name}_{i}"
                i += 1
            used.add(candidate)
            case["name"] = candidate
