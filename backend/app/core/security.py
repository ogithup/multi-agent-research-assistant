"""Passwords and tokens (S4-MU-1, FR-18, NFR-10).

* Passwords: argon2id (argon2-cffi defaults, OWASP recommended). Hashes are upgraded
  on login when the parameters change.
* Tokens: short-lived access JWT + longer-lived refresh JWT, both HS256 with
  ``JWT_SECRET``. The ``typ`` claim keeps one from being used as the other.
  Tokens are stateless; deleting the user (DELETE /me) invalidates them because
  the user no longer exists.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import Settings
from app.core.errors import UnauthorizedError
from app.schemas.auth import TokenPair

TokenType = Literal["access", "refresh"]

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """False for a wrong password, a malformed hash or a user without a password."""
    if not password_hash:
        # Spend the same time as a real check so missing users are not detectable by timing.
        _hasher.hash(password)
        return False
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def create_token(
    user_id: uuid.UUID, kind: TokenType, settings: Settings, *, now: datetime | None = None
) -> str:
    now = now or datetime.now(UTC)
    lifetime = (
        timedelta(minutes=settings.ACCESS_TOKEN_MINUTES)
        if kind == "access"
        else timedelta(days=settings.REFRESH_TOKEN_DAYS)
    )
    claims = {
        "sub": str(user_id),
        "typ": kind,
        "iat": int(now.timestamp()),
        "exp": int((now + lifetime).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(claims, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def create_token_pair(user_id: uuid.UUID, settings: Settings) -> TokenPair:
    return TokenPair(
        access_token=create_token(user_id, "access", settings),
        refresh_token=create_token(user_id, "refresh", settings),
        expires_in=settings.ACCESS_TOKEN_MINUTES * 60,
    )


def decode_token(token: str, kind: TokenType, settings: Settings) -> uuid.UUID:
    """User id from a valid token of ``kind``; UnauthorizedError otherwise."""
    try:
        claims = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],  # never trust the token's own "alg"
            options={"require": ["sub", "typ", "exp", "iat"]},
        )
    except jwt.ExpiredSignatureError:
        raise UnauthorizedError("Token expired", code="TOKEN_EXPIRED") from None
    except jwt.InvalidTokenError:
        raise UnauthorizedError("Invalid token", code="INVALID_TOKEN") from None
    if claims.get("typ") != kind:
        raise UnauthorizedError("Wrong token type", code="INVALID_TOKEN")
    try:
        return uuid.UUID(str(claims["sub"]))
    except ValueError:
        raise UnauthorizedError("Invalid token", code="INVALID_TOKEN") from None
