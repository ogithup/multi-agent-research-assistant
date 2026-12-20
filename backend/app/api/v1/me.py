"""The signed-in account: GET /me, DELETE /me (KVKK erasure, NFR-13, S4-MU-3)."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, Request, status

from app.api.deps import (
    ERROR_RESPONSES,
    UNAUTHORIZED_RESPONSE,
    CurrentUser,
    DbSession,
    get_export_storage,
    get_storage,
)
from app.core.errors import UnauthorizedError
from app.schemas.account import MeRead
from app.services import account_service
from app.services.storage import ObjectStorage

router = APIRouter(prefix="/me", tags=["account"])


@router.get(
    "",
    response_model=MeRead,
    summary="The current account",
    responses={**UNAUTHORIZED_RESPONSE},
)
async def get_me(user: CurrentUser) -> MeRead:
    return MeRead.model_validate(user)


@router.delete(
    "",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete the account and all its data — KVKK / NFR-13",
    description=(
        "Deletes the user, every research job, report, upload and export immediately. "
        "Requires a real access token: the developer account used when AUTH_REQUIRED "
        "is off can not be deleted without one."
    ),
    responses={**UNAUTHORIZED_RESPONSE, **ERROR_RESPONSES},
)
async def delete_me(request: Request, session: DbSession, user: CurrentUser) -> None:
    if not request.headers.get("authorization", "").lower().startswith("bearer "):
        raise UnauthorizedError("Deleting an account needs an access token")
    plan = await account_service.delete_account(session, user)
    await session.commit()  # rows are gone before any file is touched
    await account_service.purge_objects(
        plan, _storage_or_none(request, get_storage), _storage_or_none(request, get_export_storage)
    )


def _storage_or_none(
    request: Request, factory: Callable[[Request], ObjectStorage]
) -> ObjectStorage | None:
    try:
        return factory(request)
    except Exception:  # storage not configured: nothing was stored there either
        return None
