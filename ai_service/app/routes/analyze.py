"""Clothing image analysis route protected by inter-service shared secret."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile, status

from app.core.auth import verify_ai_service_secret
from app.schemas.clothing_analysis import ClothingAnalysisResponse
from app.services import clothing_vision_service

router = APIRouter(tags=["AI Analysis"])


@router.post(
    "/analyze",
    response_model=ClothingAnalysisResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(verify_ai_service_secret)],
)
async def analyze_clothing_image(
    image: Annotated[UploadFile, File()],
) -> ClothingAnalysisResponse:
    """Validate and analyze one uploaded garment image via Gemini + optional rembg."""
    return await clothing_vision_service.analyze_clothing_image(image)
