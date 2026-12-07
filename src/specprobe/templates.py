"""Static helper code written into every generated suite (docs/data.js carries a copy)."""

from __future__ import annotations

APICHECK_HEAD = '''"""Helpers shared by the specprobe-generated tests: an HTTP client and response checks."""

from __future__ import annotations

import base64
import os
from typing import Any, Dict, Optional

import jsonschema
import __CLIENT__

from spec_schemas import COMPONENTS

TIMEOUT = float(os.environ.get("API_TIMEOUT", "10"))
NO_BODY = object()


def _snippet(response: Any) -> str:
    text = response.text or ""
    return text[:300] + ("..." if len(text) > 300 else "")


class ApiClient:
    """Sends requests to the API under test and adds credentials read from the environment."""

    def __init__(self, base_url: str, auth_schemes: list) -> None:
        self.base_url = base_url.rstrip("/")
        self.auth_schemes = auth_schemes
__CLIENT_INIT__
    def close(self) -> None:
        self.session.close()

    def credentials(self) -> tuple:
        """Headers and query parameters for the credentials found in the environment."""
        headers: Dict[str, str] = {}
        query: Dict[str, str] = {}
        cookies = []
        for scheme in self.auth_schemes:
            kind = scheme["kind"]
            if kind == "bearer":
                token = os.environ.get(scheme["env"])
                if token:
                    headers["Authorization"] = "Bearer " + token
            elif kind == "basic":
                user = os.environ.get(scheme["env_user"])
                if user:
                    raw = user + ":" + os.environ.get(scheme["env_password"], "")
                    headers["Authorization"] = "Basic " + base64.b64encode(raw.encode()).decode()
            elif kind == "apikey":
                key = os.environ.get(scheme["env"])
                if key and scheme["in"] == "header":
                    headers[scheme["name"]] = key
                elif key and scheme["in"] == "query":
                    query[scheme["name"]] = key
                elif key:
                    cookies.append(scheme["name"] + "=" + key)
        if cookies:
            headers["Cookie"] = "; ".join(cookies)
        return headers, query

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[dict] = None,
        headers: Optional[dict] = None,
        json: Any = NO_BODY,
        data: Optional[dict] = None,
        auth: bool = True,
    ) -> Any:
        """Send one request. Pass auth=False to leave out every credential."""
        send_headers: Dict[str, str] = {}
        send_params: Dict[str, Any] = {}
        if auth:
            cred_headers, cred_query = self.credentials()
            send_headers.update(cred_headers)
            send_params.update(cred_query)
        send_headers.update(headers or {})
        send_params.update(params or {})
        kwargs: Dict[str, Any] = {"params": send_params, "headers": send_headers}
        if json is not NO_BODY:
            kwargs["json"] = json
        if data is not None:
            kwargs["data"] = data
        return self._send(method, self.base_url + path, kwargs)

    def get(self, path: str, **kwargs: Any) -> Any:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Any:
        return self.request("POST", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> Any:
        return self.request("PUT", path, **kwargs)

    def patch(self, path: str, **kwargs: Any) -> Any:
        return self.request("PATCH", path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> Any:
        return self.request("DELETE", path, **kwargs)


def validate_json(instance: Any, schema: dict) -> None:
    """Raise AssertionError when the instance does not match the schema."""
    root = dict(schema)
    root["components"] = COMPONENTS
    validator = jsonschema.Draft202012Validator(root)
    error = jsonschema.exceptions.best_match(validator.iter_errors(instance))
    if error is not None:
        where = "/".join(str(part) for part in error.absolute_path) or "(root)"
        raise AssertionError(f"response body does not match the schema at {where}: {error.message}")


def check_response(response: Any, documented: Optional[dict] = None) -> None:
    """Assert a documented status code and, when the spec has one, a matching JSON body."""
    status = response.status_code
    if documented is None:
        assert 200 <= status < 300, f"expected a 2xx status, got {status}: {_snippet(response)}"
        return
    if status in documented:
        schema = documented[status]
    elif f"{status // 100}XX" in documented:
        schema = documented[f"{status // 100}XX"]
    else:
        listed = ", ".join(str(code) for code in documented)
        raise AssertionError(f"status {status} is not documented (documented: {listed}): {_snippet(response)}")
    if schema is None:
        return
    content_type = response.headers.get("content-type", "")
    assert "json" in content_type.lower(), f"expected a JSON body, got content-type {content_type!r}"
    try:
        body = response.json()
    except ValueError:
        raise AssertionError(f"the response body is not valid JSON: {_snippet(response)}") from None
    validate_json(body, schema)


def assert_client_error(response: Any) -> None:
    """Invalid input must be answered with a 4xx status, never a 2xx or a server error."""
    status = response.status_code
    assert 400 <= status < 500, f"expected a 4xx status, got {status}: {_snippet(response)}"


def assert_auth_rejected(response: Any) -> None:
    """A request without credentials must be answered with 401 or 403."""
    status = response.status_code
    assert status in (401, 403), f"expected 401 or 403 without credentials, got {status}: {_snippet(response)}"
'''

