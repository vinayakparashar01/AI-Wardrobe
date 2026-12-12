"""Tests for Gemini Vision clothing image validation, identification, and safe rembg processing."""

import asyncio
import base64
import json
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from google.genai import errors as genai_errors
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.clothing_item import ClothingItem
from app.services import clothing_vision_service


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


def _install_mock_gemini_client(monkeypatch: pytest.MonkeyPatch, generate_mock) -> MagicMock:
    """Patch genai.Client inside clothing_vision_service with a mock client."""
    mock_client = MagicMock()
    mock_client.aio.models.generate_content = generate_mock
    monkeypatch.setattr(
        clothing_vision_service.genai,
        "Client",
        lambda *args, **kwargs: mock_client,
    )
    return mock_client


@pytest.mark.asyncio
async def test_analyze_clothing_requires_auth(async_client: AsyncClient):
    """POST /clothing-items/analyze must return 401 when unauthenticated."""
    response = await async_client.post(
        "/clothing-items/analyze",
        files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_analyze_valid_separate_garment_single_gemini_call_and_white_bg(
    async_client: AsyncClient,
    test_user: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Separately photographed garment uses 1 Gemini call, removes bg onto #FFFFFF, and prefills."""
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
    monkeypatch.setattr(
        clothing_vision_service,
        "remove",
        lambda img, session=None: _fake_rembg_cutout(img),
    )

    response = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("tshirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 200
    assert mock_generate.await_count == 1
    assert mock_generate.await_args.kwargs["model"] == settings.gemini_model

    data = response.json()
    assert data["is_valid_garment"] is True
    assert data["rejection_reason"] is None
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
    assert attrs["pattern"] == "solid"
    assert attrs["fit"] == "regular"
    assert attrs["sleeve_length"] == "short"
    assert attrs["neckline"] == "crew neck"
    assert attrs["material"] == "cotton"
    assert attrs["distinctive_details"] == ["ribbed collar"]
    assert attrs["garment_presentation"] == "flat_lay"


@pytest.mark.asyncio
async def test_analyze_worn_garment_accepted_and_preserves_original_image(
    async_client: AsyncClient,
    test_user: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Garment worn by a person is accepted cleanly without running destructive rembg isolation."""
    mock_res = MagicMock()
    mock_res.text = json.dumps(
        {
            "is_valid_garment": True,
            "rejection_reason": None,
            "garment_name": "Olive Utility Jacket",
            "category": "jacket",
            "main_color": "Olive",
            "secondary_colors": None,
            "pattern": "solid",
            "fit": "relaxed",
            "sleeve_length": "long",
            "neckline": "collared",
            "material": "unknown",
            "distinctive_details": ["flap chest pockets"],
            "description": "An olive relaxed-fit utility jacket worn over casual attire.",
            "garment_presentation": "worn",
        }
    )
    mock_generate = AsyncMock(return_value=mock_res)
    _install_mock_gemini_client(monkeypatch, mock_generate)
    rembg_spy = MagicMock()
    monkeypatch.setattr(clothing_vision_service, "remove", rembg_spy)

    response = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("worn_jacket.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 200
    assert mock_generate.await_count == 1
    rembg_spy.assert_not_called()

    data = response.json()
    assert data["is_valid_garment"] is True
    assert data["background_removed"] is False
    assert data["processed_image"] is None
    assert "worn by a person" in data["background_notice"].lower()

    attrs = data["attributes"]
    assert attrs["garment_name"] == "Olive Utility Jacket"
    assert attrs["category"] == "Upper"
    assert attrs["material"] is None
    assert attrs["garment_presentation"] == "worn"


@pytest.mark.asyncio
async def test_analyze_held_garment_preserves_original_image(
    async_client: AsyncClient,
    test_user: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Garment held in hands is accepted and keeps original image instead of running rembg."""
    mock_res = MagicMock()
    mock_res.text = json.dumps(
        {
            "is_valid_garment": True,
            "rejection_reason": None,
            "garment_name": "White Canvas Sneakers",
            "category": "shoes",
            "main_color": "White",
            "garment_presentation": "held",
            "description": "A pair of white low-top sneakers held in hand.",
        }
    )
    _install_mock_gemini_client(monkeypatch, AsyncMock(return_value=mock_res))
    rembg_spy = MagicMock()
    monkeypatch.setattr(clothing_vision_service, "remove", rembg_spy)

    response = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("held_shoes.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 200
    rembg_spy.assert_not_called()
    data = response.json()
    assert data["background_removed"] is False
    assert data["processed_image"] is None
    assert "held" in data["background_notice"].lower()
    assert data["attributes"]["category"] == "Shoes"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rejection_reason",
    [
        "This looks like a full outfit photo. Please upload a photo focused on one wardrobe item.",
        "Multiple separate garments are laid out together. Please upload one item at a time.",
        "No recognizable clothing item was found in this landscape image.",
    ],
)
async def test_analyze_rejects_invalid_content_without_rembg(
    rejection_reason: str,
    async_client: AsyncClient,
    test_user: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Full outfits, multi-garment spreads, and unrelated images return 422 and skip rembg."""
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
    monkeypatch.setattr(clothing_vision_service, "remove", rembg_spy)

    response = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("invalid.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == rejection_reason
    assert mock_generate.await_count == 1
    rembg_spy.assert_not_called()


@pytest.mark.asyncio
async def test_analyze_reuses_file_validation(
    async_client: AsyncClient,
    test_user: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Reuses existing file validation for MIME, magic bytes, and >5 MB files."""
    mock_generate = AsyncMock()
    _install_mock_gemini_client(monkeypatch, mock_generate)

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
    mock_generate.assert_not_called()


def test_remove_background_preserves_garment_pixels_and_white_bg(
    monkeypatch: pytest.MonkeyPatch,
):
    """Pure white background compositing preserves original garment interior pixels identically."""
    garment_rgb = (42, 118, 173)
    src = Image.new("RGB", (60, 60), (20, 20, 20))
    for x in range(15, 45):
        for y in range(15, 45):
            src.putpixel((x, y), garment_rgb)

    monkeypatch.setattr(clothing_vision_service, "_get_rembg_session", lambda: object())
    monkeypatch.setattr(
        clothing_vision_service,
        "remove",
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
    async_client: AsyncClient,
    test_user: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Unreliable empty rembg mask falls back safely to preserving original image."""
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
    monkeypatch.setattr(
        clothing_vision_service,
        "remove",
        lambda img, session=None: Image.new("RGBA", img.size, (0, 0, 0, 0)),
    )

    response = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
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
async def test_analyze_normalizes_unknown_and_null_attributes(
    async_client: AsyncClient,
    test_user: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Uncertain values ('unknown', 'N/A', null) normalize cleanly to None."""
    mock_res = MagicMock()
    mock_res.text = json.dumps(
        {
            "is_valid_garment": True,
            "garment_name": "Leather Ankle Boots",
            "category": "footwear",
            "main_color": "Black",
            "secondary_colors": ["unknown"],
            "pattern": "N/A",
            "fit": None,
            "sleeve_length": "null",
            "neckline": "",
            "material": "unknown",
            "distinctive_details": "none",
            "description": "Black ankle boots photographed separately.",
            "garment_presentation": "isolated",
        }
    )
    _install_mock_gemini_client(monkeypatch, AsyncMock(return_value=mock_res))
    monkeypatch.setattr(clothing_vision_service, "_get_rembg_session", lambda: object())
    monkeypatch.setattr(
        clothing_vision_service,
        "remove",
        lambda img, session=None: _fake_rembg_cutout(img),
    )

    response = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("boots.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 200
    attrs = response.json()["attributes"]
    assert attrs["category"] == "Shoes"
    assert attrs["secondary_colors"] is None
    assert attrs["pattern"] is None
    assert attrs["fit"] is None
    assert attrs["sleeve_length"] is None
    assert attrs["neckline"] is None
    assert attrs["material"] is None
    assert attrs["distinctive_details"] is None


@pytest.mark.asyncio
async def test_analyze_gemini_timeout_no_retry_returns_503(
    async_client: AsyncClient,
    test_user: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Timeout sends only 1 Gemini request (no automatic retry) and returns clean HTTP 503."""
    mock_generate = AsyncMock(side_effect=asyncio.TimeoutError())
    _install_mock_gemini_client(monkeypatch, mock_generate)

    response = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 503
    assert mock_generate.await_count == 1
    assert "timed out" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_analyze_gemini_quota_exhausted_no_retry_returns_429(
    async_client: AsyncClient,
    test_user: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Quota/rate-limit error returns HTTP 429 cleanly with exactly 1 Gemini attempt."""
    quota_err = genai_errors.APIError(
        429,
        {"error": {"code": 429, "message": "Quota exceeded"}},
        None,
    )
    mock_generate = AsyncMock(side_effect=quota_err)
    _install_mock_gemini_client(monkeypatch, mock_generate)

    response = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 429
    assert mock_generate.await_count == 1
    assert "quota" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_analyze_gemini_unavailable_no_fallback_returns_503(
    async_client: AsyncClient,
    test_user: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Gemini 503 error returns HTTP 503 immediately without retrying another model."""
    server_err = genai_errors.APIError(
        503,
        {"error": {"code": 503, "message": "Model overloaded"}},
        None,
    )
    mock_generate = AsyncMock(side_effect=server_err)
    _install_mock_gemini_client(monkeypatch, mock_generate)

    response = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 503
    assert mock_generate.await_count == 1


@pytest.mark.asyncio
async def test_analyze_invalid_gemini_json_returns_502(
    async_client: AsyncClient,
    test_user: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Malformed JSON from Gemini returns HTTP 502 without leaking raw output."""
    mock_res = MagicMock()
    mock_res.text = "Not valid JSON {{broken_output"
    mock_generate = AsyncMock(return_value=mock_res)
    _install_mock_gemini_client(monkeypatch, mock_generate)

    response = await async_client.post(
        "/clothing-items/analyze",
        headers=test_user["headers"],
        files={"image": ("shirt.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )

    assert response.status_code == 502
    assert mock_generate.await_count == 1
    detail = response.json()["detail"]
    assert "invalid response" in detail.lower()
    assert "{{broken_output" not in detail


@pytest.mark.asyncio
async def test_analyze_never_writes_to_database_or_cloudinary(
    async_client: AsyncClient,
    test_user: dict,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
):
    """Analysis endpoint never inserts clothing rows or uploads to Cloudinary."""
    mock_res = MagicMock()
    mock_res.text = json.dumps(
        {
            "is_valid_garment": True,
            "garment_name": "Beige Chino Shorts",
            "category": "Lower",
            "main_color": "Beige",
            "garment_presentation": "hanger",
            "description": "Beige chino shorts hanging on a wooden hanger.",
        }
    )
    _install_mock_gemini_client(monkeypatch, AsyncMock(return_value=mock_res))
    monkeypatch.setattr(clothing_vision_service, "_get_rembg_session", lambda: object())
    monkeypatch.setattr(
        clothing_vision_service,
        "remove",
        lambda img, session=None: _fake_rembg_cutout(img),
    )

    before_rows = await db_session.execute(
        select(ClothingItem).where(ClothingItem.user_id == test_user["user"].id)
    )
    assert len(before_rows.scalars().all()) == 0

    with patch("app.utils.files.cloudinary.uploader.upload") as mock_cloudinary_upload:
        response = await async_client.post(
            "/clothing-items/analyze",
            headers=test_user["headers"],
            files={"image": ("shorts.jpg", _make_jpeg_bytes(), "image/jpeg")},
        )

    assert response.status_code == 200
    mock_cloudinary_upload.assert_not_called()

    after_rows = await db_session.execute(
        select(ClothingItem).where(ClothingItem.user_id == test_user["user"].id)
    )
    assert len(after_rows.scalars().all()) == 0
