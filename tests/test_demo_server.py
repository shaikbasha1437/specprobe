from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest

from specprobe.demo_server import BUGS, make_server, validate_pet

TOKEN = {"Authorization": "Bearer demo-token"}


@pytest.fixture
def server():
    started = []

    def start(buggy=False):
        srv = make_server("127.0.0.1", 0, buggy)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        started.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}"

    yield start
    for srv in started:
        srv.shutdown()
        srv.server_close()


def call(base, method, path, body=None, headers=None, raw=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            text = resp.read().decode()
            return resp.status, json.loads(text) if text else None
    except urllib.error.HTTPError as err:
        text = err.read().decode()
        return err.code, json.loads(text) if text else None


def test_health_and_list(server):
    base = server()
    assert call(base, "GET", "/health") == (200, {"status": "ok"})
    status, body = call(base, "GET", "/pets?limit=2")
    assert status == 200 and len(body["items"]) == 2 and body["total"] == 5
    assert call(base, "GET", "/pets?species=cat")[1]["total"] == 1
    for bad in ["limit=0", "limit=101", "limit=abc", "species=fish"]:
        assert call(base, "GET", "/pets?" + bad)[0] == 400


def test_crud_and_authentication(server):
    base = server()
    body = {"name": "Rex", "species": "dog", "age": 2, "tags": ["a"]}
    assert call(base, "POST", "/pets", body)[0] == 401
    status, pet = call(base, "POST", "/pets", body, TOKEN)
    assert status == 201 and pet["id"] == 6 and pet["status"] == "available"
    assert call(base, "GET", "/pets/6")[1]["name"] == "Rex"
    assert call(base, "PUT", "/pets/6", {**body, "name": "Max"}, TOKEN)[1]["name"] == "Max"
    assert call(base, "PUT", "/pets/6", body)[0] == 401
    assert call(base, "DELETE", "/pets/6")[0] == 401
    assert call(base, "DELETE", "/pets/6", headers=TOKEN)[0] == 204
    assert call(base, "GET", "/pets/6")[0] == 404
    assert call(base, "DELETE", "/pets/6", headers=TOKEN)[0] == 404
    assert call(base, "PUT", "/pets/99", body, TOKEN)[0] == 404


def test_validation(server):
    base = server()
    good = {"name": "Rex", "species": "dog"}
    for bad in [
        {"species": "dog"}, {"name": "Rex"}, {"name": "", "species": "dog"}, {"name": 5, "species": "dog"},
        {**good, "species": "fish"}, {**good, "age": 31}, {**good, "age": -1}, {**good, "age": "3"},
        {**good, "vaccinated": "yes"}, {**good, "tags": "x"}, {**good, "tags": ["x"] * 6}, [1],
    ]:  # fmt: skip
        assert call(base, "POST", "/pets", bad, TOKEN)[0] == 400, bad
    assert call(base, "POST", "/pets", raw=b"{not json", headers=TOKEN)[0] == 400


def test_adoptions(server):
    base = server()
    ok = {"adopter_name": "Sam", "adopter_email": "sam@example.com"}
    assert call(base, "POST", "/pets/4/adoptions", ok)[0] == 401
    status, record = call(base, "POST", "/pets/4/adoptions", ok, TOKEN)
    assert status == 201 and record == {"id": 1, "pet_id": 4, "adopter_name": "Sam"}
    assert call(base, "GET", "/pets/4")[1]["status"] == "adopted"
    assert call(base, "POST", "/pets/99/adoptions", ok, TOKEN)[0] == 404
    for bad in [
        {},
        {"adopter_name": "S", "adopter_email": "x@y"},
        {"adopter_name": "Sam", "adopter_email": "nope"},
        [1],
    ]:
        assert call(base, "POST", "/pets/4/adoptions", bad, TOKEN)[0] == 400
    assert call(base, "GET", "/pets/4/adoptions")[0] == 405


def test_routing_errors(server):
    base = server()
    assert call(base, "GET", "/nope")[0] == 404
    assert call(base, "GET", "/pets/abc")[0] == 400
    assert call(base, "GET", "/pets/0")[0] == 400
    assert call(base, "PATCH", "/pets/1", {}, TOKEN)[0] == 405


def test_the_buggy_server_has_each_documented_bug(server):
    base = server(buggy=True)
    assert len(BUGS) == 5
    assert call(base, "GET", "/pets")[1]["total"] == "5"  # a string instead of an integer
    assert (
        call(base, "POST", "/pets", {"name": "Rex", "species": "fish", "age": 99}, TOKEN)[0] == 201
    )
    assert call(base, "DELETE", "/pets/5")[0] == 204  # no bearer token needed
    assert call(base, "GET", "/pets/999") == (200, {})
    assert call(base, "GET", "/pets/abc")[0] == 500
    assert call(base, "GET", "/pets?limit=0")[0] == 200


def test_validate_pet_directly():
    assert validate_pet({"name": "a", "species": "dog"}, False) is None
    assert validate_pet({"name": "a", "species": 3}, True) == "species must be a string"
