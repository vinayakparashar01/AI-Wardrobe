"""Tests for main backend /clothing-items/analyze forwarding and fallback behavior."""

import sys
from unittest.mock import patch

import httpx
import pytest
from app.core.config import Settings, settings
from app.models.clothing_item import ClothingItem
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def _make_jpeg_bytes() -> bytes:
    """Create minimal valid JPEG-signature bytes without requiring Pillow."""
    return b"\xff\xd8\xff\xe0\x00\x10JFIF" + (b"\x00" * 64)


class _StubHttpxAsyncClient:
    """Async context-manager replacement for httpx.AsyncClient capturing outbound requests."""

    def __init__(self, handler, timeout=None):
        self.handler = handler
        self.timeout = timeout

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, headers=None, files=None):
        return await self.handler(
            url=url,
            headers=headers or {},
            files=files or {},
            timeout=self.timeout,
        )


def test_backend_app_does_not_import_rembg_or_onnxruntime():
    """Main backend app must never import heavy background-removal libraries."""
    import app.app  # noqa: F401

    assert "rembg" not in sys.modules
    assert "onnxruntime" not in sys.modules


def test_backend_ai_service_timeout_covers_ai_service_retries_and_fallback(
    monkeypatch: pytest.MonkeyPatch,
):
    """Default backend upstream timeout must exceed ai_service retry + fallback budget."""
    monkeypatch.delenv("AI_SERVICE_TIMEOUT_SECONDS", raising=False)
    assert Settings.model_fields["ai_service_timeout_seconds"].default == 95.0
    fresh = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://user:pass@localhost:5432/test_db",
        secret_key="test-secret",
        gemini_api_key="test-key",
    )
    assert fresh.ai_service_timeout_seconds == 95.0


