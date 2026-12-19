import json
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, ValidationError

from app.schemas.clothing_analysis import ClothingAnalysisAttributes


def normalize_ai_details(raw: object) -> dict[str, Any] | None:
    """Parse and normalize optional AI clothing analysis attributes into a JSON-ready dict."""
    if raw is None:
        return None

    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped or stripped.lower() == "null":
            return None
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError("ai_details must be valid JSON.") from exc
    elif isinstance(raw, BaseModel):
        parsed = raw.model_dump()
    elif isinstance(raw, dict):
        parsed = raw
    else:
        raise ValueError("ai_details must be a JSON object.")

    if parsed is None:
        return None
    if not isinstance(parsed, dict):
        raise ValueError("ai_details must be a JSON object.")

    known_fields = set(ClothingAnalysisAttributes.model_fields)
    known_input = {key: value for key, value in parsed.items() if key in known_fields}

    try:
        normalized_model = ClothingAnalysisAttributes.model_validate(known_input)
    except ValidationError as exc:
        raise ValueError("Invalid ai_details payload.") from exc

    normalized = normalized_model.model_dump(exclude_none=True)

    for key, value in parsed.items():
        if key not in known_fields and value is not None:
            if isinstance(value, str):
                trimmed = value.strip()
                if trimmed:
                    normalized[key] = trimmed
            else:
                normalized[key] = value

    return normalized or None


class ClothingItemCreate(BaseModel):
    name: str
    category: str
    color: str
    ai_details: dict[str, Any] | None = None


class ClothingItemResponse(BaseModel):
    id: UUID
    user_id: UUID
    name: str
    category: str
    color: str
    image_url: str | None
    ai_details: dict[str, Any] | None = None

    model_config = ConfigDict(from_attributes=True)
