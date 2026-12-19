"""Gemini Vision + optional rembg processing service for AI-powered clothing upload."""

import asyncio
import base64
import ctypes
import gc
import logging
import os
import sys
import threading
import time
from io import BytesIO
from pathlib import Path

import httpx
from fastapi import HTTPException, UploadFile, status
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import ValidationError

try:
    import psutil
except ImportError:
    psutil = None

from app.core.config import settings
from app.schemas.clothing_analysis import (
    ClothingAnalysisAttributes,
    ClothingAnalysisResponse,
    GeminiClothingAnalysisResult,
)

logger = logging.getLogger(__name__)

MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp", "image/jpg"}
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}

_REMBG_LOCK = threading.Lock()
_rembg_session = None
_rembg_session_model: str | None = None

_REMBG_SEMAPHORE = asyncio.Semaphore(1)

_MAX_SIDE = 1024
_HTTP_422 = 422

_SEPARATE_PRESENTATIONS = {"flat_lay", "hanger", "isolated"}

_PROCESSED_PNG_TARGET_BYTES = int(MAX_IMAGE_SIZE_BYTES * 0.9)
_MIN_FOREGROUND_PIXEL_RATIO = 0.01
_MAX_FOREGROUND_PIXEL_RATIO = 0.985

_ANALYSIS_PROMPT = """You are an AI wardrobe assistant analyzing a photo that a user wants to add as ONE clothing item in their digital wardrobe.

Perform validation, presentation classification, and garment attribute extraction in one pass.

1. VALIDATION RULES (One image = ONE wardrobe item):
ACCEPT (is_valid_garment = true):
- A single garment photographed separately (laid flat, on a hanger, or isolated product shot).
- A single garment held in someone's hands.
- A pair of shoes (counts as ONE wardrobe item).
- A single target garment WORN by a person (for example, a T-shirt worn by a person, jeans worn by a person, or a jacket worn by a person). IMPORTANT: Do NOT reject an image merely because the person is also wearing ordinary pants, shoes, or accessories; identify the ONE main focal garment the user clearly intends to catalog.

REJECT (is_valid_garment = false):
- Full outfit showcase photographs intended to catalog an entire multi-piece outfit as one entry.
- Multiple separate unattached garments laid out together intended to be added simultaneously.
- Landscapes, scenery, animals, food, furniture, electronics, memes, text screenshots, or unrelated objects.
- Unclear, pitch-dark, heavily blurred, or cropped images where no target garment can be reliably identified.

If rejected: set is_valid_garment = false, write a polite, clear rejection_reason explaining why, and leave all garment attributes null.

2. PRESENTATION CLASSIFICATION (only when valid):
Set garment_presentation to one of:
- "worn": garment is worn on a person's body.
- "flat_lay": garment is laid flat on a bed, floor, or table.
- "hanger": garment is hanging on a hanger or rack.
- "held": garment is held in someone's hands.
- "isolated": clean standalone/product shot of the single garment.

3. GARMENT IDENTIFICATION RULES (only when valid):
Analyze the garment independently from visual evidence. Return null for any uncertain or inapplicable attribute—never invent or hallucinate details.
- garment_name: concise natural-language name (e.g., "Navy Zip-Up Hoodie", "Light Wash Straight Jeans").
- category: MUST map to one of "Upper", "Lower", "Shoes", "Accessories", or null if uncertain.
- main_color: primary visible color of the target garment.
- secondary_colors: distinct secondary/accent colors, or null if solid or uncertain.
- pattern: visible pattern/print (e.g., "solid", "striped", "plaid", "graphic print"), or null.
- fit: visual cut/fit (e.g., "regular", "slim", "relaxed", "oversized"), or null when unclear or inapplicable (like shoes/accessories).
- sleeve_length: for upper garments when visible (e.g., "short", "long", "sleeveless"), otherwise null.
- neckline: for upper garments when visible (e.g., "crew neck", "v-neck", "collared", "hooded"), otherwise null.
- material: ONLY when clearly identifiable from texture (e.g., "denim", "leather", "knit"), otherwise null.
- distinctive_details: list of clearly visible physical features (e.g., ["chest pocket", "metal zipper"]), or null.
- description: accurate 1-2 sentence natural-language description of the target garment.

Return ONLY valid JSON matching the requested schema."""


