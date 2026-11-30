"""API v1 router with automatic discovery.

Every module in this package that exposes a module-level ``router``
(``fastapi.APIRouter``) is included automatically. Adding an endpoint file
therefore never touches ``main.py`` or this file, which avoids merge conflicts
between parallel PRs (Doküman 2, kural 4).
"""

from __future__ import annotations

import importlib
import pkgutil

from fastapi import APIRouter


def discover_routers(package: str = __name__) -> list[APIRouter]:
    """Import every submodule of ``package`` and collect their ``router`` objects.

    Modules are imported in alphabetical order so the OpenAPI document is stable.
    Modules whose name starts with ``_`` are skipped.
    """
    pkg = importlib.import_module(package)
    routers: list[APIRouter] = []
    for info in sorted(pkgutil.iter_modules(pkg.__path__), key=lambda m: m.name):
        if info.name.startswith("_") or info.ispkg:
            continue
        module = importlib.import_module(f"{package}.{info.name}")
        router = getattr(module, "router", None)
        if isinstance(router, APIRouter):
            routers.append(router)
    return routers


def build_api_router() -> APIRouter:
    api_router = APIRouter()
    for router in discover_routers():
        api_router.include_router(router)
    return api_router
