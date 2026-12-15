"""Service-to-service shared-secret authentication for AI analysis requests."""

import hmac
from typing import Annotated

from fastapi import Header, HTTPException, status

from app.core.config import settings


def verify_ai_service_secret(
    x_ai_service_secret: Annotated[str | None, Header(alias="X-AI-Service-Secret")] = None,
) -> None:
    """Ensure incoming requests present the configured inter-service shared secret."""
    expected_secret = settings.ai_service_secret.strip()
    if not expected_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI analysis service authentication is not configured.",
        )

    if not x_ai_service_secret:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing service authentication credentials.",
        )

    if not hmac.compare_digest(x_ai_service_secret, expected_secret):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid service authentication credentials.",
        )
