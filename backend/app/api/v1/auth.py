"""Authentication (FR-18, S4-MU-1): register, login, refresh.

Access tokens are sent as ``Authorization: Bearer <token>`` (EventSource:
``?access_token=``). See app/core/security.py for the token format.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, status

from app.api.deps import ERROR_RESPONSES, AppSettings, DbSession
from app.core.errors import ErrorResponse, UnauthorizedError
from app.core.ratelimit import auth_rate_limit
from app.core.security import create_token_pair, decode_token
from app.models import User
from app.schemas.auth import LoginRequest, RefreshRequest, RegisterRequest, TokenPair
from app.services.users import authenticate, register_user

router = APIRouter(prefix="/auth", tags=["auth"], dependencies=[Depends(auth_rate_limit)])

_AUTH_ERRORS: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse, "description": "Invalid credentials"},
    429: {"model": ErrorResponse, "description": "Too many attempts"},
    **ERROR_RESPONSES,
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
async def register(body: RegisterRequest, session: DbSession, settings: AppSettings) -> TokenPair:
    user = await register_user(session, body.email, body.password)
    return create_token_pair(user.id, settings)


@router.post("/login", response_model=TokenPair, summary="Log in", responses=_AUTH_ERRORS)
async def login(body: LoginRequest, session: DbSession, settings: AppSettings) -> TokenPair:
    user = await authenticate(session, body.email, body.password)
    if user is None:
        # Same message for unknown email and wrong password (no account enumeration).
        raise UnauthorizedError("Invalid email or password", code="INVALID_CREDENTIALS")
    return create_token_pair(user.id, settings)


@router.post(
    "/refresh", response_model=TokenPair, summary="Refresh the access token", responses=_AUTH_ERRORS
)
async def refresh(body: RefreshRequest, session: DbSession, settings: AppSettings) -> TokenPair:
    user_id = decode_token(body.refresh_token, "refresh", settings)
    if await session.get(User, user_id) is None:
        raise UnauthorizedError("Invalid token", code="INVALID_TOKEN")
    return create_token_pair(user_id, settings)
