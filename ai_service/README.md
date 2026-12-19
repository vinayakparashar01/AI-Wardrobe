# AI Wardrobe — Standalone AI Clothing Analysis Service (`ai_service`)

This directory contains the independent FastAPI microservice responsible for AI-powered clothing image validation, attribute extraction (via Google Gemini Vision), and optional background removal (via `rembg` / ONNX Runtime).

Keeping heavy vision/ML libraries (`rembg`, `onnxruntime`, `pillow`, `numpy`, `scipy`) in this service allows the main `backend` service to remain lightweight and deploy cleanly without ONNX memory overhead.

## Responsibilities

- **Image validation:** Enforces 5 MB size limit, JPEG/PNG/WebP MIME types, extensions, magic bytes, and EXIF orientation normalization.
- **Single-call Gemini Vision analysis:** Validates whether an image contains one wardrobe item (`is_valid_garment`), detects presentation (`worn`, `flat_lay`, `hanger`, `held`, `isolated`), and extracts normalized attributes without hallucination.
- **Optional background removal:** When `ENABLE_BACKGROUND_REMOVAL=true` and `garment_presentation` is separately photographed (`flat_lay`, `hanger`, or `isolated`), runs `rembg` lazily and composites onto `#FFFFFF`. For `worn`/`held` garments or when disabled/empty-mask, preserves the original image safely.
- **Zero database or Cloudinary side effects:** Returns structured JSON + optional data URL to `backend` without persisting records or uploading assets.

## Environment Variables

Copy `.env.example` to `.env` for local development (never commit real secrets):

| Variable | Required | Default | Description |
|---|---|---|---|
| `GEMINI_API_KEY` | Yes | — | Google Gemini API key |
| `GEMINI_MODEL` | No | `gemini-3.5-flash-lite` | Primary Gemini model used for vision analysis |
| `GEMINI_FALLBACK_MODEL` | No | `gemini-3.8-flash` | Fallback Gemini model tried after primary retries fail |
| `GEMINI_TIMEOUT_SECONDS` | No | `12.0` | Timeout in seconds per Gemini API attempt |
| `GEMINI_MAX_RETRIES` | No | `2` | Maximum exponential-backoff retries per model on transient errors |
| `GEMINI_RETRY_BACKOFF_SECONDS` | No | `1.0` | Base delay in seconds for exponential backoff (`1.0s`, `2.0s`, …) |
| `AI_SERVICE_SECRET` | Yes | — | Shared secret expected in `X-AI-Service-Secret` |
| `ENABLE_BACKGROUND_REMOVAL` | No | `true` | Enable/disable `rembg` background removal |
| `REMBG_MODEL` | No | `u2netp` | `rembg` model name (`u2netp` for lower RAM usage) |
| `ALLOWED_ORIGINS` | No | `*` | Allowed CORS origins |
| `ENVIRONMENT` | No | `development` | `development` enables uvicorn reload; `production` disables it |
| `PORT` | No | `8001` | Listening port (Render injects `$PORT` automatically) |

## Service-to-Service Authentication

1. Clients send images **only** to the main `backend` (`POST /clothing-items/analyze`) with a valid user JWT (`Authorization: Bearer ...`).
2. `backend` verifies the JWT, validates the uploaded file locally, and forwards the image to `ai_service` (`POST /analyze`) over HTTP with header:
   `X-AI-Service-Secret: <AI_SERVICE_SECRET>`
3. `ai_service` verifies the header using `hmac.compare_digest` (`401` if missing, `403` if invalid, `503` if `AI_SERVICE_SECRET` is unset).
4. `AI_SERVICE_SECRET` is never exposed to the React frontend.

## Local Setup & Running

```bash
cd ai_service
uv sync
copy .env.example .env   # On macOS/Linux: cp .env.example .env
uv run python main.py
```

The service listens on `http://127.0.0.1:8001` by default, exposing:
- `GET /health`
- `POST /analyze` (protected by `X-AI-Service-Secret`)

## Running Tests

Tests mock Gemini and `rembg` so no API key or ONNX weights download are required:

```bash
cd ai_service
uv run pytest -v tests
```

## Render Deployment

Deploy this service as its own Web Service on Render:
- **Root Directory:** `ai_service`
- **Build Command:** `pip install uv && uv sync --frozen` (or `pip install .`)
- **Start Command:** `uv run python main.py` (or `uvicorn app.app:app --host 0.0.0.0 --port $PORT`)
- Set `GEMINI_API_KEY`, `AI_SERVICE_SECRET`, `ENVIRONMENT=production`, and `ENABLE_BACKGROUND_REMOVAL` (`true` if RAM allows, `false` otherwise).
- In the **main `backend` Render service**, set `AI_SERVICE_URL=https://<your-ai-service>.onrender.com` and the exact same `AI_SERVICE_SECRET`.
