"""Authentication (FR-18). Implemented in S4-MU-1; Sprints 1-3 use a fixed dev user."""

from __future__ import annotations

from fastapi import APIRouter, status

from app.api.deps import ERROR_RESPONSES, NOT_IMPLEMENTED_RESPONSE
from app.core.errors import ErrorResponse, NotImplementedYetError
from app.schemas.auth import LoginRequest, RefreshRequest, RegisterRequest, TokenPair

router = APIRouter(prefix="/auth", tags=["auth"])

_AUTH_ERRORS = {
    401: {"model": ErrorResponse, "description": "Invalid credentials"},
    **ERROR_RESPONSES,
    **NOT_IMPLEMENTED_RESPONSE,
}


@router.post(
    "/register",
    response_model=TokenPair,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account",
    responses={
        409: {"model": ErrorResponse, "description": "Email already registered"},
        **_AUTH_ERRORS,
    },
)
async def register(body: RegisterRequest) -> TokenPair:
    raise NotImplementedYetError("Ships in S4-MU-1")


@router.post("/login", response_model=TokenPair, summary="Log in", responses=_AUTH_ERRORS)
async def login(body: LoginRequest) -> TokenPair:
    raise NotImplementedYetError("Ships in S4-MU-1")


@router.post(
    "/refresh", response_model=TokenPair, summary="Refresh the access token", responses=_AUTH_ERRORS
)
async def refresh(body: RefreshRequest) -> TokenPair:
    raise NotImplementedYetError("Ships in S4-MU-1")
