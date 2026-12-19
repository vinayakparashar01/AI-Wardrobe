# 👔 AI Wardrobe Studio

A full-stack personal wardrobe management, outfit builder, and AI-assisted styling platform built with **FastAPI (Python)** microservices, **PostgreSQL**, **Cloudinary**, **Google Gemini**, and **React (Vite)**.

---

## 🌟 Features

- **🔒 User Authentication:** Secure registration and JWT-based authentication with Argon2 password hashing.
- **👕 Wardrobe Management:** Add, filter, search, edit, and delete clothing items (`Upper`, `Lower`, `Shoes`, `Accessories`) backed by PostgreSQL and Cloudinary storage.
- **🤖 AI Clothing Image Analysis (`ai_service`):** Validates single-garment uploads via Gemini Vision, rejects invalid/multi-garment/full-outfit photos, prefills editable garment attributes, optionally removes backgrounds onto `#FFFFFF` using `rembg` for separately photographed items, and falls back to manual entry if unavailable.
- **✨ Outfit Builder & AI Stylist:** Manually build outfits or generate AI outfit recommendations tailored to occasion, season, and style using Gemini.
- **📱 Responsive UI:** Desktop sidebar, mobile drawer, camera capture & gallery upload, toast notifications, and clean loading/error states.

---

## 🏗️ Two-Service Backend Architecture

This repository houses two independent FastAPI services plus the React frontend:

```text
AI-Wardrobe/
├── backend/                  # Main Backend Service (Render Root Directory: backend)
│   ├── main.py               # Uvicorn launcher (binds 0.0.0.0:$PORT, default 8000)
│   ├── pyproject.toml        # Lightweight dependencies (NO rembg/onnxruntime)
│   ├── .env.example          # Environment template for backend
│   ├── migrations/           # Alembic PostgreSQL migrations
│   ├── tests/                # Backend test suite
│   └── app/
│       ├── app.py            # FastAPI setup, CORS & routers
│       ├── core/             # Config, JWT auth & password security
│       ├── db/               # Async SQLAlchemy engine & sessions
│       ├── models/           # ORM models (User, ClothingItem, Outfit, OutfitItem)
│       ├── routes/           # /auth, /user, /clothing-items, /outfits
│       ├── schemas/          # Pydantic request/response schemas
│       ├── services/         # Business logic, AI Stylist & ai_service HTTP proxy
│       └── utils/            # Cloudinary & storage helpers
│
├── ai_service/               # Standalone AI Clothing Analysis Service (Render Root Directory: ai_service)
│   ├── main.py               # Uvicorn launcher (binds 0.0.0.0:$PORT, default 8001)
│   ├── pyproject.toml        # Isolated AI dependencies (google-genai, pillow, rembg[cpu])
│   ├── .env.example          # Environment template for ai_service
│   ├── README.md             # Dedicated setup & deployment guide for ai_service
│   ├── tests/                # AI analysis tests (mocked Gemini & rembg)
│   └── app/
│       ├── app.py            # FastAPI app + /health
│       ├── core/             # Config & X-AI-Service-Secret authentication
│       ├── schemas/          # Validation & attribute normalization schemas
│       ├── services/         # Gemini Vision + lazy rembg pipeline
│       └── routes/           # POST /analyze endpoint
│
└── frontend/                 # React + Vite SPA (Vercel Root Directory: frontend)
```

### Responsibilities & Request Flow

| Service | Responsibilities |
|---|---|
| **`backend/`** | User accounts, JWT auth, PostgreSQL CRUD, Cloudinary uploads/deletes, AI Stylist (`ai_outfit_service`), and forwarding `POST /clothing-items/analyze` to `ai_service`. |
| **`ai_service/`** | Image format/size validation, single-call Gemini Vision garment check + attribute extraction, optional lazy `rembg` background removal. Never writes to PostgreSQL or Cloudinary. |
| **`frontend/`** | Talks **only** to `backend/`. Never communicates directly with `ai_service` and never sees `AI_SERVICE_SECRET` or `GEMINI_API_KEY`. |

