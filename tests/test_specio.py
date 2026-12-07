from __future__ import annotations

import http.server
import threading

import pytest

from conftest import FIXTURES, SAMPLE
from specprobe.errors import SpecError
from specprobe.specio import check_document, load_spec, load_spec_text, parse_text, read_source


def test_parses_yaml_and_json_to_the_same_data():
    yaml_text = "openapi: 3.0.3\ninfo: {title: T, version: '1'}\npaths: {}\n"
    json_text = '{"openapi": "3.0.3", "info": {"title": "T", "version": "1"}, "paths": {}}'
    assert parse_text(yaml_text) == parse_text(json_text)


def test_yaml_keeps_dates_and_yes_no_as_text():
    data = parse_text(
        "a: 2026-01-02\nb: yes\nc: no\nd: on\ne: true\nf: 0x10\ng: 1_000\nh: ~\ni: 1.50\n"
    )
    assert data == {"a": "2026-01-02", "b": "yes", "c": "no", "d": "on", "e": True, "f": 16,
                    "g": "1_000", "h": None, "i": 1.5}  # fmt: skip


def test_json_with_a_byte_order_mark_and_yaml_fallback_for_invalid_json():
    assert parse_text('\ufeff{"a": 1}') == {"a": 1}
    assert parse_text("{a: 1, b: [x, y]}") == {"a": 1, "b": ["x", "y"]}


def test_invalid_text_is_reported():
    with pytest.raises(SpecError, match="neither valid JSON nor valid YAML"):
        parse_text("a: [unclosed")


def test_loads_the_bundled_fixtures():
    for name in ["orders31.yaml", "legacy30.json", "minimal.yaml"]:
        assert load_spec(str(FIXTURES / name))["paths"]
    assert load_spec(str(SAMPLE))["info"]["title"] == "Pet Shelter API"


@pytest.mark.parametrize(
    "doc, message",
    [
        ([], "not an OpenAPI object"),
        ({"swagger": "2.0", "paths": {}}, "Swagger 2.0"),
        ({"paths": {}}, "unsupported or missing"),
        ({"openapi": "2.0", "paths": {}}, "unsupported or missing"),
        ({"openapi": "4.0.0", "paths": {}}, "unsupported or missing"),
        ({"openapi": 3.0, "paths": {}}, "unsupported or missing"),
        ({"openapi": "3.0.3"}, 'no "paths"'),
    ],
)
def test_check_document_rejects_unsupported_documents(doc, message):
    with pytest.raises(SpecError, match=message):
        check_document(doc)


def test_accepts_3_0_and_3_1():
    for version in ["3.0.0", "3.0.3", "3.1.0", "3.1"]:
        assert load_spec_text(f'{{"openapi": "{version}", "paths": {{}}}}')


def test_missing_file_and_bad_encoding(tmp_path):
    with pytest.raises(SpecError, match="could not read"):
        load_spec(str(tmp_path / "nope.yaml"))
    bad = tmp_path / "bad.yaml"
    bad.write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(SpecError, match="not UTF-8"):
        load_spec(str(bad))


def test_size_limit(tmp_path, monkeypatch):
    from specprobe import specio

    monkeypatch.setattr(specio, "MAX_BYTES", 10)
    big = tmp_path / "big.yaml"
    big.write_text("x" * 50)
    with pytest.raises(SpecError, match="larger than"):
        read_source(str(big))


def test_fetches_a_spec_from_a_url():
    body = SAMPLE.read_bytes()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/spec.yaml" else 404)
            self.end_headers()
            if self.path == "/spec.yaml":
                self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        assert load_spec(base + "/spec.yaml")["info"]["title"] == "Pet Shelter API"
        with pytest.raises(SpecError, match="could not fetch"):
            load_spec(base + "/missing.yaml")
    finally:
        server.shutdown()
        server.server_close()