@pytest.mark.asyncio
async def test_analyze_clothing_requires_auth(async_client: AsyncClient):
    """POST /clothing-items/analyze must return 401 when unauthenticated."""
    response = await async_client.post(
        "/clothing-items/analyze",
        files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_analyze_validates_image_before_forwarding(
    async_client: AsyncClient,
    test_user: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Invalid MIME types, bad signatures, and >5 MB uploads fail locally before calling ai_service."""
    called = False

    async def fake_handler(**kwargs):
        nonlocal called
        called = True
        raise AssertionError("ai_service should not be called for invalid uploads")

    monkeypatch.setattr(settings, "ai_service_url", "http://ai-service.test")
    monkeypatch.setattr(settings, "ai_service_secret", "shared-secret")
    monkeypatch.setattr(
        "app.services.clothing_analysis_client.httpx.AsyncClient",
        lambda timeout=None: _StubHttpxAsyncClient(fake_handler, timeout=timeout),
    )

    res_text = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("notes.txt", b"hello", "text/plain")},
    )
    assert res_text.status_code == 400

    res_bad_bytes = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("fake.jpg", b"NOT_JPEG_DATA", "image/jpeg")},
    )
    assert res_bad_bytes.status_code == 400

    oversized = b"\xff\xd8\xff" + (b"\x00" * (5 * 1024 * 1024 + 10))
    res_large = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("huge.jpg", oversized, "image/jpeg")},
    )
    assert res_large.status_code == 413
    assert called is False


@pytest.mark.asyncio
async def test_analyze_forwards_request_with_shared_secret_and_no_db_or_cloudinary_writes(
    async_client: AsyncClient,
    test_user: dict,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
):
    """Main backend authenticates the user, forwards the image with X-AI-Service-Secret, and does not persist anything."""
    captured: list[dict] = []
    ai_payload = {
        "is_valid_garment": True,
        "rejection_reason": None,
        "processed_image": "data:image/png;base64,ZmFrZQ==",
        "background_removed": True,
        "background_notice": None,
        "attributes": {
            "garment_name": "Navy Crewneck T-Shirt",
            "category": "Upper",
            "main_color": "Navy Blue",
            "secondary_colors": ["White"],
            "pattern": "solid",
            "fit": "regular",
            "sleeve_length": "short",
            "neckline": "crew neck",
            "material": "cotton",
            "distinctive_details": ["ribbed collar"],
            "description": "A short-sleeve navy crewneck tee laid flat.",
            "garment_presentation": "flat_lay",
        },
    }

    async def fake_handler(url, headers, files, timeout):
        captured.append({"url": url, "headers": headers, "files": files, "timeout": timeout})
        return httpx.Response(
            200,
            json=ai_payload,
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(settings, "ai_service_url", "http://ai-service.test/")
    monkeypatch.setattr(settings, "ai_service_secret", "shared-secret-value")
    monkeypatch.setattr(settings, "ai_service_timeout_seconds", 55.0)
    monkeypatch.setattr(
        "app.services.clothing_analysis_client.httpx.AsyncClient",
        lambda timeout=None: _StubHttpxAsyncClient(fake_handler, timeout=timeout),
    )

    with patch("app.utils.files.cloudinary.uploader.upload") as mock_cloudinary_upload:
        response = await async_client.post(
            "/clothing-items/analyze",
            headers=test_user["headers"],
            files={"image": ("tshirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
        )

    assert response.status_code == 200
    assert len(captured) == 1
    assert captured[0]["url"] == "http://ai-service.test/analyze"
    assert captured[0]["headers"]["X-AI-Service-Secret"] == "shared-secret-value"
    assert captured[0]["timeout"] == 55.0
    assert captured[0]["files"]["image"][0] == "tshirt.jpg"

    assert response.json() == ai_payload
    mock_cloudinary_upload.assert_not_called()

    rows = await db_session.execute(
        select(ClothingItem).where(ClothingItem.user_id == test_user["user"].id)
    )
    assert len(rows.scalars().all()) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "detail"),
    [
        (422, "Multiple separate garments detected. Please upload one item at a time."),
        (429, "Gemini AI quota limit reached. Please try again shortly or continue with manual entry."),
        (502, "AI vision service returned an invalid response. Please try again or enter details manually."),
    ],
)
async def test_analyze_propagates_validation_quota_and_invalid_ai_errors(
    status_code: int,
    detail: str,
    async_client: AsyncClient,
    test_user: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """422 validation rejections, 429 quota limits, and 502 AI errors propagate cleanly without retry."""
    attempts = 0

    async def fake_handler(url, headers, files, timeout):
        nonlocal attempts
        attempts += 1
        return httpx.Response(
            status_code,
            json={"detail": detail},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(settings, "ai_service_url", "http://ai-service.test")
    monkeypatch.setattr(settings, "ai_service_secret", "shared-secret")
    monkeypatch.setattr(
        "app.services.clothing_analysis_client.httpx.AsyncClient",
        lambda timeout=None: _StubHttpxAsyncClient(fake_handler, timeout=timeout),
    )

    response = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("item.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == status_code
    assert response.json()["detail"] == detail
    assert attempts == 1


@pytest.mark.asyncio
async def test_analyze_returns_503_when_ai_service_unconfigured_unreachable_or_times_out(
    async_client: AsyncClient,
    test_user: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Unconfigured, unreachable, timed-out, or secret-mismatched AI service returns 503 for manual fallback."""
    # 1. Missing configuration
    monkeypatch.setattr(settings, "ai_service_url", None)
    monkeypatch.setattr(settings, "ai_service_secret", None)
    res_unconfigured = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("item.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )
    assert res_unconfigured.status_code == 503
    assert "manual entry" in res_unconfigured.json()["detail"].lower()

    monkeypatch.setattr(settings, "ai_service_url", "http://ai-service.test")
    monkeypatch.setattr(settings, "ai_service_secret", "shared-secret")

    # 2. Timeout (single attempt, no retry)
    timeout_attempts = 0

    async def timeout_handler(url, headers, files, timeout):
        nonlocal timeout_attempts
        timeout_attempts += 1
        raise httpx.ReadTimeout("timed out", request=httpx.Request("POST", url))

    monkeypatch.setattr(
        "app.services.clothing_analysis_client.httpx.AsyncClient",
        lambda timeout=None: _StubHttpxAsyncClient(timeout_handler, timeout=timeout),
    )
    res_timeout = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("item.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )
    assert res_timeout.status_code == 503
    assert timeout_attempts == 1
    assert "timed out" in res_timeout.json()["detail"].lower()

    # 3. Connection error
    async def connect_error_handler(url, headers, files, timeout):
        raise httpx.ConnectError("connection refused", request=httpx.Request("POST", url))

    monkeypatch.setattr(
        "app.services.clothing_analysis_client.httpx.AsyncClient",
        lambda timeout=None: _StubHttpxAsyncClient(connect_error_handler, timeout=timeout),
    )
    res_offline = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("item.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )
    assert res_offline.status_code == 503
    assert "unavailable" in res_offline.json()["detail"].lower()

    # 4. Upstream inter-service secret mismatch must not leak 401/403 as user token error
    async def secret_mismatch_handler(url, headers, files, timeout):
        return httpx.Response(
            403,
            json={"detail": "Invalid service authentication credentials."},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(
        "app.services.clothing_analysis_client.httpx.AsyncClient",
        lambda timeout=None: _StubHttpxAsyncClient(secret_mismatch_handler, timeout=timeout),
    )
    res_bad_secret = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("item.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )
    assert res_bad_secret.status_code == 503
    assert "manual entry" in res_bad_secret.json()["detail"].lower()
