"""A tiny API for trying specprobe: the Pet Shelter API, served with the standard library.

`specprobe demo-server` serves a correct implementation of data/petshelter.yaml.
`specprobe demo-server --buggy` serves the same API with deliberate bugs, so you can watch the
generated tests catch them. It keeps its data in memory and accepts one placeholder bearer token
(DEMO_API_TOKEN, default "demo-token"). It is a teaching tool, not a production server.
"""

from __future__ import annotations

import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

SPECIES = ["dog", "cat", "bird", "rabbit"]
BUGS = [
    "list total is sent as a string instead of an integer",
    "POST /pets accepts an age or species outside the documented range",
    "DELETE /pets/{petId} does not check the bearer token",
    "GET /pets/{petId} answers 200 with an empty object for an unknown id",
    "a non-numeric petId crashes the handler with a 500",
]


def seed_pets() -> dict[int, dict[str, Any]]:
    rows = [
        (1, "Biscuit", "dog", 3, True, ["friendly"]),
        (2, "Mochi", "cat", 5, True, []),
        (3, "Pepper", "bird", 1, False, ["loud"]),
        (4, "Clover", "rabbit", 2, True, ["shy", "soft"]),
        (5, "Scout", "dog", 7, True, ["calm"]),
    ]
    return {
        r[0]: {
            "id": r[0], "name": r[1], "species": r[2], "age": r[3], "vaccinated": r[4],
            "tags": r[5], "status": "available", "created_at": f"2026-01-0{r[0]}T09:00:00Z",
        }
        for r in rows
    }  # fmt: skip


class State:
    def __init__(self, buggy: bool, token: str) -> None:
        self.buggy = buggy
        self.token = token
        self.pets = seed_pets()
        self.next_id = 6
        self.adoptions: list[dict[str, Any]] = []
        self.lock = threading.Lock()


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_pet(body: Any, buggy: bool) -> str | None:
    if not isinstance(body, dict):
        return "the body must be a JSON object"
    for key in ("name", "species"):
        if key not in body:
            return f"{key} is required"
    if not isinstance(body["name"], str) or not 1 <= len(body["name"]) <= 50:
        return "name must be a string of 1 to 50 characters"
    if not buggy and body["species"] not in SPECIES:
        return f"species must be one of {', '.join(SPECIES)}"
    if buggy and not isinstance(body["species"], str):
        return "species must be a string"
    if "age" in body and (not _is_int(body["age"]) or (not buggy and not 0 <= body["age"] <= 30)):
        return "age must be an integer from 0 to 30"
    if "vaccinated" in body and not isinstance(body["vaccinated"], bool):
        return "vaccinated must be a boolean"
    tags = body.get("tags", [])
    if (
        not isinstance(tags, list)
        or len(tags) > 5
        or not all(isinstance(t, str) and len(t) <= 20 for t in tags)
    ):
        return "tags must be a list of up to 5 strings of up to 20 characters"
    return None