def validate_image_file(image: UploadFile) -> None:
    """Validate uploaded image MIME type, extension, size (<= 5 MB), and magic bytes."""
    content_type = (image.content_type or "").lower().strip()

    if not content_type or not content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only image files are allowed",
        )

    if content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported image format. Allowed formats are JPEG, PNG, and WebP.",
        )

    if image.filename:
        ext = Path(image.filename).suffix.lower()
        if ext and ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"Unsupported file extension '{ext}'. Allowed formats are JPEG, PNG, and WebP.",
            )

    file_obj = image.file
    file_obj.seek(0, os.SEEK_END)
    size = file_obj.tell()
    file_obj.seek(0)

    if size == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded image file is empty.",
        )

    if size > MAX_IMAGE_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="File size exceeds the 5 MB limit.",
        )

    header = file_obj.read(16)
    file_obj.seek(0)

    is_jpeg = header.startswith(b"\xff\xd8\xff")
    is_png = header.startswith(b"\x89PNG\r\n\x1a\n")
    is_webp = (
        header.startswith(b"RIFF") and len(header) >= 12 and header[8:12] == b"WEBP"
    )

    if not (is_jpeg or is_png or is_webp):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid image content. File signature does not match JPEG, PNG, or WebP.",
        )


def _get_rembg_session():
    """Lazily initialize and cache the configured rembg ONNX Runtime session."""
    global _rembg_session, _rembg_session_model

    model_name = settings.rembg_model or "u2netp"
    if _rembg_session is None or _rembg_session_model != model_name:
        with _REMBG_LOCK:
            if _rembg_session is None or _rembg_session_model != model_name:
                import onnxruntime as ort

                opts = ort.SessionOptions()
                opts.enable_cpu_mem_arena = False
                opts.enable_mem_pattern = False
                opts.intra_op_num_threads = 1
                opts.inter_op_num_threads = 1

                if model_name == "u2netp":
                    from rembg.sessions.u2netp import U2netpSession

                    _rembg_session = U2netpSession(
                        model_name,
                        opts,
                        ["CPUExecutionProvider"],
                    )
                else:
                    from rembg import new_session

                    _rembg_session = new_session(
                        model_name,
                        sess_opts=opts,
                        providers=["CPUExecutionProvider"],
                    )
                _rembg_session_model = model_name

    return _rembg_session


def _decode_and_orient_image(raw_bytes: bytes) -> Image.Image:
    """Decode raw bytes into a bounded PIL image with EXIF orientation corrected."""
    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            transposed = ImageOps.exif_transpose(img)
            target_mode = "RGBA" if transposed.mode in ("RGBA", "LA", "PA") else "RGB"
            result = transposed.convert(target_mode)
            result.thumbnail((_MAX_SIDE, _MAX_SIDE), Image.Resampling.LANCZOS)
            return result

    except (UnidentifiedImageError, OSError, ValueError) as exc:
        logger.warning("Could not decode uploaded image bytes: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not decode image file. Please upload a valid JPEG, PNG, or WebP image.",
        ) from exc


def _encode_pil_to_jpeg_bytes(image: Image.Image) -> bytes:
    """Encode an EXIF-oriented PIL image to JPEG bytes for Gemini Vision input."""
    buffer = BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


def _encode_pil_to_png_base64(image: Image.Image) -> str:
    """Encode an RGB PIL image as PNG base64, scaling down only if exceeding upload limits."""
    working = image.convert("RGB")

    while True:
        buffer = BytesIO()
        working.save(buffer, format="PNG", optimize=True)
        png_bytes = buffer.getvalue()

        if len(png_bytes) <= _PROCESSED_PNG_TARGET_BYTES or min(working.size) <= 256:
            return base64.b64encode(png_bytes).decode("ascii")

        new_size = (
            max(256, int(working.width * 0.8)),
            max(256, int(working.height * 0.8)),
        )
        working = working.resize(new_size, Image.Resampling.LANCZOS)


def _strip_json_markdown_fences(raw_text: str) -> str:
    """Strip optional markdown code fences around JSON output."""
    cleaned = raw_text.strip()

    if cleaned.startswith("```"):
        lines = cleaned.splitlines()

        if lines and lines[0].startswith("```"):
            lines = lines[1:]

        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]

        cleaned = "\n".join(lines).strip()

    return cleaned


