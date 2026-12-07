"""The browser demo must produce exactly what the Python package produces."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys

import pytest

from conftest import FIXTURES, ROOT, SAMPLE
from specprobe.errors import SpecError
from specprobe.lint import lint_document, render_markdown, render_text
from specprobe.render import generate
from specprobe.rng import Rng, fnv1a
from specprobe.specio import load_spec, parse_text

DOCS = ROOT / "docs"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

SPECS = [SAMPLE, FIXTURES / "orders31.yaml", FIXTURES / "legacy30.json", FIXTURES / "minimal.yaml"]
OPTION_SETS = [
    ({}, {}),
    ({"seed": 7}, {"seed": 7}),
    ({"client": "httpx", "authChecks": False}, {"client": "httpx", "auth_checks": False}),
    (
        {"destructive": ["POST"], "baseUrl": "http://127.0.0.1:5000"},
        {"destructive": ("POST",), "base_url": "http://127.0.0.1:5000"},
    ),
    ({"seed": 123456, "destructive": []}, {"seed": 123456, "destructive": ()}),
]


def run_node(job: dict, tmp_path):
    path = tmp_path / "job.json"
    path.write_text(json.dumps(job))
    proc = subprocess.run(
        [NODE, str(ROOT / "tests" / "parity_driver.js"), str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def test_data_js_matches_the_python_sources():
    spec = importlib.util.spec_from_file_location(
        "build_samples", ROOT / "scripts" / "build_samples.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["build_samples"] = module
    spec.loader.exec_module(module)
    assert (DOCS / "data.js").read_text(encoding="utf-8") == module.render(), (
        "docs/data.js is stale; run python scripts/build_samples.py"
    )


@needs_node
def test_generated_files_and_reports_are_identical(tmp_path):
    runs = [{"file": str(spec), "opts": js} for spec in SPECS for js, _ in OPTION_SETS]
    got = run_node({"runs": runs}, tmp_path)["runs"]
    index = 0
    for spec in SPECS:
        doc = load_spec(str(spec))
        report = lint_document(doc)
        for _, py_opts in OPTION_SETS:
            js = got[index]
            index += 1
            py = generate(doc, **py_opts)
            assert js["files"] == py["files"], spec.name
            assert js["counts"] == py["counts"] and js["skipped"] == py["skipped"]
            assert js["lint"] == json.loads(json.dumps(report))
            assert js["text"] == render_text(doc, report)
            assert js["coverage_text"] == render_text(doc, report, coverage_only=True)
            assert js["markdown"] == render_markdown(doc, report)


@needs_node
def test_the_sample_in_the_page_is_the_python_sample(tmp_path):
    out = run_node({"runs": [{"file": str(SAMPLE)}]}, tmp_path)
    assert out["runs"][0]["counts"]["tests"] == 53
    script = "const S = require(process.argv[1]); process.stdout.write(S.sampleText);"
    text = subprocess.run(
        [NODE, "-e", script, str(DOCS / "specprobe.js")], capture_output=True, text=True, check=True
    ).stdout
    assert text == SAMPLE.read_text(encoding="utf-8")


@needs_node
def test_random_numbers_agree(tmp_path):
    seeds = ["0|GET|/pets", "7|POST|/orders/{id}", "", "abc", "é|ü", "x" * 300]
    got = run_node({"rng": seeds}, tmp_path)["rng"]
    for seed, entry in zip(seeds, got):
        r = Rng(seed)
        assert entry["hash"] == fnv1a(seed)
        assert entry["values"] == [r.u32(), r.u32(), r.u32(), r.between(-5, 5), r.below(7)]


PARSE_CASES = [
    "a: 1\nb: [x, y]\nc: {d: null}\n",
    '{"json": [1, 2.5, "x", true, null]}',
    "when: 2026-01-02\nflag: yes\nother: no\nhex: 0x10\nnum: 1.50\nneg: -3\nbool: false\nn: ~\n",
    "- a\n- b: 1\n  c: two\n",
    "text: |\n  line one\n  line two\nfolded: >\n  a\n  b\n",
    "anchors: &a {x: 1}\nuse: *a\n",
    "quoted: 'it''s'\ndq: \"a\\tb\"\nempty:\n",
    "a: [unclosed",
    "\ufeffkey: value",
]


@needs_node
def test_yaml_and_json_parsing_agree(tmp_path):
    got = run_node({"parse": PARSE_CASES}, tmp_path)["parse"]
    for text, entry in zip(PARSE_CASES, got):
        try:
            expected = {"ok": json.loads(json.dumps(parse_text(text)))}
        except SpecError:
            expected = {"error": True}
        assert entry == expected, text


BAD_SPECS = {
    "swagger.json": '{"swagger": "2.0", "paths": {}}',
    "version.yaml": "openapi: 4.0.0\npaths: {}\n",
    "nopaths.yaml": "openapi: 3.0.0\n",
    "list.yaml": "- a\n- b\n",
    "extref.yaml": (FIXTURES / "externalref.yaml").read_text(),
    "loop.yaml": (
        "openapi: 3.0.0\ninfo: {title: t, version: '1'}\npaths:\n  /x:\n    post:\n      requestBody:\n"
        "        content:\n          application/json:\n            schema: {$ref: '#/components/schemas/L'}\n"
        "      responses: {}\ncomponents:\n  schemas:\n    L:\n      type: object\n      required: [me]\n"
        "      properties:\n        me: {$ref: '#/components/schemas/L'}\n"
    ),
}


@needs_node
def test_errors_are_reported_with_the_same_messages(tmp_path):
    runs = []
    for name, text in BAD_SPECS.items():
        path = tmp_path / name
        path.write_text(text)
        runs.append({"file": str(path)})
    got = run_node({"runs": runs}, tmp_path)["runs"]
    for (name, text), entry in zip(BAD_SPECS.items(), got):
        with pytest.raises(SpecError) as exc:
            generate(load_spec(str(tmp_path / name)))
        assert entry["error"] == str(exc.value), name


def test_demo_page_has_required_files_and_says_it_runs_locally():
    for name in [
        "index.html",
        "demo.js",
        "specprobe.js",
        "data.js",
        "styles.css",
        "vendor/js-yaml.min.js",
        "vendor/js-yaml.LICENSE",
    ]:
        assert (DOCS / name).is_file(), name
    html = (DOCS / "index.html").read_text(encoding="utf-8")
    for name in ["vendor/js-yaml.min.js", "data.js", "specprobe.js", "demo.js"]:
        assert f'src="{name}"' in html
    assert "never uploaded" in html and "All processing happens in this page" in html
    for name in ["demo.js", "specprobe.js"]:
        source = (DOCS / name).read_text(encoding="utf-8")
        assert (
            "fetch(" not in source and "XMLHttpRequest" not in source and "sendBeacon" not in source
        )
    assert "https://" not in (DOCS / "demo.js").read_text(encoding="utf-8")