def make_handler(state: State) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "specprobe-demo"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            if os.environ.get("DEMO_API_LOG") == "1":
                super().log_message(format, *args)

        def send_json(self, status: int, payload: Any = None) -> None:
            data = b"" if payload is None else json.dumps(payload).encode()
            self.send_response(status)
            if payload is not None:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def error(self, status: int, message: str) -> None:
            self.send_json(status, {"code": status, "message": message})

        def authorized(self) -> bool:
            return self.headers.get("Authorization") == "Bearer " + state.token

        def read_body(self) -> tuple[Any, str | None]:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            try:
                return json.loads(raw.decode("utf-8")), None
            except ValueError:
                return None, "the body is not valid JSON"

        def handle_any(self, method: str) -> None:
            parts = urlsplit(self.path)
            path = parts.path.rstrip("/") or "/"
            query = {k: v[-1] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
            with state.lock:
                self.route(method, path, query)

        def route(self, method: str, path: str, query: dict[str, str]) -> None:
            if path == "/health" and method == "GET":
                return self.send_json(200, {"status": "ok"})
            if path == "/pets" and method == "GET":
                return self.list_pets(query)
            if path == "/pets" and method == "POST":
                if not self.authorized():
                    return self.error(401, "missing or invalid bearer token")
                body, problem = self.read_body()
                problem = problem or validate_pet(body, state.buggy)
                if problem:
                    return self.error(400, problem)
                pet = {
                    "id": state.next_id, "name": body["name"], "species": body["species"],
                    "age": body.get("age", 0), "vaccinated": body.get("vaccinated", False),
                    "tags": body.get("tags", []), "status": "available",
                    "created_at": "2026-12-01T09:00:00Z",
                }  # fmt: skip
                state.pets[state.next_id] = pet
                state.next_id += 1
                return self.send_json(201, pet)
            m = re.match(r"^/pets/([^/]+)(/adoptions)?$", path)
            if not m:
                return self.error(404, "no such route")
            raw_id, adoptions = m.group(1), m.group(2)
            if not re.fullmatch(r"[0-9]+", raw_id):
                if state.buggy:
                    return self.error(500, "internal error")
                return self.error(400, "petId must be a positive integer")
            pet_id = int(raw_id)
            if pet_id < 1:
                return self.error(400, "petId must be a positive integer")
            if adoptions:
                return self.adopt(method, pet_id)
            return self.one_pet(method, pet_id)

        def list_pets(self, query: dict[str, str]) -> None:
            limit = 20
            if "limit" in query:
                if not re.fullmatch(r"[0-9]+", query["limit"]) or not (
                    state.buggy or 1 <= int(query["limit"]) <= 100
                ):
                    return self.error(400, "limit must be an integer from 1 to 100")
                limit = int(query["limit"])
            species = query.get("species")
            if species is not None and species not in SPECIES:
                return self.error(400, f"species must be one of {', '.join(SPECIES)}")
            rows = [p for p in state.pets.values() if species in (None, p["species"])]
            total: Any = str(len(rows)) if state.buggy else len(rows)
            return self.send_json(200, {"items": rows[:limit], "total": total})

        def one_pet(self, method: str, pet_id: int) -> None:
            if method == "GET":
                pet = state.pets.get(pet_id)
                if pet is None:
                    if state.buggy:
                        return self.send_json(200, {})
                    return self.error(404, "no such pet")
                return self.send_json(200, pet)
            if method == "DELETE" and not (state.buggy or self.authorized()):
                return self.error(401, "missing or invalid bearer token")
            if method in ("PUT", "DELETE"):
                if method == "PUT" and not self.authorized():
                    return self.error(401, "missing or invalid bearer token")
                if method == "PUT":
                    body, problem = self.read_body()
                    problem = problem or validate_pet(body, state.buggy)
                    if problem:
                        return self.error(400, problem)
                if pet_id not in state.pets:
                    return self.error(404, "no such pet")
                if method == "DELETE":
                    del state.pets[pet_id]
                    return self.send_json(204)
                pet = state.pets[pet_id]
                pet.update(
                    {
                        k: body[k]
                        for k in ("name", "species", "age", "vaccinated", "tags")
                        if k in body
                    }
                )
                return self.send_json(200, pet)
            return self.error(405, "method not allowed")

        def adopt(self, method: str, pet_id: int) -> None:
            if method != "POST":
                return self.error(405, "method not allowed")
            if not self.authorized():
                return self.error(401, "missing or invalid bearer token")
            body, problem = self.read_body()
            if not problem:
                if not isinstance(body, dict):
                    problem = "the body must be a JSON object"
                elif (
                    not isinstance(body.get("adopter_name"), str)
                    or not 2 <= len(body["adopter_name"]) <= 80
                ):
                    problem = "adopter_name must be a string of 2 to 80 characters"
                elif (
                    not isinstance(body.get("adopter_email"), str)
                    or "@" not in body["adopter_email"]
                ):
                    problem = "adopter_email must be an email address"
            if problem:
                return self.error(400, problem)
            if pet_id not in state.pets:
                return self.error(404, "no such pet")
            state.pets[pet_id]["status"] = "adopted"
            record = {
                "id": len(state.adoptions) + 1,
                "pet_id": pet_id,
                "adopter_name": body["adopter_name"],
            }
            state.adoptions.append(record)
            return self.send_json(201, record)

        def do_GET(self) -> None:
            self.handle_any("GET")

        def do_POST(self) -> None:
            self.handle_any("POST")

        def do_PUT(self) -> None:
            self.handle_any("PUT")

        def do_DELETE(self) -> None:
            self.handle_any("DELETE")

        def do_PATCH(self) -> None:
            self.handle_any("PATCH")

    return Handler


def make_server(
    host: str = "127.0.0.1", port: int = 8080, buggy: bool = False
) -> ThreadingHTTPServer:
    state = State(buggy, os.environ.get("DEMO_API_TOKEN", "demo-token"))
    return ThreadingHTTPServer((host, port), make_handler(state))


def serve(host: str, port: int, buggy: bool) -> None:
    server = make_server(host, port, buggy)
    mode = "with deliberate bugs" if buggy else "correct implementation"
    print(f"Pet Shelter demo API ({mode}) on http://{host}:{server.server_address[1]}")
    print("Bearer token placeholder: DEMO_API_TOKEN (default demo-token). Press Ctrl+C to stop.")
    if buggy:
        print("Bugs: " + "; ".join(BUGS))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()