def _remove_background_to_white_sync(image: Image.Image) -> Image.Image:
    """Remove background with rembg and composite garment onto pure white (#FFFFFF)."""
    import numpy as np
    from rembg import remove

    session = _get_rembg_session()
    cutout = remove(image, session=session)

    if not isinstance(cutout, Image.Image):
        cutout = Image.open(BytesIO(cutout))

    cutout_rgba = cutout.convert("RGBA")
    del cutout

    alpha = np.asarray(cutout_rgba.getchannel("A"))
    total_pixels = alpha.size

    if total_pixels == 0:
        raise ValueError("Cutout image contains zero pixels.")

    foreground_ratio = float(np.count_nonzero(alpha > 20)) / float(total_pixels)
    del alpha

    if foreground_ratio < _MIN_FOREGROUND_PIXEL_RATIO:
        raise ValueError("Foreground garment mask is empty after background removal.")

    if foreground_ratio > _MAX_FOREGROUND_PIXEL_RATIO:
        raise ValueError(
            "Background removal did not isolate a distinct foreground region."
        )

    white_bg = Image.new("RGBA", cutout_rgba.size, (255, 255, 255, 255))
    composited = Image.alpha_composite(white_bg, cutout_rgba)
    result = composited.convert("RGB")

    del white_bg, composited, cutout_rgba
    gc.collect()

    return result


def _is_retryable_gemini_exception(exc: Exception) -> bool:
    """Return True for transient Gemini API errors and network timeouts."""
    if isinstance(
        exc,
        (
            asyncio.TimeoutError,
            TimeoutError,
            httpx.TimeoutException,
            httpx.TransportError,
            ConnectionError,
            OSError,
        ),
    ):
        return True

    if isinstance(exc, genai_errors.APIError):
        code = exc.code or 0
        return code in (408, 429) or 500 <= code < 600

    return False


def _should_fallback_on_gemini_exception(exc: Exception) -> bool:
    """Return True when primary model failure should fall back to the secondary model."""
    if _is_retryable_gemini_exception(exc):
        return True
    if isinstance(exc, genai_errors.APIError) and exc.code == 404:
        return True
    return False


def _describe_gemini_exception(exc: Exception) -> str:
    """Return a concise, secret-free failure reason string for logging."""
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException)):
        return f"timeout after {settings.gemini_timeout_seconds:.1f}s ({type(exc).__name__})"
    if isinstance(exc, genai_errors.APIError):
        status_label = f" ({exc.status})" if exc.status else ""
        detail = (exc.message or str(exc)).strip()
        return f"HTTP {exc.code}{status_label}: {detail}"
    return f"{type(exc).__name__}: {exc}"


def _thinking_config_for_model(model_name: str) -> dict[str, object]:
    """Return a model-compatible thinking_config for Gemini Vision requests."""
    normalized = model_name.strip().lower().removeprefix("models/")

    # Legacy Gemini 2.5 models use numeric thinking_budget instead of thinking_level.
    if normalized.startswith("gemini-2.5"):
        return {"thinking_budget": 0}

    # Gemini 3.8 Flash rejects MINIMAL; use LOW for fast structured extraction.
    if normalized.startswith("gemini-3.8"):
        return {"thinking_level": "LOW"}

    # Gemini 3.x Flash-Lite models support MINIMAL thinking level.
    if "flash-lite" in normalized:
        return {"thinking_level": "MINIMAL"}

    return {"thinking_level": "LOW"}


def _http_exception_for_gemini_failure(exc: Exception) -> HTTPException:
    """Map the terminal Gemini failure to a safe client-facing HTTPException."""
    if isinstance(exc, HTTPException):
        return exc

    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException)):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI image analysis timed out. Please retry or continue with manual entry.",
        )

    if isinstance(exc, genai_errors.APIError):
        if exc.code == 429:
            return HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Gemini AI quota limit reached. Please try again shortly or continue with manual entry.",
            )
        if exc.code == 408:
            return HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI image analysis timed out. Please retry or continue with manual entry.",
            )
        if exc.code == 404 or 500 <= (exc.code or 0) < 600:
            return HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Gemini AI service is currently unavailable. Please retry or continue with manual entry.",
            )
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI vision service could not process this image. Please try another photo or enter details manually.",
        )

    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="AI vision service is currently unavailable. Please retry or continue with manual entry.",
    )


def _parse_gemini_response(response: object) -> GeminiClothingAnalysisResult:
    """Validate and parse Gemini Vision structured JSON output."""
    raw_text = getattr(response, "text", None)

    if not isinstance(raw_text, str) or not raw_text.strip():
        logger.error("Gemini vision returned empty response text.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI vision service returned an empty response. Please try again or enter details manually.",
        )

    try:
        cleaned_json = _strip_json_markdown_fences(raw_text)
        return GeminiClothingAnalysisResult.model_validate_json(cleaned_json)
    except (ValidationError, ValueError) as exc:
        logger.error("Failed to parse Gemini clothing analysis JSON: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI vision service returned an invalid response. Please try again or enter details manually.",
        ) from exc


