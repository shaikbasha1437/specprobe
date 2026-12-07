# specprobe

[![PyPI](https://img.shields.io/pypi/v/spec2pytest)](https://pypi.org/project/spec2pytest/)
[![CI](https://github.com/shaikbasha1437/specprobe/actions/workflows/ci.yml/badge.svg)](https://github.com/shaikbasha1437/specprobe/actions/workflows/ci.yml)

Turn an OpenAPI spec into a runnable pytest suite, and find the spec gaps that make an API hard to test.

specprobe reads an OpenAPI 3.0 or 3.1 document (YAML or JSON, a file or a URL), resolves its local `$ref` values and writes readable pytest files: a happy path for every operation that also validates the response against the spec, negative cases that expect a 4xx, and an optional check that a request without credentials is refused. The output is deterministic for a seed, uses `requests` or `httpx`, reads the base URL and credentials from environment variables, and marks destructive tests so they are skipped unless you ask for them. `specprobe lint` lists what the spec leaves out (no examples, no response schema, no documented 4xx) before those gaps turn into weak tests.

[Try the in-browser demo](https://shaikbasha1437.github.io/specprobe/) (paste a spec and preview the generated files; everything runs in your browser and nothing is uploaded) · [Sample spec](examples/petshelter.yaml)

## Install

Python 3.9 or newer is required. The generator itself only needs PyYAML:

```sh
pip install spec2pytest
```

The distribution on PyPI is named `spec2pytest` because `specprobe` was rejected as too similar to an existing project; the import package and the command are still `specprobe`.

To install from the repository instead:

```sh
pip install git+https://github.com/shaikbasha1437/specprobe.git
```

The suites it writes need `pytest`, `jsonschema` and an HTTP library:

```sh
pip install pytest requests jsonschema        # or: pip install pytest httpx jsonschema
```

From a checkout, `pip install -e ".[test]"` installs everything used by the project's own tests.

## Quick start

The package bundles a small sample API, the Pet Shelter API (seven operations), and a server for it that uses only the standard library. In one terminal:

```sh
specprobe demo-server            # listens on http://127.0.0.1:8080
```

In another:

```sh
specprobe sample -o petshelter.yaml
specprobe generate petshelter.yaml -o api_tests
API_BASE_URL=http://127.0.0.1:8080 API_BEARER_TOKEN=demo-token \
  python -m pytest api_tests --run-destructive
```

`generate` prints what it wrote. For the sample it writes 53 tests (7 happy-path, 42 negative, 4 auth checks) and marks 20 of them destructive. Against the correct demo server all 53 pass. `demo-token` is a placeholder the demo server accepts; no real credential is ever needed or written to a file.

To watch the tests catch bugs, stop the server and run `specprobe demo-server --buggy`. It serves the same API with five deliberate bugs (a list total sent as a string, out-of-range values accepted, DELETE without a token check, an unknown id answered with 200, and a crash on a non-numeric id). With the same suite, 15 tests fail and 38 pass, and the failure messages name the problem, for example `expected a 4xx status, got 201`.

Generate straight from a URL if the spec is published:

```sh
specprobe generate https://example.com/openapi.json -o api_tests --base-url http://localhost:3000
```

## What the tests check

For every GET, POST, PUT, PATCH and DELETE operation, specprobe writes:

- **Happy path.** A request built from the spec's examples where there are some, otherwise from the schema (required parameters, plus optional ones that carry an example). It asserts that the status is one of the documented 2xx codes and that the JSON body validates against the documented response schema (`jsonschema`, Draft 2020-12; OpenAPI 3.0 `nullable` and boolean `exclusiveMinimum` are converted).
- **Negative cases**, each expecting a 4xx and never a 2xx or a 5xx:
  - a required body field missing, a body field of the wrong type, and values outside `enum`, `minimum`, `maximum`, `minLength`, `maxLength`, `minItems` and `maxItems`;
  - a required query parameter missing, or a query parameter of the wrong type or out of range;
  - a path id that does not exist, is not the right type or is out of range.
- **Auth check** (`--no-auth-checks` turns it off). For operations whose effective `security` requires credentials, the happy-path request is sent without any and must be answered with 401 or 403. An operation with an empty security requirement, which means anonymous access is allowed, gets no auth check.

Tests are grouped into one file per tag (`test_pets.py`, `test_adoptions.py`, ...; operations without a tag go to `test_default.py`). Every test is a plain function with a one-line docstring, a literal request and one assertion, so a failure is easy to read and the file can be edited or copied. Markers: `happy`, `negative`, `auth`, `destructive`.

Values are chosen in this order: `example`, `examples`, `default`, `const`, first `enum` value, then built from the type, format (`date-time`, `email`, `uuid`, `uri` and more), simple `pattern` expressions and length and range limits. A seeded generator keeps them stable: the same spec and `--seed` always give identical files. Recursive schemas stop at the point where they would loop.

### Destructive tests

DELETE, PUT and PATCH tests (change it with `--destructive`) carry `@pytest.mark.destructive` and are skipped unless you pass `--run-destructive` or set `API_ALLOW_DESTRUCTIVE=1`. Run them against a test environment you can reset.

### Environment variables

The generated `conftest.py` documents these at the top. Nothing secret is stored in the files.

| Variable | Meaning |
| --- | --- |
| `API_BASE_URL` | where the API under test listens (a default is written only when the spec names a localhost server or you pass `--base-url`) |
| `API_BEARER_TOKEN` | bearer token for `http bearer`, `oauth2` and `openIdConnect` schemes |
| `API_KEY` | key for an `apiKey` scheme, sent in the header, query string or cookie the spec names |
| `API_BASIC_USER`, `API_BASIC_PASSWORD` | credentials for an `http basic` scheme |
| `API_ALLOW_DESTRUCTIVE` | `1` to run destructive tests, like `--run-destructive` |
| `API_TIMEOUT` | seconds to wait for each response (default 10) |

When a spec defines several schemes of the same kind, each gets a suffix from its name, for example `API_BEARER_TOKEN_OAUTH`.

## Spec gaps: `lint` and `coverage`

```sh
specprobe lint petshelter.yaml
specprobe lint petshelter.yaml --format markdown --fail-on warn
specprobe coverage petshelter.yaml
```

`lint` lists findings with a severity (`error`, `warn` or `info`) and a rule name, then a coverage summary. For the sample spec it reports 3 warnings and 11 notes, for example `no-request-example` (a JSON request body without an example, so the payload is synthetic) and `no-error-schema` (a 4xx response without a body schema). `--fail-on warn` exits with status 1 when a finding of that severity exists, so the check can gate a pipeline. `coverage` prints only the summary (operations with an operationId or a tag, request bodies with an example, 2xx bodies that have a schema, operations with a documented 4xx or default response). Both take `--format text|json|markdown`.

| Rule | Severity | Meaning |
| --- | --- | --- |
| `no-success-response` | error | no 2xx response is documented |
| `no-request-example` | warn | a JSON request body has no example |
| `no-response-schema` | warn | a 2xx response has content but no JSON schema |
| `no-error-responses` | warn | no 4xx or default response is documented |
| `unsupported-body` | warn | the request body type is not JSON or form-urlencoded, so no tests are made |
| `no-servers`, `no-operation-id`, `no-tags` | info | harder to find a base URL, to name tests, to group tests |
| `no-param-example` | info | a required parameter has no example, default or enum |
| `no-required-fields` | info | the body schema lists no required fields, so no missing-field tests exist |
| `no-response-body`, `no-response-example`, `no-error-schema` | info | a 200 or 201 without a body, a 2xx JSON response without an example, a 4xx without a body schema |
| `unprotected-write`, `auth-without-401` | info | a write operation with no security, or protected operation with no 401 or 403 documented |

## Commands

```text
specprobe generate SPEC -o DIR [--seed N] [--client requests|httpx] [--base-url URL]
                        [--no-auth-checks] [--destructive DELETE,PUT,PATCH] [--force]
specprobe lint SPEC [--format text|json|markdown] [--fail-on error|warn|info|never]
specprobe coverage SPEC [--format text|json|markdown]
specprobe demo-server [--host H] [--port P] [--buggy]
specprobe sample [-o FILE]
```

`generate` refuses to write into a directory that is not empty unless you pass `--force`, which overwrites the generated files and removes stale generated `test_*.py` files but leaves any other file alone. Exit status is 0 on success, 1 when `lint --fail-on` finds something and 2 for an unreadable or unsupported spec.

## Limits

- OpenAPI 3.0 and 3.1 only; Swagger 2.0 documents are rejected with a message. Only local `$ref` values (`#/...`) are resolved, and schema references must point into `#/components/schemas`.
- JSON and `application/x-www-form-urlencoded` request bodies are generated. Operations that only accept other types (such as `multipart/form-data`) are skipped and listed.
- Happy paths use the spec's example ids. Flows that depend on state, such as creating a record and then reading it back, are not generated; use examples that exist in your test environment.
- For `oneOf` and `anyOf` the first branch is used. `discriminator`, callbacks, webhooks and links are ignored.
- Negative cases are a starting point: they assume the API answers invalid input with a 4xx status. Where it answers a specific code, edit the assertion.
- The demo server is a teaching tool with in-memory data, not a production server.

## How the demo page stays honest

`docs/specprobe.js` is a port of the Python generator and runs in the browser together with a bundled copy of [js-yaml](https://github.com/nodeca/js-yaml) (MIT). The test suite runs both implementations on the sample and on specs that exercise 3.0 and 3.1 features and requires byte-for-byte identical files, reports and error messages. `docs/data.js` carries the helper templates and sample spec from the Python sources and a test fails when it is stale (`python scripts/build_samples.py` regenerates it).

## Development

```sh
pip install -e ".[test]"
ruff check src tests scripts && ruff format --check src tests scripts
python -m pytest --cov
```

The tests include an end-to-end run that generates a suite from the sample spec and runs it, with both HTTP libraries, against the correct and the buggy demo server. The demo-page tests need Node.js. CI runs everything on Python 3.9, 3.11 and 3.13, repeats the end-to-end run from the command line, and checks the built distribution.

## License

MIT. See [LICENSE](LICENSE). The bundled js-yaml is MIT licensed too; its license is in `docs/vendor/js-yaml.LICENSE`.
