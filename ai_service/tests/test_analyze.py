"""Tests for AI clothing analysis, background removal, and shared-secret auth."""

import asyncio
import base64
import json
import logging
import sys
from io import BytesIO
from types import ModuleType
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
import pytest_asyncio
from fastapi import status
from google.genai import errors as genai_errors
from httpx import ASGITransport, AsyncClient
from PIL import Image

from app.app import app
from app.core.config import Settings, settings
from app.schemas.clothing_analysis import GeminiClothingAnalysisResult
from app.services import clothing_vision_service

TEST_SECRET = "test-shared-ai-secret-123"


def _make_jpeg_bytes(
    width: int = 80,
    height: int = 80,
    bg_color: tuple[int, int, int] = (200, 200, 200),
    center_color: tuple[int, int, int] = (34, 85, 136),
) -> bytes:
    """Create a valid in-memory JPEG image with a distinct center region."""
    img = Image.new("RGB", (width, height), bg_color)
    for x in range(width // 4, (3 * width) // 4):
        for y in range(height // 4, (3 * height) // 4):
            img.putpixel((x, y), center_color)
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


def _fake_rembg_cutout(image: Image.Image) -> Image.Image:
    """Mock rembg.remove keeping center 50% opaque and outer region transparent."""
    rgb = image.convert("RGB")
    w, h = rgb.size
    rgba = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for x in range(w // 4, (3 * w) // 4):
        for y in range(h // 4, (3 * h) // 4):
            r, g, b = rgb.getpixel((x, y))
            rgba.putpixel((x, y), (r, g, b, 255))
    return rgba


def _install_mock_rembg(monkeypatch: pytest.MonkeyPatch, remove_fn) -> None:
    """Mock rembg without importing actual ONNX/rembg dependencies."""
    mock_rembg = ModuleType("rembg")
    mock_rembg.remove = remove_fn
    monkeypatch.setitem(sys.modules, "rembg", mock_rembg)


def _install_mock_gemini_client(
    monkeypatch: pytest.MonkeyPatch, generate_mock
) -> MagicMock:
    """Patch genai.Client inside clothing_vision_service with a mock client."""
    mock_client = MagicMock()
    mock_client.aio.models.generate_content = generate_mock
    monkeypatch.setattr(
        clothing_vision_service.genai,
        "Client",
        lambda *args, **kwargs: mock_client,
    )
    return mock_client


@pytest_asyncio.fixture
async def ai_client(monkeypatch: pytest.MonkeyPatch):
    """Async HTTP client configured with valid Gemini key and shared secret."""
    monkeypatch.setattr(settings, "ai_service_secret", TEST_SECRET)
    monkeypatch.setattr(settings, "gemini_api_key", "fake-gemini-key-for-tests")
    monkeypatch.setattr(settings, "gemini_model", "gemini-3.5-flash-lite")
    monkeypatch.setattr(settings, "gemini_fallback_model", "gemini-3.8-flash")
    monkeypatch.setattr(settings, "gemini_max_retries", 2)
    monkeypatch.setattr(settings, "gemini_retry_backoff_seconds", 1.0)
    monkeypatch.setattr(settings, "enable_background_removal", True)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


def _auth_headers(secret: str = TEST_SECRET) -> dict[str, str]:
    return {"X-AI-Service-Secret": secret}


@pytest.mark.asyncio
async def test_health_endpoint_is_accessible_without_secret(
    ai_client: AsyncClient,
):
    """Health check remains public so Render can probe service readiness."""
    response = await ai_client.get("/health")
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_analyze_requires_valid_shared_secret(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """Missing, wrong, or unconfigured shared secret must be rejected cleanly."""
    files = {"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")}

    missing = await ai_client.post("/analyze", files=files)
    assert missing.status_code == status.HTTP_401_UNAUTHORIZED

    wrong = await ai_client.post(
        "/analyze",
        headers=_auth_headers("wrong-secret"),
        files=files,
    )
    assert wrong.status_code == status.HTTP_403_FORBIDDEN

    monkeypatch.setattr(settings, "ai_service_secret", "")
    unconfigured = await ai_client.post(
        "/analyze",
        headers=_auth_headers(),
        files=files,
    )
    assert unconfigured.status_code == status.HTTP_503_SERVICE_UNAVAILABLE


@pytest.mark.asyncio
async def test_analyze_valid_separate_garment_and_white_background(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """Separately photographed garment uses 1 Gemini call, removes bg onto #FFFFFF, and normalizes fields."""
    mock_res = MagicMock()
    mock_res.text = json.dumps(
        {
            "is_valid_garment": True,
            "rejection_reason": None,
            "garment_name": "Navy Crewneck T-Shirt",
            "category": "t-shirt",
            "main_color": "Navy Blue",
            "secondary_colors": ["White"],
            "pattern": "solid",
            "fit": "regular",
            "sleeve_length": "short",
            "neckline": "crew neck",
            "material": "cotton",
            "distinctive_details": ["ribbed collar"],
            "description": "A short-sleeve navy blue crewneck t-shirt laid flat.",
            "garment_presentation": "flat_lay",
        }
    )
    mock_generate = AsyncMock(return_value=mock_res)
    _install_mock_gemini_client(monkeypatch, mock_generate)
    monkeypatch.setattr(clothing_vision_service, "_get_rembg_session", lambda: object())
    _install_mock_rembg(
        monkeypatch,
        lambda img, session=None: _fake_rembg_cutout(img),
    )

    response = await ai_client.post(
        "/analyze",
        headers=_auth_headers(),
        files={"image": ("tshirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 200
    assert mock_generate.await_count == 1
    assert mock_generate.await_args.kwargs["model"] == settings.gemini_model

    data = response.json()
    assert data["is_valid_garment"] is True
    assert data["background_removed"] is True
    assert data["background_notice"] is None
    assert data["processed_image"].startswith("data:image/png;base64,")

    b64_part = data["processed_image"].split(",", 1)[1]
    out_img = Image.open(BytesIO(base64.b64decode(b64_part)))
    assert out_img.mode == "RGB"
    assert out_img.getpixel((0, 0)) == (255, 255, 255)
    assert out_img.getpixel((out_img.width - 1, out_img.height - 1)) == (255, 255, 255)

    attrs = data["attributes"]
    assert attrs["garment_name"] == "Navy Crewneck T-Shirt"
    assert attrs["category"] == "Upper"
    assert attrs["main_color"] == "Navy Blue"
    assert attrs["secondary_colors"] == ["White"]
    assert attrs["garment_presentation"] == "flat_lay"


@pytest.mark.asyncio
async def test_analyze_background_removal_disabled_skips_rembg(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """When ENABLE_BACKGROUND_REMOVAL=false, rembg is skipped and original is preserved."""
    monkeypatch.setattr(settings, "enable_background_removal", False)
    mock_res = MagicMock()
    mock_res.text = json.dumps(
        {
            "is_valid_garment": True,
            "garment_name": "Gray Sweater",
            "category": "sweater",
            "main_color": "Gray",
            "garment_presentation": "flat_lay",
            "description": "A gray knit sweater laid flat.",
        }
    )
    _install_mock_gemini_client(monkeypatch, AsyncMock(return_value=mock_res))
    rembg_spy = MagicMock()
    monkeypatch.setattr(
        clothing_vision_service,
        "_remove_background_to_white_sync",
        rembg_spy,
    )

    response = await ai_client.post(
        "/analyze",
        headers=_auth_headers(),
        files={"image": ("sweater.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 200
    rembg_spy.assert_not_called()
    data = response.json()
    assert data["background_removed"] is False
    assert data["processed_image"] is None
    assert "disabled" in data["background_notice"].lower()


@pytest.mark.asyncio
async def test_analyze_worn_and_held_garments_preserve_original_image(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """Worn and held garments are accepted without running background removal."""
    rembg_spy = MagicMock()
    monkeypatch.setattr(
        clothing_vision_service,
        "_remove_background_to_white_sync",
        rembg_spy,
    )

    for presentation, notice_token, cat, expected_cat in [
        ("worn", "worn", "jacket", "Upper"),
        ("held", "held", "shoes", "Shoes"),
    ]:
        mock_res = MagicMock()
        mock_res.text = json.dumps(
            {
                "is_valid_garment": True,
                "garment_name": "Test Garment",
                "category": cat,
                "main_color": "Black",
                "garment_presentation": presentation,
                "material": "unknown",
                "description": "A garment for testing.",
            }
        )
        _install_mock_gemini_client(monkeypatch, AsyncMock(return_value=mock_res))

        response = await ai_client.post(
            "/analyze",
            headers=_auth_headers(),
            files={"image": ("item.jpg", _make_jpeg_bytes(), "image/jpeg")},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["background_removed"] is False
        assert data["processed_image"] is None
        assert notice_token in data["background_notice"].lower()
        assert data["attributes"]["category"] == expected_cat
        assert data["attributes"]["material"] is None

    rembg_spy.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rejection_reason",
    [
        "This looks like a full outfit photo. Please upload a photo focused on one wardrobe item.",
        "Multiple separate garments are laid out together. Please upload one item at a time.",
        "No recognizable clothing item was found in this landscape image.",
    ],
)
async def test_analyze_rejects_full_outfit_multiple_or_unrelated_without_rembg(
    rejection_reason: str,
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """Full outfits, multiple garments, and unrelated images return 422 without rembg."""
    mock_res = MagicMock()
    mock_res.text = json.dumps(
        {
            "is_valid_garment": False,
            "rejection_reason": rejection_reason,
        }
    )
    mock_generate = AsyncMock(return_value=mock_res)
    _install_mock_gemini_client(monkeypatch, mock_generate)
    rembg_spy = MagicMock()
    monkeypatch.setattr(
        clothing_vision_service,
        "_remove_background_to_white_sync",
        rembg_spy,
    )

    response = await ai_client.post(
        "/analyze",
        headers=_auth_headers(),
        files={"image": ("invalid.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == rejection_reason
    assert mock_generate.await_count == 1
    rembg_spy.assert_not_called()


@pytest.mark.asyncio
async def test_analyze_validates_image_type_magic_bytes_and_size(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """Invalid MIME types, invalid bytes, and oversized files are rejected before Gemini."""
    mock_generate = AsyncMock()
    _install_mock_gemini_client(monkeypatch, mock_generate)

    res_text = await ai_client.post(
        "/analyze",
        headers=_auth_headers(),
        files={"image": ("notes.txt", b"hello", "text/plain")},
    )
    assert res_text.status_code == 400

    res_bad_bytes = await ai_client.post(
        "/analyze",
        headers=_auth_headers(),
        files={"image": ("fake.jpg", b"NOT_JPEG_DATA", "image/jpeg")},
    )
    assert res_bad_bytes.status_code == 400

    oversized = b"\xff\xd8\xff" + (b"\x00" * (5 * 1024 * 1024 + 10))
    res_large = await ai_client.post(
        "/analyze",
        headers=_auth_headers(),
        files={"image": ("huge.jpg", oversized, "image/jpeg")},
    )
    assert res_large.status_code == 413
    mock_generate.assert_not_called()


def test_remove_background_preserves_garment_pixels_and_white_bg(
    monkeypatch: pytest.MonkeyPatch,
):
    """White background compositing preserves original garment interior pixels."""
    garment_rgb = (42, 118, 173)
    src = Image.new("RGB", (60, 60), (20, 20, 20))
    for x in range(15, 45):
        for y in range(15, 45):
            src.putpixel((x, y), garment_rgb)

    monkeypatch.setattr(clothing_vision_service, "_get_rembg_session", lambda: object())
    _install_mock_rembg(
        monkeypatch,
        lambda img, session=None: _fake_rembg_cutout(img),
    )

    out = clothing_vision_service._remove_background_to_white_sync(src)
    assert out.mode == "RGB"
    assert out.getpixel((0, 0)) == (255, 255, 255)
    assert out.getpixel((59, 59)) == (255, 255, 255)
    assert out.getpixel((30, 30)) == garment_rgb


def test_decode_and_orient_image_applies_exif_transpose():
    """EXIF orientation metadata rotates images upright cleanly."""
    img = Image.new("RGB", (40, 20), (10, 120, 220))
    exif = Image.Exif()
    exif[0x0112] = 6
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif)

    oriented = clothing_vision_service._decode_and_orient_image(buf.getvalue())
    assert oriented.size == (20, 40)


@pytest.mark.asyncio
async def test_analyze_rembg_empty_mask_falls_back_gracefully_to_original(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """An empty rembg mask falls back safely to preserving the original image."""
    mock_res = MagicMock()
    mock_res.text = json.dumps(
        {
            "is_valid_garment": True,
            "garment_name": "Black Cap",
            "category": "Accessories",
            "main_color": "Black",
            "garment_presentation": "isolated",
            "description": "A plain black baseball cap.",
        }
    )
    _install_mock_gemini_client(monkeypatch, AsyncMock(return_value=mock_res))
    monkeypatch.setattr(clothing_vision_service, "_get_rembg_session", lambda: object())
    _install_mock_rembg(
        monkeypatch,
        lambda img, session=None: Image.new("RGBA", img.size, (0, 0, 0, 0)),
    )

    response = await ai_client.post(
        "/analyze",
        headers=_auth_headers(),
        files={"image": ("cap.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["is_valid_garment"] is True
    assert data["background_removed"] is False
    assert data["processed_image"] is None
    assert "original image preserved" in data["background_notice"].lower()
    assert data["attributes"]["garment_name"] == "Black Cap"


def _valid_gemini_response(garment_name: str = "Navy Crewneck T-Shirt") -> MagicMock:
    """Build a mock Gemini response object with valid worn-garment JSON."""
    mock_res = MagicMock()
    mock_res.text = json.dumps(
        {
            "is_valid_garment": True,
            "rejection_reason": None,
            "garment_name": garment_name,
            "category": "Upper",
            "main_color": "Navy Blue",
            "secondary_colors": None,
            "pattern": "solid",
            "fit": "regular",
            "sleeve_length": "short",
            "neckline": "crew neck",
            "material": "cotton",
            "distinctive_details": None,
            "description": "A short-sleeve navy blue crewneck t-shirt.",
            "garment_presentation": "worn",
        }
    )
    return mock_res


def test_default_model_and_retry_settings(monkeypatch: pytest.MonkeyPatch):
    """Settings defaults reflect primary/fallback models and coordinated retry/timeout budget."""
    for env_key in (
        "GEMINI_MODEL",
        "GEMINI_FALLBACK_MODEL",
        "GEMINI_TIMEOUT_SECONDS",
        "GEMINI_MAX_RETRIES",
        "GEMINI_RETRY_BACKOFF_SECONDS",
    ):
        monkeypatch.delenv(env_key, raising=False)
    fresh = Settings(_env_file=None)
    assert fresh.gemini_model == "gemini-3.5-flash-lite"
    assert fresh.gemini_fallback_model == "gemini-3.8-flash"
    assert fresh.gemini_timeout_seconds == 12.0
    assert fresh.gemini_max_retries == 2
    assert fresh.gemini_retry_backoff_seconds == 1.0


@pytest.mark.asyncio
async def test_analyze_primary_model_success_does_not_call_fallback(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    """Primary model success uses gemini-3.5-flash-lite once with no fallback."""
    mock_generate = AsyncMock(return_value=_valid_gemini_response())
    _install_mock_gemini_client(monkeypatch, mock_generate)

    with caplog.at_level(logging.INFO, logger=clothing_vision_service.__name__):
        response = await ai_client.post(
            "/analyze",
            headers=_auth_headers(),
            files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
        )

    assert response.status_code == 200
    assert mock_generate.await_count == 1
    call_kwargs = mock_generate.await_args.kwargs
    assert call_kwargs["model"] == "gemini-3.5-flash-lite"
    assert call_kwargs["contents"][0] == clothing_vision_service._ANALYSIS_PROMPT
    assert call_kwargs["config"]["response_schema"] is GeminiClothingAnalysisResult
    assert "model=gemini-3.5-flash-lite" in caplog.text
    assert "attempt=1/3" in caplog.text
    assert "response_time=" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "transient_error",
    [
        genai_errors.APIError(503, {"error": {"code": 503, "message": "Overloaded"}}, None),
        genai_errors.APIError(429, {"error": {"code": 429, "message": "Rate limit"}}, None),
        genai_errors.APIError(408, {"error": {"code": 408, "message": "Request timeout"}}, None),
        genai_errors.APIError(500, {"error": {"code": 500, "message": "Internal error"}}, None),
        asyncio.TimeoutError(),
        httpx.ReadTimeout("network timeout"),
    ],
)
async def test_analyze_retries_temporary_errors_with_exponential_backoff(
    transient_error: Exception,
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    """Temporary errors retry on primary with exponential backoff and succeed without fallback."""
    sleep_delays: list[float] = []

    async def fake_sleep(delay: float):
        sleep_delays.append(delay)

    monkeypatch.setattr(clothing_vision_service.asyncio, "sleep", fake_sleep)
    mock_generate = AsyncMock(
        side_effect=[transient_error, transient_error, _valid_gemini_response()]
    )
    _install_mock_gemini_client(monkeypatch, mock_generate)

    with caplog.at_level(logging.INFO, logger=clothing_vision_service.__name__):
        response = await ai_client.post(
            "/analyze",
            headers=_auth_headers(),
            files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
        )

    assert response.status_code == 200
    assert mock_generate.await_count == 3
    assert all(
        call.kwargs["model"] == "gemini-3.5-flash-lite"
        for call in mock_generate.await_args_list
    )
    assert sleep_delays == [1.0, 2.0]
    assert "attempt=1/3" in caplog.text
    assert "attempt=2/3" in caplog.text
    assert "attempt=3/3" in caplog.text
    assert "reason=" in caplog.text


@pytest.mark.asyncio
async def test_analyze_primary_exhausts_retries_then_fallback_succeeds(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    """When primary fails after retries, fallback model runs with identical prompt and schema."""
    sleep_delays: list[float] = []

    async def fake_sleep(delay: float):
        sleep_delays.append(delay)

    monkeypatch.setattr(clothing_vision_service.asyncio, "sleep", fake_sleep)
    server_err = genai_errors.APIError(
        503,
        {"error": {"code": 503, "message": "Model overloaded"}},
        None,
    )
    mock_generate = AsyncMock(
        side_effect=[
            server_err,
            server_err,
            server_err,
            _valid_gemini_response("Fallback Hoodie"),
        ]
    )
    _install_mock_gemini_client(monkeypatch, mock_generate)

    with caplog.at_level(logging.INFO, logger=clothing_vision_service.__name__):
        response = await ai_client.post(
            "/analyze",
            headers=_auth_headers(),
            files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
        )

    assert response.status_code == 200
    assert response.json()["attributes"]["garment_name"] == "Fallback Hoodie"
    assert mock_generate.await_count == 4
    models_called = [call.kwargs["model"] for call in mock_generate.await_args_list]
    assert models_called == [
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
    ]
    primary_call = mock_generate.await_args_list[0].kwargs
    fallback_call = mock_generate.await_args_list[-1].kwargs
    assert primary_call["config"]["thinking_config"] == {"thinking_level": "MINIMAL"}
    assert fallback_call["config"]["thinking_config"] == {"thinking_level": "LOW"}
    assert "thinking_budget" not in primary_call["config"]["thinking_config"]
    assert "thinking_budget" not in fallback_call["config"]["thinking_config"]
    assert primary_call["contents"][0] == clothing_vision_service._ANALYSIS_PROMPT
    assert fallback_call["contents"][0] == clothing_vision_service._ANALYSIS_PROMPT
    assert primary_call["contents"][1].inline_data.mime_type == "image/jpeg"
    assert fallback_call["contents"][1].inline_data.mime_type == "image/jpeg"
    assert primary_call["config"]["response_mime_type"] == "application/json"
    assert fallback_call["config"]["response_mime_type"] == "application/json"
    assert primary_call["config"]["response_schema"] is GeminiClothingAnalysisResult
    assert fallback_call["config"]["response_schema"] is GeminiClothingAnalysisResult
    assert sleep_delays == [1.0, 2.0]
    assert "falling back to gemini-3.8-flash" in caplog.text


@pytest.mark.parametrize(
    ("model_name", "expected_thinking_config"),
    [
        ("gemini-3.5-flash-lite", {"thinking_level": "MINIMAL"}),
        ("gemini-3.8-flash", {"thinking_level": "LOW"}),
        ("gemini-3.6-flash", {"thinking_level": "LOW"}),
        ("gemini-2.5-flash", {"thinking_budget": 0}),
    ],
)
def test_thinking_config_for_model_compatibility(
    model_name: str,
    expected_thinking_config: dict[str, object],
):
    """Each Gemini model receives only a compatible thinking_config."""
    assert (
        clothing_vision_service._thinking_config_for_model(model_name)
        == expected_thinking_config
    )


@pytest.mark.asyncio
async def test_analyze_fallback_validation_error_is_logged_clearly(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    """Configuration or API validation error from fallback is not retried and is logged clearly."""
    sleep_delays: list[float] = []

    async def fake_sleep(delay: float):
        sleep_delays.append(delay)

    monkeypatch.setattr(clothing_vision_service.asyncio, "sleep", fake_sleep)
    primary_err = genai_errors.APIError(
        503,
        {"error": {"code": 503, "status": "UNAVAILABLE", "message": "Overloaded"}},
        None,
    )
    fallback_err = genai_errors.APIError(
        400,
        {
            "error": {
                "code": 400,
                "status": "INVALID_ARGUMENT",
                "message": "Invalid thinking configuration",
            }
        },
        None,
    )
    mock_generate = AsyncMock(
        side_effect=[primary_err, primary_err, primary_err, fallback_err]
    )
    _install_mock_gemini_client(monkeypatch, mock_generate)

    with caplog.at_level(logging.INFO, logger=clothing_vision_service.__name__):
        response = await ai_client.post(
            "/analyze",
            headers=_auth_headers(),
            files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
        )

    assert response.status_code == 502
    assert mock_generate.await_count == 4
    assert sleep_delays == [1.0, 2.0]
    error_records = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert any(
        "Fallback Gemini model gemini-3.8-flash failed with configuration/API validation error"
        in r.message
        and "400" in r.message
        and "INVALID_ARGUMENT" in r.message
        and "Invalid thinking configuration" in r.message
        for r in error_records
    )


@pytest.mark.asyncio
async def test_analyze_gemini_timeout_exhausts_retries_and_fallback_returns_503(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """Timeouts retry up to configured limit on both primary and fallback, then return HTTP 503."""
    sleep_delays: list[float] = []

    async def fake_sleep(delay: float):
        sleep_delays.append(delay)

    monkeypatch.setattr(clothing_vision_service.asyncio, "sleep", fake_sleep)
    mock_generate = AsyncMock(side_effect=asyncio.TimeoutError())
    _install_mock_gemini_client(monkeypatch, mock_generate)

    response = await ai_client.post(
        "/analyze",
        headers=_auth_headers(),
        files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 503
    assert mock_generate.await_count == 6
    assert sleep_delays == [1.0, 2.0, 1.0, 2.0]
    assert "timed out" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_analyze_gemini_quota_exhausts_retries_and_fallback_returns_429(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """429 errors retry with backoff across primary and fallback and return HTTP 429 if all fail."""
    sleep_delays: list[float] = []

    async def fake_sleep(delay: float):
        sleep_delays.append(delay)

    monkeypatch.setattr(clothing_vision_service.asyncio, "sleep", fake_sleep)
    quota_err = genai_errors.APIError(
        429,
        {"error": {"code": 429, "message": "Quota exceeded"}},
        None,
    )
    mock_generate = AsyncMock(side_effect=quota_err)
    _install_mock_gemini_client(monkeypatch, mock_generate)

    response = await ai_client.post(
        "/analyze",
        headers=_auth_headers(),
        files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 429
    assert mock_generate.await_count == 6
    assert sleep_delays == [1.0, 2.0, 1.0, 2.0]
    assert "quota" in response.json()["detail"].lower()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "message"),
    [
        (400, "API key not valid"),
        (400, "Invalid JSON payload schema"),
        (401, "Unauthorized"),
        (403, "Permission denied"),
    ],
)
async def test_analyze_permanent_gemini_errors_do_not_retry_or_fallback(
    code: int,
    message: str,
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """Permanent client/auth/schema errors fail immediately with 1 attempt and no fallback."""
    sleep_spy = AsyncMock()
    monkeypatch.setattr(clothing_vision_service.asyncio, "sleep", sleep_spy)
    perm_err = genai_errors.APIError(
        code,
        {"error": {"code": code, "message": message}},
        None,
    )
    mock_generate = AsyncMock(side_effect=perm_err)
    _install_mock_gemini_client(monkeypatch, mock_generate)

    response = await ai_client.post(
        "/analyze",
        headers=_auth_headers(),
        files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 502
    assert mock_generate.await_count == 1
    sleep_spy.assert_not_awaited()


@pytest.mark.asyncio
async def test_analyze_invalid_gemini_json_returns_502(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """Malformed JSON from Gemini returns 502 without retrying or leaking raw output."""
    sleep_spy = AsyncMock()
    monkeypatch.setattr(clothing_vision_service.asyncio, "sleep", sleep_spy)
    mock_res = MagicMock()
    mock_res.text = "Not valid JSON {{broken_output"
    mock_generate = AsyncMock(return_value=mock_res)
    _install_mock_gemini_client(monkeypatch, mock_generate)

    response = await ai_client.post(
        "/analyze",
        headers=_auth_headers(),
        files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 502
    assert mock_generate.await_count == 1
    sleep_spy.assert_not_awaited()
    detail = response.json()["detail"]
    assert "invalid response" in detail.lower()
    assert "{{broken_output" not in detail