async def _call_gemini_model_with_retries(
    client: genai.Client,
    model_name: str,
    role: str,
    image_part: types.Part,
) -> GeminiClothingAnalysisResult:
    """Call a specific Gemini model with bounded exponential-backoff retries on transient errors."""
    max_retries = max(0, settings.gemini_max_retries)
    max_attempts = 1 + max_retries
    base_backoff = max(0.0, settings.gemini_retry_backoff_seconds)

    thinking_config = _thinking_config_for_model(model_name)

    for attempt in range(1, max_attempts + 1):
        started = time.perf_counter()
        try:
            response = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=model_name,
                    contents=[_ANALYSIS_PROMPT, image_part],
                    config={
                        "response_mime_type": "application/json",
                        "response_schema": GeminiClothingAnalysisResult,
                        "thinking_config": thinking_config,
                    },
                ),
                timeout=settings.gemini_timeout_seconds,
            )
            elapsed = time.perf_counter() - started
            parsed = _parse_gemini_response(response)
            logger.info(
                "Gemini vision succeeded (model=%s, role=%s, attempt=%d/%d, response_time=%.2fs)",
                model_name,
                role,
                attempt,
                max_attempts,
                elapsed,
            )
            return parsed

        except HTTPException as exc:
            elapsed = time.perf_counter() - started
            logger.warning(
                "Gemini vision response invalid (model=%s, role=%s, attempt=%d/%d, response_time=%.2fs, reason=%s)",
                model_name,
                role,
                attempt,
                max_attempts,
                elapsed,
                exc.detail,
            )
            raise

        except Exception as exc:
            elapsed = time.perf_counter() - started
            reason = _describe_gemini_exception(exc)
            retryable = _is_retryable_gemini_exception(exc)

            if retryable and attempt < max_attempts:
                delay = base_backoff * (2 ** (attempt - 1))
                logger.warning(
                    "Gemini vision attempt failed; retrying in %.2fs (model=%s, role=%s, attempt=%d/%d, response_time=%.2fs, reason=%s)",
                    delay,
                    model_name,
                    role,
                    attempt,
                    max_attempts,
                    elapsed,
                    reason,
                )
                if delay > 0:
                    await asyncio.sleep(delay)
                continue

            logger.warning(
                "Gemini vision attempt failed (model=%s, role=%s, attempt=%d/%d, response_time=%.2fs, retryable=%s, reason=%s)",
                model_name,
                role,
                attempt,
                max_attempts,
                elapsed,
                retryable,
                reason,
            )
            raise

    raise RuntimeError("Unreachable Gemini retry loop exit")


async def _analyze_with_gemini(image_bytes: bytes) -> GeminiClothingAnalysisResult:
    """Analyze clothing image using primary Gemini model with retries and fallback model."""
    if not settings.gemini_api_key or settings.gemini_api_key.startswith("your-"):
        logger.error("Gemini API key is not configured.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI vision service is currently unavailable. Please enter details manually.",
        )

    client = genai.Client(api_key=settings.gemini_api_key)
    image_part = types.Part.from_bytes(data=image_bytes, mime_type="image/jpeg")

    primary_model = (settings.gemini_model or "").strip() or "gemini-3.5-flash-lite"
    fallback_model = (settings.gemini_fallback_model or "").strip()

    try:
        return await _call_gemini_model_with_retries(
            client, primary_model, "primary", image_part
        )
    except HTTPException:
        raise
    except Exception as primary_exc:
        if not _should_fallback_on_gemini_exception(primary_exc):
            logger.error(
                "Primary Gemini model %s failed with configuration/API validation error: %s",
                primary_model,
                _describe_gemini_exception(primary_exc),
            )
            raise _http_exception_for_gemini_failure(primary_exc) from primary_exc

        if not fallback_model or fallback_model == primary_model:
            raise _http_exception_for_gemini_failure(primary_exc) from primary_exc

        logger.warning(
            "Primary Gemini model %s failed (%s); falling back to %s",
            primary_model,
            _describe_gemini_exception(primary_exc),
            fallback_model,
        )

        try:
            return await _call_gemini_model_with_retries(
                client, fallback_model, "fallback", image_part
            )
        except HTTPException:
            raise
        except Exception as fallback_exc:
            reason = _describe_gemini_exception(fallback_exc)
            if not _is_retryable_gemini_exception(fallback_exc):
                logger.error(
                    "Fallback Gemini model %s failed with configuration/API validation error: %s",
                    fallback_model,
                    reason,
                )
            else:
                logger.error(
                    "Fallback Gemini model %s failed after exhausting retries: %s",
                    fallback_model,
                    reason,
                )
            raise _http_exception_for_gemini_failure(fallback_exc) from fallback_exc


