from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError
from app.core.security import hash_password, needs_rehash, verify_password
from app.models import User


async def get_or_create_user(session: AsyncSession, email: str) -> User:
    """Return the user with ``email``, creating it if needed (race-safe)."""
    email = email.strip().lower()
    user = await session.scalar(select(User).where(User.email == email))
    if user is not None:
        return user
    user = User(email=email)
    session.add(user)
    try:
        await session.flush()
    except IntegrityError:
        # Another request created it concurrently. This runs before any other
        # write in the request, so rolling back the session loses nothing.
        await session.rollback()
        existing = await session.scalar(select(User).where(User.email == email))
        if existing is None:
            raise
        return existing
    return user


async def register_user(session: AsyncSession, email: str, password: str) -> User:
    """FR-18: new account. ConflictError when the email is taken."""
    email = email.strip().lower()
    if await session.scalar(select(User.id).where(User.email == email)) is not None:
        raise ConflictError("Email already registered", code="EMAIL_TAKEN")
    user = User(email=email, password_hash=hash_password(password))
    session.add(user)
    try:
        await session.flush()
    except IntegrityError:  # registered concurrently
        await session.rollback()
        raise ConflictError("Email already registered", code="EMAIL_TAKEN") from None
    return user


async def authenticate(session: AsyncSession, email: str, password: str) -> User | None:
    """The user if the password matches; None otherwise (same answer for unknown emails)."""
    user = await session.scalar(select(User).where(User.email == email.strip().lower()))
    if not verify_password(user.password_hash if user else None, password):
        return None
    assert user is not None and user.password_hash is not None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    return user
