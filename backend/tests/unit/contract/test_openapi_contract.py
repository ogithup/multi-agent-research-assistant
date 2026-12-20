"""Guards the frozen OpenAPI v1 contract (docs/api/openapi.json).

If this fails after an intentional API change: regenerate with
``python -m app.core.openapi``, open a ``contract-change`` PR and get two approvals.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.core.config import Settings
from app.core.openapi import DEFAULT_OUTPUT, render
from app.main import create_app

# Doküman 1, §8.2 — every v1 endpoint must exist in the contract from Sprint 1 on.
EXPECTED_OPERATIONS = {
    ("post", "/api/v1/auth/register"),
    ("post", "/api/v1/auth/login"),
    ("post", "/api/v1/auth/refresh"),
    ("post", "/api/v1/research"),
    ("get", "/api/v1/research/{id}"),  # path param is "id": the frontend client uses it
    ("get", "/api/v1/research/{id}/events"),
    ("post", "/api/v1/research/{id}/plan/approve"),
    ("post", "/api/v1/research/{id}/cancel"),
    ("get", "/api/v1/reports"),
    ("get", "/api/v1/reports/{id}"),
    ("delete", "/api/v1/reports/{id}"),
    ("post", "/api/v1/reports/{id}/ask"),
    ("get", "/api/v1/reports/{id}/export"),
    ("get", "/api/v1/reports/{id}/trace"),
    ("post", "/api/v1/uploads"),
    ("get", "/api/v1/health"),
    ("get", "/api/v1/metrics"),
    ("get", "/api/v1/me"),  # S4-MU-3
    ("delete", "/api/v1/me"),  # S4-MU-3, KVKK erasure
}

SSE_EVENTS = {
    "agent_started",
    "source_found",
    "agent_finished",
    "critique",
    "report_delta",
    "completed",
    "failed",
}


@pytest.fixture
def schema(settings: Settings) -> dict[str, Any]:
    return create_app(settings).openapi()


def test_all_v1_operations_present(schema: dict[str, Any]) -> None:
    operations = {(method, path) for path, item in schema["paths"].items() for method in item}
    missing = EXPECTED_OPERATIONS - operations
    assert not missing, f"missing operations: {sorted(missing)}"


def test_sse_events_published(schema: dict[str, Any]) -> None:
    assert set(schema["x-sse-events"]) == SSE_EVENTS
    for ref in schema["x-sse-events"].values():
        assert ref.rsplit("/", 1)[-1] in schema["components"]["schemas"]


def test_error_envelope_documented(schema: dict[str, Any]) -> None:
    assert "ErrorResponse" in schema["components"]["schemas"]


def test_committed_contract_is_up_to_date() -> None:
    assert DEFAULT_OUTPUT.exists(), "run: python -m app.core.openapi"
    expected = render(create_app())
    assert DEFAULT_OUTPUT.read_text(encoding="utf-8") == expected, "run: python -m app.core.openapi"


def test_frontend_client_shapes(schema: dict[str, Any]) -> None:
    """Fields frontend/lib/api/client.ts + mocks/handlers.ts rely on must stay required/present."""

    def resolve(ref_or_schema: dict[str, Any]) -> dict[str, Any]:
        ref = ref_or_schema.get("$ref")
        if ref is None:
            return ref_or_schema
        resolved: dict[str, Any] = schema["components"]["schemas"][ref.rsplit("/", 1)[-1]]
        return resolved

    def response(path: str, method: str, code: str) -> dict[str, Any]:
        content = schema["paths"][path][method]["responses"][code]["content"]
        return resolve(content["application/json"]["schema"])

    body = resolve(
        schema["paths"]["/api/v1/research"]["post"]["requestBody"]["content"]["application/json"][
            "schema"
        ]
    )
    assert body["required"] == ["question"]
    assert {"question", "depth"} <= set(body["properties"])

    created = response("/api/v1/research", "post", "202")
    assert set(created["required"]) == {"job_id", "status"}

    status = response("/api/v1/research/{id}", "get", "200")
    assert set(status["required"]) == {"job_id", "status"}
    assert {"report_id", "cost_usd"} <= set(status["properties"])

    report = response("/api/v1/reports/{id}", "get", "200")
    assert set(report["required"]) == {"id", "question", "markdown", "sources"}
    source = resolve(report["properties"]["sources"]["items"])
    assert set(source["required"]) == {"n", "title", "url"}


def test_optional_fields_have_no_default(schema: dict[str, Any]) -> None:
    """openapi-typescript makes defaulted props non-optional; optional ones must not have it."""
    for name, component in schema["components"]["schemas"].items():
        required = set(component.get("required", []))
        for prop_name, prop in component.get("properties", {}).items():
            if prop_name not in required:
                assert "default" not in prop, f"{name}.{prop_name} has a default"