CLIENTS = {
    "requests": (
        "requests",
        "        self.session = requests.Session()\n\n"
        "    def _send(self, method: str, url: str, kwargs: dict) -> Any:\n"
        "        return self.session.request(method, url, timeout=TIMEOUT, allow_redirects=False, **kwargs)\n",
    ),
    "httpx": (
        "httpx",
        "        self.session = httpx.Client(timeout=TIMEOUT, follow_redirects=False)\n\n"
        "    def _send(self, method: str, url: str, kwargs: dict) -> Any:\n"
        "        return self.session.request(method, url, **kwargs)\n",
    ),
}


def apicheck_source(client: str) -> str:
    module, init = CLIENTS[client]
    return APICHECK_HEAD.replace("__CLIENT_INIT__\n", init).replace("__CLIENT__", module)


CONFTEST = '''"""Shared fixtures for the specprobe-generated tests.

Settings come from environment variables, so no credential is ever stored in these files:

  API_BASE_URL         where the API under test listens (required unless a default is set below)
__ENV_DOC__  API_ALLOW_DESTRUCTIVE=1  (or pytest --run-destructive) to run __DESTRUCTIVE_DOC__ tests
  API_TIMEOUT          seconds to wait for each response (default 10)
"""

import os

import pytest

from apicheck import ApiClient

DEFAULT_BASE_URL = __BASE_URL__
DESTRUCTIVE_METHODS = __METHODS__
AUTH_SCHEMES = __SCHEMES__


def pytest_addoption(parser):
    parser.addoption(
        "--run-destructive",
        action="store_true",
        default=False,
        help="also run tests that change or delete data (__DESTRUCTIVE_DOC__)",
    )


def pytest_configure(config):
    for name, text in [
        ("happy", "a valid request that should succeed"),
        ("negative", "invalid input that should be rejected with a 4xx status"),
        ("auth", "a request without credentials that should be rejected"),
        ("destructive", "changes or deletes data; skipped unless --run-destructive"),
    ]:
        config.addinivalue_line("markers", f"{name}: {text}")
    if not (os.environ.get("API_BASE_URL") or DEFAULT_BASE_URL) and not config.option.collectonly:
        raise pytest.UsageError("set API_BASE_URL to the API under test, for example http://localhost:8080")


def pytest_report_header(config):
    return f"specprobe: testing {os.environ.get('API_BASE_URL') or DEFAULT_BASE_URL}"


def pytest_collection_modifyitems(config, items):
    if config.getoption("--run-destructive") or os.environ.get("API_ALLOW_DESTRUCTIVE") == "1":
        return
    skip = pytest.mark.skip(reason="destructive; use --run-destructive or API_ALLOW_DESTRUCTIVE=1")
    for item in items:
        if "destructive" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def api():
    client = ApiClient(os.environ.get("API_BASE_URL") or DEFAULT_BASE_URL, AUTH_SCHEMES)
    yield client
    client.close()
'''
