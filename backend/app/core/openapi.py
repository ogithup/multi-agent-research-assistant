"""OpenAPI document generation.

The committed ``docs/api/openapi.json`` is the frozen v1 contract (S1-MU-2).
Regenerate it after any API change and commit the result::

    cd backend && uv run python -m app.core.openapi            # writes ../docs/api/openapi.json
    cd backend && uv run python -m app.core.openapi --check    # CI: fail if out of date

The frontend generates its types from that file (``make gen-api``).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from app.schemas.events import SSE_EVENT_MODELS

DEFAULT_OUTPUT = Path(__file__).resolve().parents[3] / "docs" / "api" / "openapi.json"


def build_openapi(app: FastAPI) -> dict[str, Any]:
    """Build the schema and add the SSE event payloads to ``components.schemas``."""
    if app.openapi_schema:
        return app.openapi_schema

    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=(
            "MARA — Multi-Agent Research Assistant API v1. "
            "Errors always use the ErrorResponse envelope. "
            "SSE payload schemas are listed under components.schemas (*Event) "
            "and mapped by event name in x-sse-events."
        ),
        routes=app.routes,
    )
    components = schema.setdefault("components", {}).setdefault("schemas", {})
    sse_map: dict[str, str] = {}
    for event_name, model in SSE_EVENT_MODELS.items():
        model_schema = model.model_json_schema(ref_template="#/components/schemas/{model}")
        for def_name, def_schema in model_schema.pop("$defs", {}).items():
            components.setdefault(def_name, def_schema)
        components[model.__name__] = model_schema
        sse_map[event_name] = f"#/components/schemas/{model.__name__}"
    schema["x-sse-events"] = sse_map
    _defaults_to_extension(components)

    app.openapi_schema = schema
    return schema


def _defaults_to_extension(node: Any) -> None:
    """Move ``default`` of *non-required* properties to ``x-default``.

    openapi-typescript (``make gen-api``) treats any property that has a ``default``
    as non-optional, which would force the frontend to send/mock every defaulted
    field (``depth``, ``lang``, ``partial``...). Keeping the value under
    ``x-default`` documents it without changing the generated TypeScript types:
    "not in required" stays optional (``field?:``).
    """
    if isinstance(node, dict):
        properties = node.get("properties")
        if isinstance(properties, dict):
            required = set(node.get("required", []))
            for name, prop in properties.items():
                if name not in required and isinstance(prop, dict) and "default" in prop:
                    prop["x-default"] = prop.pop("default")
        for value in node.values():
            _defaults_to_extension(value)
    elif isinstance(node, list):
        for value in node:
            _defaults_to_extension(value)


def install(app: FastAPI) -> None:
    app.openapi = lambda: build_openapi(app)  # type: ignore[method-assign]


def render(app: FastAPI) -> str:
    return json.dumps(build_openapi(app), indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--check", action="store_true", help="exit 1 if the file is stale")
    args = parser.parse_args(argv)

    from app.main import create_app

    content = render(create_app())
    if args.check:
        current = args.out.read_text(encoding="utf-8") if args.out.exists() else ""
        if current != content:
            print(f"{args.out} is out of date; run: python -m app.core.openapi", file=sys.stderr)
            return 1
        return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(content, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
