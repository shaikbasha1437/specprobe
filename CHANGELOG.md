# Changelog

## 0.1.1

Packaging and docs only.

- The PyPI description now shows `pip install spec2pytest`. The 0.1.0 files were uploaded before the README was updated, so the PyPI page for 0.1.0 showed only the git install line.
- No changes to generated output apart from the version stamp.

## 0.1.0

Published on PyPI as `spec2pytest`; the import package and the `specprobe` command are unchanged.

First release.

- `specprobe generate` reads an OpenAPI 3.0 or 3.1 document (YAML or JSON, a file or an http(s) URL), resolves local `$ref` values and writes a pytest suite: one test file per tag, a `conftest.py` with the base URL and credentials read from environment variables, and small helper modules.
- Tests per operation: a happy path built from examples or schema-generated payloads that checks the status and validates the JSON response against the spec; negative cases for missing required fields, wrong types, out-of-range and out-of-enum values, bad query parameters and invalid path ids; and an optional no-credentials check that expects 401 or 403.
- Deterministic output: the same spec and `--seed` always give the same files. DELETE, PUT and PATCH tests carry a `destructive` marker and are skipped unless `--run-destructive` is given.
- `requests` or `httpx` as the HTTP library in the generated tests.
- `specprobe lint` and `specprobe coverage` report spec gaps that hurt testability (no examples, missing response schemas, undocumented 4xx and more); `--fail-on` makes lint usable as a CI gate.
- `specprobe demo-server` serves the sample Pet Shelter API, with a `--buggy` variant that has five deliberate bugs, so the generated tests can be seen passing and failing.
- A static demo page that generates the files and the gap report entirely in the browser, checked against the Python implementation by the test suite.
