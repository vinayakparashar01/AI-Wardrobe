"""HTTP client forwarding clothing image analysis from main backend to ai_service."""

import logging

import httpx
from fastapi import HTTPException, UploadFile, status
from pydantic import ValidationError

from app.core.config import settings
from app.schemas.clothing_analysis import ClothingAnalysisResponse
from app.services.clothing_service import validate_image_file

logger = logging.getLogger(__name__)

_FALLBACK_STATUS_MESSAGES = {
    400: "Invalid image upload.",
    413: "File size exceeds the 5 MB limit.",
    415: "Unsupported image format. Allowed formats are JPEG, PNG, and WebP.",
    422: "Please upload a clear photo showing one clothing item to add to your wardrobe.",
    429: "Gemini AI quota limit reached. Please try again shortly or continue with manual entry.",
    502: "AI vision service returned an invalid response. Please try again or enter details manually.",
}


def _extract_safe_detail(response: httpx.Response, default_detail: str) -> str:
    """Read a clean string detail message from upstream JSON without crashing."""
    try:
        payload = response.json()
    except ValueError:
        return default_detail

    if isinstance(payload, dict):
        detail = payload.get("detail")
        if isinstance(detail, str) and detail.strip():
            return detail.strip()
    return default_detail


async def analyze_clothing_image(image: UploadFile) -> ClothingAnalysisResponse:
    """Validate uploaded image locally, then forward one request to ai_service."""
    validate_image_file(image)

    base_url = (settings.ai_service_url or "").strip().rstrip("/")
    secret = (settings.ai_service_secret or "").strip()

    if not base_url or not secret:
        logger.error("AI analysis service URL or shared secret is not configured.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI analysis service is currently unavailable. Please continue with manual entry.",
        )

    raw_bytes = await image.read()
    await image.seek(0)

    filename = image.filename or "upload.jpg"
    content_type = image.content_type or "image/jpeg"
    endpoint = f"{base_url}/analyze"

    try:
        async with httpx.AsyncClient(timeout=settings.ai_service_timeout_seconds) as client:
            response = await client.post(
                endpoint,
                headers={"X-AI-Service-Secret": secret},
                files={"image": (filename, raw_bytes, content_type)},
            )
    except httpx.TimeoutException as exc:
        logger.warning(
            "Timed out waiting for AI analysis service after %.1fs.",
            settings.ai_service_timeout_seconds,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI image analysis timed out. Please retry or continue with manual entry.",
        ) from exc
    except httpx.RequestError as exc:
        logger.warning("Could not reach AI analysis service at %s: %s", base_url, type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI analysis service is currently unavailable. Please retry or continue with manual entry.",
        ) from exc

    if response.status_code == status.HTTP_200_OK:
        try:
            return ClothingAnalysisResponse.model_validate_json(response.text)
        except (ValidationError, ValueError) as exc:
            logger.error("AI analysis service returned invalid response schema: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=_FALLBACK_STATUS_MESSAGES[502],
            ) from exc

    if response.status_code in _FALLBACK_STATUS_MESSAGES:
        detail = _extract_safe_detail(
            response, _FALLBACK_STATUS_MESSAGES[response.status_code]
        )
        raise HTTPException(status_code=response.status_code, detail=detail)

    if response.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN):
        logger.error(
            "Inter-service authentication failed contacting AI analysis service (status %s).",
            response.status_code,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI analysis service is currently unavailable. Please continue with manual entry.",
        )

    logger.warning(
        "AI analysis service returned status %s.",
        response.status_code,
    )
    detail = _extract_safe_detail(
        response,
        "AI analysis service is currently unavailable. Please retry or continue with manual entry.",
    )
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=detail,
    )
