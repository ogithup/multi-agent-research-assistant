from __future__ import annotations

from typing import Annotated

from pydantic import Field

from app.schemas.common import APIModel

# Deliberately simple check; avoids the email-validator dependency.
Email = Annotated[
    str, Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", examples=["dev@mara.local"])
]


class RegisterRequest(APIModel):
    email: Email
    # OWASP ASVS L1 2.1.1/2.1.2: at least 12 characters, long passphrases allowed.
    password: str = Field(min_length=12, max_length=128)


class LoginRequest(APIModel):
    email: Email
    password: str


class RefreshRequest(APIModel):
    refresh_token: str


class TokenPair(APIModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # noqa: S105 (OAuth2 token type, not a secret)
    expires_in: int = Field(description="Access token lifetime in seconds")
