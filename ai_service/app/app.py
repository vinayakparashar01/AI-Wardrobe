"""FastAPI application entrypoint for the standalone AI Wardrobe analysis service."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.routes.analyze import router as analyze_router

app = FastAPI(title="AI Wardrobe - Clothing Analysis Service")

cors_origins = settings.cors_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials="*" not in cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(analyze_router)


@app.get("/")
def root():
    return {"message": "AI Wardrobe Clothing Analysis Service is running"}


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "background_removal_enabled": settings.enable_background_removal,
    }
