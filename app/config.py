"""Application settings, loaded from environment variables / the .env file.

Nothing secret is hardcoded anywhere in the codebase; everything comes from here.
"""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "Sales Intelligence"
    environment: Literal["development", "production"] = "development"

    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db_name: str = "sales_intelligence"

    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 480

    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    cookie_secure: bool | None = None  # None = auto (secure in production)

    upload_dir: str = "uploads"
    max_upload_mb: int = 10

    # LLM provider for qualitative interpretation (optional). Blank = research runs
    # with deterministic logic only and says so in the report.
    llm_provider: str = ""  # "anthropic" | "openai" (any OpenAI-compatible endpoint)
    llm_api_key: str = ""
    llm_model: str = ""
    llm_base_url: str = ""  # optional override, e.g. for OpenAI-compatible servers
    llm_timeout_seconds: float = 60.0

    # Detailed research tools. SEARCH_PROVIDER: "tavily" (live web/news search), "simulated"
    # (clearly-labelled development data) or blank (no search; only the customer's own website is read).
    search_provider: str = ""
    search_api_key: str = ""
    website_fetch_enabled: bool = True
    research_max_searches: int = 14
    research_max_fetches: int = 8
    research_agent_timeout_seconds: float = 120.0
    research_http_timeout_seconds: float = 12.0
    website_min_interval_seconds: float = 1.0

    # Optional override of the default fit-score weights, as a JSON object, e.g.
    # FIT_SCORE_WEIGHTS={"industry_match":0.3,"company_size_match":0.3}
    fit_score_weights: dict[str, float] | None = None

    @field_validator("jwt_secret_key")
    @classmethod
    def _strong_secret(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters long")
        return v

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def secure_cookies(self) -> bool:
        return self.is_production if self.cookie_secure is None else self.cookie_secure

    @model_validator(mode="after")
    def _cookie_rules(self) -> "Settings":
        if self.is_production and not self.secure_cookies:
            raise ValueError("Secure cookies are required when ENVIRONMENT=production")
        if self.cookie_samesite == "none" and not self.secure_cookies:
            raise ValueError("COOKIE_SAMESITE=none requires secure cookies")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
