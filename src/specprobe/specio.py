"""Read an OpenAPI 3.0 or 3.1 document from a file, a URL or text, as YAML or JSON."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any

import yaml

from .errors import SpecError

MAX_BYTES = 20 * 1024 * 1024


class _Loader(yaml.SafeLoader):
    """YAML with the JSON-compatible core types only, so the browser demo reads the same values.

    No timestamps, no yes/no booleans, no sexagesimal numbers and no merge keys: a value is a
    boolean only when it is written true or false, and a date stays a string.
    """


_Loader.yaml_implicit_resolvers = {}
_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:null", re.compile(r"^(?:~|null|Null|NULL|)$"), ["~", "n", "N", ""]
)
_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF")
)
_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:int",
    re.compile(r"^(?:[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+)$"),
    list("-+0123456789"),
)
_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:float",
    re.compile(r"^[-+]?(?:[0-9]+\.[0-9]*|\.[0-9]+|[0-9]+)(?:[eE][-+]?[0-9]+)?$"),
    list("-+0123456789."),
)


def _int_constructor(loader: yaml.SafeLoader, node: yaml.Node) -> int:
    text = str(loader.construct_scalar(node))  # type: ignore[arg-type]
    return int(text, 0) if text[:2] in ("0x", "0o") else int(text)


_Loader.add_constructor("tag:yaml.org,2002:int", _int_constructor)


def parse_text(text: str) -> Any:
    """Parse YAML or JSON text into plain Python data."""
    stripped = text.lstrip("\ufeff \t\r\n")
    if stripped.startswith("{"):
        try:
            return json.loads(stripped)
        except ValueError:
            pass
    try:
        return yaml.load(stripped, Loader=_Loader)  # noqa: S506 - SafeLoader subclass
    except yaml.YAMLError as exc:
        raise SpecError(f"the document is neither valid JSON nor valid YAML: {exc}") from exc


def read_source(source: str) -> str:
    """Return the text of a local file or an http(s) URL."""
    if re.match(r"^https?://", source, re.I):
        request = urllib.request.Request(source, headers={"User-Agent": "specprobe"})
        try:
            with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310
                data = response.read(MAX_BYTES + 1)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise SpecError(f"could not fetch {source}: {exc}") from exc
    else:
        try:
            with open(source, "rb") as handle:
                data = handle.read(MAX_BYTES + 1)
        except OSError as exc:
            raise SpecError(f"could not read {source}: {exc.strerror or exc}") from exc
    if len(data) > MAX_BYTES:
        raise SpecError(f"{source} is larger than {MAX_BYTES // (1024 * 1024)} MB")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SpecError(f"{source} is not UTF-8 text") from exc


def check_document(doc: Any) -> dict[str, Any]:
    """Make sure the parsed data is an OpenAPI 3.0 or 3.1 document."""
    if not isinstance(doc, dict):
        raise SpecError("the document is not an OpenAPI object")
    if "swagger" in doc and "openapi" not in doc:
        raise SpecError(
            "this is a Swagger 2.0 document; specprobe reads OpenAPI 3.0 and 3.1 "
            "(convert it first, for example with swagger-converter)"
        )
    version = doc.get("openapi")
    if not isinstance(version, str) or not re.match(r"^3\.[01](\.\d+)?", version):
        raise SpecError(
            f'unsupported or missing "openapi" version: {json.dumps(version)} (need 3.0.x or 3.1.x)'
        )
    if not isinstance(doc.get("paths"), dict):
        raise SpecError('the document has no "paths" object')
    return doc


def load_spec_text(text: str) -> dict[str, Any]:
    return check_document(parse_text(text))


def load_spec(source: str) -> dict[str, Any]:
    return load_spec_text(read_source(source))
