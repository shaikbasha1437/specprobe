from __future__ import annotations

import json

import pytest

from conftest import FIXTURES, SAMPLE
from specprobe import __version__
from specprobe.cli import main


def run(capsys, *argv):
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_generate_writes_a_suite(capsys, tmp_path):
    out = tmp_path / "suite"
    code, stdout, _ = run(capsys, "generate", str(SAMPLE), "-o", str(out), "--seed", "3")
    assert code == 0
    assert (
        "Wrote 6 files" in stdout
        and "53 tests: 7 happy-path, 42 negative, 4 auth; 20 marked destructive" in stdout
    )
    assert (out / "test_pets.py").is_file() and "seed 3" in (out / "test_pets.py").read_text()
    code, _, err = run(capsys, "generate", str(SAMPLE), "-o", str(out))
    assert code == 2 and "not empty" in err
    assert run(capsys, "generate", str(SAMPLE), "-o", str(out), "--force")[0] == 0


def test_generate_options(capsys, tmp_path):
    out = tmp_path / "s"
    code, stdout, _ = run(
        capsys, "generate", str(SAMPLE), "-o", str(out), "--client", "httpx", "--no-auth-checks",
        "--destructive", "delete", "--base-url", "http://127.0.0.1:9",
    )  # fmt: skip
    assert code == 0 and "0 auth" in stdout
    assert "import httpx" in (out / "apicheck.py").read_text()
    assert '"http://127.0.0.1:9"' in (out / "conftest.py").read_text()


def test_generate_reports_skipped_operations_and_empty_specs(capsys, tmp_path):
    code, stdout, _ = run(
        capsys, "generate", str(FIXTURES / "orders31.yaml"), "-o", str(tmp_path / "o")
    )
    assert code == 0 and "skipped POST /upload: request body type multipart/form-data" in stdout
    empty = tmp_path / "empty.yaml"
    empty.write_text("openapi: 3.0.0\ninfo: {title: t, version: '1'}\npaths: {}\n")
    code, _, err = run(capsys, "generate", str(empty), "-o", str(tmp_path / "e"))
    assert code == 2 and "no operations" in err


def test_errors_exit_with_status_2(capsys, tmp_path):
    assert run(capsys, "generate", str(tmp_path / "missing.yaml"))[0] == 2
    code, _, err = run(capsys, "lint", str(FIXTURES / "minimal.yaml") + ".nope")
    assert code == 2 and err.startswith("specprobe:")
    code, _, err = run(
        capsys, "generate", str(FIXTURES / "externalref.yaml"), "-o", str(tmp_path / "x")
    )
    assert code == 2 and "only local $ref" in err


def test_lint_formats_and_threshold(capsys):
    code, stdout, _ = run(capsys, "lint", str(SAMPLE))
    assert code == 0 and "WARN  no-request-example" in stdout
    code, stdout, _ = run(capsys, "lint", str(SAMPLE), "--format", "json")
    data = json.loads(stdout)
    assert code == 0 and data["counts"] == {"error": 0, "warn": 3, "info": 11}
    code, stdout, _ = run(capsys, "lint", str(SAMPLE), "--format", "markdown")
    assert stdout.startswith("## Spec gaps")
    assert run(capsys, "lint", str(SAMPLE), "--fail-on", "warn")[0] == 1
    assert run(capsys, "lint", str(SAMPLE), "--fail-on", "info")[0] == 1
    assert run(capsys, "lint", str(SAMPLE), "--fail-on", "error")[0] == 0


def test_coverage_command(capsys):
    code, stdout, _ = run(capsys, "coverage", str(SAMPLE))
    assert (
        code == 0 and "WARN" not in stdout and "request bodies with an example: 1/3 (33%)" in stdout
    )
    data = json.loads(run(capsys, "coverage", str(SAMPLE), "--format", "json")[1])
    assert data["findings"] == [] and data["coverage"]["operations"] == 7


def test_sample_command(capsys, tmp_path):
    code, stdout, _ = run(capsys, "sample")
    assert code == 0 and stdout == SAMPLE.read_text(encoding="utf-8")
    target = tmp_path / "petshelter.yaml"
    assert run(capsys, "sample", "-o", str(target))[0] == 0
    assert target.read_text(encoding="utf-8") == stdout


def test_demo_server_command_serves_until_interrupted(monkeypatch, capsys):
    seen = {}

    def fake_serve(host, port, buggy):
        seen.update(host=host, port=port, buggy=buggy)

    monkeypatch.setattr("specprobe.demo_server.serve", fake_serve)
    assert main(["demo-server", "--port", "1234", "--buggy"]) == 0
    assert seen == {"host": "127.0.0.1", "port": 1234, "buggy": True}


def test_module_entry_point(tmp_path):
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, "-m", "specprobe", "--version"], capture_output=True, text=True
    )
    assert proc.returncode == 0 and __version__ in proc.stdout