**Add Clothing AI Flow & Service-to-Service Auth:**
1. User uploads or captures an image in React; `frontend` calls `POST /clothing-items/analyze` on `backend` with the user's `Authorization: Bearer <jwt>` token.
2. `backend` verifies the JWT, validates MIME/extension/magic bytes/5 MB size locally, and forwards the image to `POST {AI_SERVICE_URL}/analyze` with header `X-AI-Service-Secret: <AI_SERVICE_SECRET>`.
3. `ai_service` validates `X-AI-Service-Secret` using constant-time comparison (`hmac.compare_digest`), runs Gemini Vision (and optional `rembg` when enabled and appropriate), and returns JSON attributes + optional white-background PNG data URL.
4. `backend` returns the response to `frontend` (`503` if `ai_service` is unreachable/timed out so the UI offers retry or manual entry).
5. The user edits attributes in the form and explicitly clicks **Add to Wardrobe**, which calls `POST /clothing-items/` on `backend` to upload to Cloudinary and save to PostgreSQL.

---

## ⚙️ Environment Variables

Copy the `.env.example` inside each directory before running locally (never commit `.env` files).

### `backend/.env`
- `DATABASE_URL` — Async PostgreSQL URI (`postgresql+asyncpg://...`)
- `SECRET_KEY`, `ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES` — JWT signing configuration
- `GEMINI_API_KEY`, `GEMINI_MODEL` — Used by `backend` for AI Outfit Recommendations
- `AI_SERVICE_URL` — Base URL of `ai_service` (e.g., `http://127.0.0.1:8001` locally)
- `AI_SERVICE_SECRET` — Shared secret matching `ai_service`
- `AI_SERVICE_TIMEOUT_SECONDS` — Request timeout (default `95.0`)
- `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`, `CLOUDINARY_FOLDER` — Cloudinary image storage
- `ALLOWED_ORIGINS` — Comma-separated frontend origins
- `ENVIRONMENT`, `HOST`, `PORT`

### `ai_service/.env`
- `GEMINI_API_KEY`, `GEMINI_MODEL` (default `gemini-3.5-flash-lite`), `GEMINI_FALLBACK_MODEL` (default `gemini-3.8-flash`), `GEMINI_TIMEOUT_SECONDS` (default `12.0`), `GEMINI_MAX_RETRIES` (default `2`), `GEMINI_RETRY_BACKOFF_SECONDS` (default `1.0`)
- `AI_SERVICE_SECRET` — Must match `backend`
- `ENABLE_BACKGROUND_REMOVAL` — `true` (default) or `false` to skip `rembg` completely
- `REMBG_MODEL` — Default `u2netp`
- `ALLOWED_ORIGINS`, `ENVIRONMENT`, `PORT` (default `8001`)

---

## 🚀 Local Setup

Run **three terminals** locally:

### 1. Start `ai_service` (Port 8001)
```bash
cd ai_service
uv sync
copy .env.example .env   # Fill GEMINI_API_KEY and AI_SERVICE_SECRET
uv run python main.py
```

### 2. Start `backend` (Port 8000)
```bash
cd backend
uv sync
copy .env.example .env   # Fill DATABASE_URL, SECRET_KEY, GEMINI_API_KEY, AI_SERVICE_URL, AI_SERVICE_SECRET, CLOUDINARY_*
uv run alembic upgrade head
uv run python main.py
```

### 3. Start `frontend`
```bash
cd frontend
npm install
npm run dev
```

---

## 🧪 Running Tests & Builds

- **Main Backend (`backend/`):**
  ```bash
  cd backend
  .venv/Scripts/pytest -v tests
  ```
- **AI Analysis Service (`ai_service/`):**
  ```bash
  cd ai_service
  uv run pytest -v tests
  ```
- **Frontend Production Build:**
  ```bash
  npm --prefix frontend run build
  ```

---

## ☁️ Deploying on Render (Two Services, One Repo)

1. **Main Backend Web Service:**
   - **Root Directory:** `backend`
   - **Start Command:** `python main.py` (or `uvicorn app.app:app --host 0.0.0.0 --port $PORT`)
   - Keep existing database, JWT, Cloudinary, CORS, and Gemini env vars, and add `AI_SERVICE_URL` + `AI_SERVICE_SECRET`.
2. **AI Analysis Web Service:**
   - **Root Directory:** `ai_service`
   - **Build Command:** `pip install uv && uv sync --frozen`
   - **Start Command:** `uv run python main.py` (or `uvicorn app.app:app --host 0.0.0.0 --port $PORT`)
   - Set `GEMINI_API_KEY`, `GEMINI_MODEL`, `AI_SERVICE_SECRET` (identical to `backend`), `ENABLE_BACKGROUND_REMOVAL`, `REMBG_MODEL=u2netp`, and `ENVIRONMENT=production`.

---

## 📜 License

This project is open-source and available under the MIT License.
