"""Tests for AI clothing analysis, background removal, and shared-secret auth."""

import asyncio
import base64
import json
import sys
from io import BytesIO
from types import ModuleType
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from fastapi import status
from google.genai import errors as genai_errors
from httpx import ASGITransport, AsyncClient
from PIL import Image

from app.app import app
from app.core.config import settings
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


@pytest.mark.asyncio
async def test_analyze_gemini_timeout_no_retry_returns_503(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """Timeout sends only 1 Gemini request and returns HTTP 503."""
    mock_generate = AsyncMock(side_effect=asyncio.TimeoutError())
    _install_mock_gemini_client(monkeypatch, mock_generate)

    response = await ai_client.post(
        "/analyze",
        headers=_auth_headers(),
        files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 503
    assert mock_generate.await_count == 1
    assert "timed out" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_analyze_gemini_quota_exhausted_no_retry_returns_429(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """Quota/rate-limit error returns HTTP 429 without retrying."""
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
    assert mock_generate.await_count == 1
    assert "quota" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_analyze_gemini_unavailable_no_fallback_returns_503(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """Gemini 503 error returns HTTP 503 without retrying another model."""
    server_err = genai_errors.APIError(
        503,
        {"error": {"code": 503, "message": "Model overloaded"}},
        None,
    )
    mock_generate = AsyncMock(side_effect=server_err)
    _install_mock_gemini_client(monkeypatch, mock_generate)

    response = await ai_client.post(
        "/analyze",
        headers=_auth_headers(),
        files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 503
    assert mock_generate.await_count == 1


@pytest.mark.asyncio
async def test_analyze_invalid_gemini_json_returns_502(
    ai_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    """Malformed JSON from Gemini returns 502 without leaking raw output."""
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
    detail = response.json()["detail"]
    assert "invalid response" in detail.lower()
    assert "{{broken_output" not in detail
