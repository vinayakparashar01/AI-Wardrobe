"""Environment settings for the standalone AI clothing analysis service."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_fallback_model: str = "gemini-3.8-flash"
    gemini_timeout_seconds: float = 12.0
    gemini_max_retries: int = 2
    gemini_retry_backoff_seconds: float = 1.0

    ai_service_secret: str = ""
    enable_background_removal: bool = True
    rembg_model: str = "u2netp"
    allowed_origins: str = "*"

    @property
    def cors_origins(self) -> list[str]:
        if not self.allowed_origins or self.allowed_origins.strip() == "*":
            return ["*"]
        return [
            origin.strip()
            for origin in self.allowed_origins.split(",")
            if origin.strip()
        ]


settings = Settings()
