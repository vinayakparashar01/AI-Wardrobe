"""Pydantic schemas for Gemini-powered clothing image validation and identification."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

WardrobeCategory = Literal["Upper", "Lower", "Shoes", "Accessories"]
GarmentPresentation = Literal["worn", "flat_lay", "hanger", "held", "isolated"]

_UNCERTAIN_VALUES = {
    "",
    "unknown",
    "uncertain",
    "n/a",
    "na",
    "none",
    "null",
    "not visible",
    "not identifiable",
    "cannot determine",
    "indeterminate",
    "other",
}

_CATEGORY_SYNONYMS: dict[str, WardrobeCategory] = {
    "upper": "Upper",
    "top": "Upper",
    "tops": "Upper",
    "shirt": "Upper",
    "t-shirt": "Upper",
    "tshirt": "Upper",
    "tee": "Upper",
    "polo": "Upper",
    "blouse": "Upper",
    "sweater": "Upper",
    "hoodie": "Upper",
    "sweatshirt": "Upper",
    "jacket": "Upper",
    "coat": "Upper",
    "blazer": "Upper",
    "cardigan": "Upper",
    "outerwear": "Upper",
    "kurta": "Upper",
    "dress": "Upper",
    "lower": "Lower",
    "bottom": "Lower",
    "bottoms": "Lower",
    "pants": "Lower",
    "trousers": "Lower",
    "jeans": "Lower",
    "denim": "Lower",
    "shorts": "Lower",
    "skirt": "Lower",
    "leggings": "Lower",
    "joggers": "Lower",
    "sweatpants": "Lower",
    "chinos": "Lower",
    "shoes": "Shoes",
    "shoe": "Shoes",
    "footwear": "Shoes",
    "sneakers": "Shoes",
    "sneaker": "Shoes",
    "boots": "Shoes",
    "boot": "Shoes",
    "sandals": "Shoes",
    "loafers": "Shoes",
    "heels": "Shoes",
    "flats": "Shoes",
    "accessories": "Accessories",
    "accessory": "Accessories",
    "bag": "Accessories",
    "handbag": "Accessories",
    "backpack": "Accessories",
    "belt": "Accessories",
    "hat": "Accessories",
    "cap": "Accessories",
    "beanie": "Accessories",
    "watch": "Accessories",
    "scarf": "Accessories",
    "sunglasses": "Accessories",
    "glasses": "Accessories",
    "jewelry": "Accessories",
    "tie": "Accessories",
    "wallet": "Accessories",
}

_PRESENTATION_SYNONYMS: dict[str, GarmentPresentation] = {
    "worn": "worn",
    "worn_by_person": "worn",
    "on_person": "worn",
    "being_worn": "worn",
    "flat_lay": "flat_lay",
    "flat-lay": "flat_lay",
    "flat lay": "flat_lay",
    "flatlay": "flat_lay",
    "laid_flat": "flat_lay",
    "laid flat": "flat_lay",
    "hanger": "hanger",
    "on_hanger": "hanger",
    "on a hanger": "hanger",
    "hanging": "hanger",
    "held": "held",
    "held_in_hands": "held",
    "held in hands": "held",
    "holding": "held",
    "isolated": "isolated",
    "standalone": "isolated",
    "separate": "isolated",
    "product": "isolated",
    "product_photo": "isolated",
}


def _normalize_optional_text(value: object) -> str | None:
    """Normalize blank or uncertain markers returned by AI models into None."""
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() in _UNCERTAIN_VALUES:
        return None
    return text


def _normalize_optional_string_list(value: object) -> list[str] | None:
    """Normalize a string or sequence of strings, filtering uncertain markers."""
    if value is None:
        return None
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",")]
    elif isinstance(value, (list, tuple, set)):
        items = [str(item).strip() for item in value if item is not None]
    else:
        return None

    cleaned = [item for item in items if item.lower() not in _UNCERTAIN_VALUES]
    return cleaned or None


class ClothingAnalysisAttributes(BaseModel):
    """Structured garment attributes extracted by Gemini Vision."""

    garment_name: str | None = Field(
        default=None,
        description="Concise natural-language name for the single target wardrobe item.",
    )
    category: WardrobeCategory | None = Field(
        default=None,
        description="Wardrobe category (Upper, Lower, Shoes, Accessories) or null if uncertain.",
    )
    main_color: str | None = Field(
        default=None,
        description="Primary visible color of the target garment, or null if uncertain.",
    )
    secondary_colors: list[str] | None = Field(
        default=None,
        description="Visible secondary or accent colors, or null if solid or uncertain.",
    )
    pattern: str | None = Field(
        default=None,
        description="Observed pattern or print (e.g., solid, striped, plaid), or null.",
    )
    fit: str | None = Field(
        default=None,
        description="Visual cut or fit (e.g., regular, slim, relaxed, oversized), or null.",
    )
    sleeve_length: str | None = Field(
        default=None,
        description="Sleeve length if applicable and visible (e.g., short, long, sleeveless), or null.",
    )
    neckline: str | None = Field(
        default=None,
        description="Neckline or collar style if applicable and visible, or null.",
    )
    material: str | None = Field(
        default=None,
        description="Fabric or material only when visually identifiable (e.g., denim, knit), else null.",
    )
    distinctive_details: list[str] | None = Field(
        default=None,
        description="Clearly visible details (e.g., chest pocket, zipper, contrast stitching), or null.",
    )
    description: str | None = Field(
        default=None,
        description="Short natural-language description of the target garment.",
    )
    garment_presentation: GarmentPresentation | None = Field(
        default=None,
        description="How the garment appears: worn, flat_lay, hanger, held, or isolated.",
    )

    @field_validator("category", mode="before")
    @classmethod
    def normalize_category(cls, value: object) -> WardrobeCategory | None:
        cleaned = _normalize_optional_text(value)
        if cleaned is None:
            return None
        return _CATEGORY_SYNONYMS.get(cleaned.lower())

    @field_validator("garment_presentation", mode="before")
    @classmethod
    def normalize_presentation(cls, value: object) -> GarmentPresentation | None:
        cleaned = _normalize_optional_text(value)
        if cleaned is None:
            return None
        normalized_key = cleaned.lower().replace("-", "_").replace(" ", "_")
        return _PRESENTATION_SYNONYMS.get(normalized_key) or _PRESENTATION_SYNONYMS.get(cleaned.lower())

    @field_validator(
        "garment_name",
        "main_color",
        "pattern",
        "fit",
        "sleeve_length",
        "neckline",
        "material",
        "description",
        mode="before",
    )
    @classmethod
    def normalize_text_fields(cls, value: object) -> str | None:
        return _normalize_optional_text(value)

    @field_validator("secondary_colors", "distinctive_details", mode="before")
    @classmethod
    def normalize_list_fields(cls, value: object) -> list[str] | None:
        return _normalize_optional_string_list(value)


class GeminiClothingAnalysisResult(ClothingAnalysisAttributes):
    """Single-call Gemini Vision structured JSON schema combining validation and identification."""

    is_valid_garment: bool = Field(
        description=(
            "True if the image clearly features ONE target clothing item (worn, flat-lay, "
            "on a hanger, held, or a pair of shoes). False for full outfit showcases, "
            "multiple separate garments to add together, landscapes, animals, unrelated "
            "objects, or unclear photos."
        )
    )
    rejection_reason: str | None = Field(
        default=None,
        description="Clear, polite reason explaining why the image was rejected; null when valid.",
    )

    @field_validator("rejection_reason", mode="before")
    @classmethod
    def normalize_rejection_reason(cls, value: object) -> str | None:
        return _normalize_optional_text(value)

    @model_validator(mode="after")
    def enforce_consistency(self) -> "GeminiClothingAnalysisResult":
        if self.is_valid_garment:
            self.rejection_reason = None
        else:
            self.garment_name = None
            self.category = None
            self.main_color = None
            self.secondary_colors = None
            self.pattern = None
            self.fit = None
            self.sleeve_length = None
            self.neckline = None
            self.material = None
            self.distinctive_details = None
            self.description = None
            self.garment_presentation = None
        return self


class ClothingAnalysisResponse(BaseModel):
    """API response returned by POST /analyze (and forwarded by main backend)."""

    is_valid_garment: bool = Field(
        description="Whether the uploaded photo represents one valid clothing item."
    )
    rejection_reason: str | None = Field(
        default=None,
        description="User-facing explanation if invalid; null if valid.",
    )
    processed_image: str | None = Field(
        default=None,
        description=(
            "Data URL (data:image/png;base64,...) of the isolated garment on a clean white "
            "background when background removal succeeded; null when original image should be preserved."
        ),
    )
    background_removed: bool = Field(
        default=False,
        description="True only when rembg successfully isolated the garment onto a white background.",
    )
    background_notice: str | None = Field(
        default=None,
        description="Clear explanation when the original image is preserved instead of a cutout.",
    )
    attributes: ClothingAnalysisAttributes | None = Field(
        default=None,
        description="AI-detected garment details; null when rejected.",
    )

    @model_validator(mode="after")
    def enforce_response_consistency(self) -> "ClothingAnalysisResponse":
        if not self.is_valid_garment:
            self.processed_image = None
            self.background_removed = False
            self.background_notice = None
            self.attributes = None
        else:
            self.rejection_reason = None
            if not self.background_removed:
                self.processed_image = None
        return self
