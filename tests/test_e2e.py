"""Generate a suite from the sample spec and run it against the demo API (and its buggy twin)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading

import pytest

from conftest import SAMPLE
from specprobe.demo_server import make_server
from specprobe.render import generate, write_files
from specprobe.specio import load_spec


def run_suite(directory, base_url, *extra, token="demo-token"):
    env = {k: v for k, v in os.environ.items() if not k.startswith("API_")}
    env["API_BASE_URL"] = base_url
    if token:
        env["API_BEARER_TOKEN"] = token
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        str(directory),
        "-p",
        "no:cacheprovider",
        "-q",
        "--no-header",
        *extra,
    ]
    return subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(directory))


def summary(proc):
    last = proc.stdout.strip().splitlines()[-1]
    return {word: int(n) for n, word in re.findall(r"(\d+) (passed|failed|skipped|error)", last)}


@pytest.fixture(scope="module")
def suites(tmp_path_factory):
    doc = load_spec(str(SAMPLE))
    made = {}
    for client in ("requests", "httpx"):
        out = tmp_path_factory.mktemp(f"suite-{client}")
        write_files(generate(doc, client=client), str(out), force=False)
        made[client] = out
    return made


@pytest.fixture
def api():
    servers = []

    def start(buggy=False):
        srv = make_server("127.0.0.1", 0, buggy)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}"

    yield start
    for srv in servers:
        srv.shutdown()
        srv.server_close()


@pytest.mark.parametrize("client", ["requests", "httpx"])
def test_all_generated_tests_pass_against_the_correct_api(suites, api, client):
    proc = run_suite(suites[client], api(), "--run-destructive")
    assert proc.returncode == 0, proc.stdout[-3000:]
    assert summary(proc) == {"passed": 53}


def test_destructive_tests_are_skipped_by_default(suites, api):
    proc = run_suite(suites["requests"], api())
    assert proc.returncode == 0, proc.stdout[-3000:]
    assert summary(proc) == {"passed": 33, "skipped": 20}


def test_the_buggy_api_is_caught(suites, api):
    proc = run_suite(suites["requests"], api(buggy=True), "--run-destructive")
    assert proc.returncode == 1
    failed = set(re.findall(r"FAILED \S+::(\w+)", proc.stdout))
    assert {
        "test_list_pets_happy_path",                   # total is a string, so the response schema fails
        "test_create_pet_body_species_not_in_enum",    # an unknown species is accepted
        "test_create_pet_body_age_above_maximum",      # an age over 30 is accepted
        "test_delete_pet_requires_auth",               # DELETE ignores the token
        "test_get_pet_path_petid_unknown",             # an unknown id answers 200
        "test_get_pet_path_petid_wrong_type",          # a non-numeric id crashes the server
        "test_list_pets_query_limit_above_maximum",    # limit above 100 is accepted
    } <= failed  # fmt: skip
    counts = summary(proc)
    assert counts["failed"] == len(failed) and counts["passed"] + counts["failed"] == 53


def test_wrong_credentials_and_missing_credentials_are_reported_clearly(suites, api):
    proc = run_suite(suites["requests"], api(), token="wrong-token")
    out = proc.stdout
    assert proc.returncode == 1
    assert "status 401 is not documented (documented: 201)" in out
    assert set(re.findall(r"FAILED \S+::(\w+)", out)) == {
        "test_create_pet_happy_path",
        "test_adopt_pet_happy_path",
    }


def test_a_missing_base_url_is_a_usage_error(suites):
    env = {k: v for k, v in os.environ.items() if not k.startswith("API_")}
    out = suites["requests"]
    text = (out / "conftest.py").read_text()
    (out / "conftest.py").write_text(
        text.replace('DEFAULT_BASE_URL = "http://localhost:8080"', "DEFAULT_BASE_URL = None")
    )
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", str(out), "-p", "no:cacheprovider"],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(out),
    )
    (out / "conftest.py").write_text(text)
    assert proc.returncode == 4 and "set API_BASE_URL" in proc.stderr