async def _try_safe_background_removal(
    oriented_image: Image.Image,
    presentation: str | None,
) -> tuple[str | None, bool, str | None]:
    """Run rembg only when enabled and for separately photographed garments."""
    if not settings.enable_background_removal:
        return (
            None,
            False,
            "Background removal is disabled. Original image will be preserved.",
        )

    if presentation not in _SEPARATE_PRESENTATIONS:
        if presentation == "worn":
            notice = "Original image preserved because the garment is worn by a person."
        elif presentation == "held":
            notice = "Original image preserved because the garment is held in someone's hands."
        else:
            notice = "Original image preserved because garment isolation could not be confirmed."

        return None, False, notice

    try:
        async with _REMBG_SEMAPHORE:
            processed_pil = await asyncio.to_thread(
                _remove_background_to_white_sync,
                oriented_image,
            )

            processed_b64 = await asyncio.to_thread(
                _encode_pil_to_png_base64,
                processed_pil,
            )

            del processed_pil

        return f"data:image/png;base64,{processed_b64}", True, None

    except Exception as exc:
        logger.warning("Background removal fell back to original image: %s", exc)

        return (
            None,
            False,
            "Original image preserved because background removal could not cleanly isolate the garment.",
        )


def _get_windows_rss_mb() -> float | None:
    """Return current process WorkingSetSize in MB on Windows via kernel32."""
    from ctypes import wintypes

    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.K32GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_ProcessMemoryCounters),
        wintypes.DWORD,
    ]
    kernel32.K32GetProcessMemoryInfo.restype = wintypes.BOOL

    counters = _ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    handle = kernel32.GetCurrentProcess()
    if not kernel32.K32GetProcessMemoryInfo(
        handle, ctypes.byref(counters), counters.cb
    ):
        return None
    return counters.WorkingSetSize / (1024 * 1024)


def _get_process_rss_mb() -> float | None:
    """Return current process RSS in MB using psutil when available, else stdlib."""
    if psutil is not None:
        try:
            return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
        except Exception:
            return None

    try:
        with open("/proc/self/statm", encoding="utf-8") as statm:
            fields = statm.read().split()
        if len(fields) >= 2:
            return (int(fields[1]) * os.sysconf("SC_PAGE_SIZE")) / (1024 * 1024)
    except (OSError, ValueError, AttributeError):
        pass

    if os.name == "nt":
        try:
            return _get_windows_rss_mb()
        except Exception:
            return None

    try:
        import resource

        max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        divisor = 1024 * 1024 if sys.platform == "darwin" else 1024
        return max_rss / divisor
    except Exception:
        return None


def _log_memory_usage(stage: str) -> None:
    """Log current process RSS memory usage in MB for a workflow stage."""
    rss_mb = _get_process_rss_mb()
    if rss_mb is None:
        logger.info("Memory usage %s: unavailable", stage)
        return
    logger.info("Memory usage %s: %.1f MB", stage, rss_mb)


async def analyze_clothing_image(image: UploadFile) -> ClothingAnalysisResponse:
    """Validate an uploaded image, analyze with Gemini, and optionally remove background."""
    _log_memory_usage("at start of image analysis")
    validate_image_file(image)

    raw_bytes = await image.read()
    await image.seek(0)

    oriented_image = await asyncio.to_thread(
        _decode_and_orient_image,
        raw_bytes,
    )
    del raw_bytes

    gemini_bytes = await asyncio.to_thread(
        _encode_pil_to_jpeg_bytes,
        oriented_image,
    )

    analysis = await _analyze_with_gemini(gemini_bytes)
    _log_memory_usage("after Gemini")
    del gemini_bytes

    if not analysis.is_valid_garment:
        reason = (
            analysis.rejection_reason
            or "Please upload a clear photo showing one clothing item to add to your wardrobe."
        )

        raise HTTPException(
            status_code=_HTTP_422,
            detail=reason,
        )

    (
        processed_image,
        background_removed,
        background_notice,
    ) = await _try_safe_background_removal(
        oriented_image,
        analysis.garment_presentation,
    )
    _log_memory_usage("after background removal")

    attributes = ClothingAnalysisAttributes.model_validate(analysis.model_dump())

    return ClothingAnalysisResponse(
        is_valid_garment=True,
        rejection_reason=None,
        processed_image=processed_image,
        background_removed=background_removed,
        background_notice=background_notice,
        attributes=attributes,
    )
