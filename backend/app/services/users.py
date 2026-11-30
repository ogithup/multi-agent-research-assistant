from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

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
