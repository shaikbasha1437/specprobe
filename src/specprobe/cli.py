"""Command line interface."""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from .errors import SpecError
from .lint import count_by_severity, lint_document, render_markdown, render_text
from .render import generate, write_files
from .sample import sample_spec_text
from .specio import load_spec


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="specprobe",
        description="Generate a runnable pytest suite from an OpenAPI 3.0/3.1 spec, and lint the "
        "spec for gaps that make an API hard to test.",
    )
    parser.add_argument("--version", action="version", version=f"specprobe {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    g = sub.add_parser(
        "generate",
        help="write a pytest suite for the spec",
        description="Read an OpenAPI document (YAML or JSON, a file or an http(s) URL) and write "
        "a pytest suite: tests per tag, a conftest with base URL and auth from environment "
        "variables, and helper modules.",
    )
    g.add_argument("spec", help="path or URL of the OpenAPI document")
    g.add_argument(
        "-o",
        "--output",
        default="api_tests",
        metavar="DIR",
        help="directory to write (default api_tests)",
    )
    g.add_argument("--seed", type=int, default=0, help="seed for generated values (default 0)")
    g.add_argument(
        "--client",
        choices=["requests", "httpx"],
        default="requests",
        help="HTTP library the tests use",
    )
    g.add_argument("--base-url", metavar="URL", help="default base URL written into conftest.py")
    g.add_argument(
        "--no-auth-checks", action="store_true", help="do not generate the no-credentials checks"
    )
    g.add_argument(
        "--destructive", default="DELETE,PUT,PATCH", metavar="METHODS",
        help="comma-separated methods marked destructive and skipped unless asked for (default DELETE,PUT,PATCH; empty for none)",
    )  # fmt: skip
    g.add_argument("--force", action="store_true", help="write into a directory that is not empty")

    for name, text in (
        ("lint", "list spec gaps that hurt testability"),
        ("coverage", "summarize testability coverage"),
    ):
        p = sub.add_parser(name, help=text, description=text.capitalize() + ".")
        p.add_argument("spec", help="path or URL of the OpenAPI document")
        p.add_argument("--format", choices=["text", "json", "markdown"], default="text")
        if name == "lint":
            p.add_argument(
                "--fail-on", choices=["error", "warn", "info", "never"], default="never",
                help="exit with status 1 when a finding of this severity or worse exists (default never)",
            )  # fmt: skip

    d = sub.add_parser("demo-server", help="serve the sample Pet Shelter API for trying the tests")
    d.add_argument("--host", default="127.0.0.1")
    d.add_argument("--port", type=int, default=8080)
    d.add_argument("--buggy", action="store_true", help="serve a version with deliberate bugs")

    s = sub.add_parser("sample", help="print or write the sample OpenAPI spec")
    s.add_argument(
        "-o", "--output", metavar="FILE", help="write to FILE instead of standard output"
    )
    return parser


def _cmd_generate(args: argparse.Namespace) -> int:
    doc = load_spec(args.spec)
    methods = tuple(m.strip().upper() for m in args.destructive.split(",") if m.strip())
    result = generate(
        doc,
        seed=args.seed,
        client=args.client,
        base_url=args.base_url,
        auth_checks=not args.no_auth_checks,
        destructive=methods,
    )
    if result["counts"]["tests"] == 0:
        raise SpecError("the spec has no operations to test")
    written = write_files(result, args.output, args.force)
    c = result["counts"]
    print(f"Wrote {len(written)} files to {args.output}")
    print(
        f"{c['tests']} tests: {c['happy']} happy-path, {c['negative']} negative, {c['auth']} auth; "
        f"{c['destructive']} marked destructive"
    )
    for item in result["skipped"]:
        print(f"skipped {item['operation']}: {item['reason']}")
    print(f"Run: API_BASE_URL=<url> python -m pytest {args.output}")
    return 0


def _cmd_lint(args: argparse.Namespace, coverage_only: bool = False) -> int:
    doc = load_spec(args.spec)
    result = lint_document(doc)
    if coverage_only:
        result = {"findings": [], "coverage": result["coverage"]}
    if args.format == "json":
        counts = count_by_severity(result["findings"])
        print(json.dumps({**result, "counts": counts}, indent=2))
    elif args.format == "markdown":
        print(render_markdown(doc, result), end="")
    else:
        print(render_text(doc, result, coverage_only), end="")
    fail_on = getattr(args, "fail_on", "never")
    if fail_on != "never":
        order = ["info", "warn", "error"]
        if any(order.index(f["severity"]) >= order.index(fail_on) for f in result["findings"]):
            return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
            return _cmd_generate(args)
        if args.command == "lint":
            return _cmd_lint(args)
        if args.command == "coverage":
            return _cmd_lint(args, coverage_only=True)
        if args.command == "demo-server":
            from .demo_server import serve

            serve(args.host, args.port, args.buggy)
            return 0
        if args.command == "sample":
            text = sample_spec_text()
            if args.output:
                with open(args.output, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write(text)
                print(f"Wrote {args.output}")
            else:
                sys.stdout.write(text)
            return 0
    except SpecError as exc:
        print(f"specprobe: {exc}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        os._exit(0)
    return 0
