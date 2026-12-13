from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    database_path: str = "./data/hirex.sqlite3"
    public_base_url: str | None = None
    secret_key: str = Field(default="", min_length=0)
    gemini_api_key: str | None = None
    gemini_live_model: str = "gemini-3.1-flash-live-preview"
    gemini_evaluation_model: str = "gemini-3.8-flash"
    exotel_account_sid: str | None = None
    exotel_api_key: str | None = None
    exotel_api_token: str | None = None
    exotel_caller_id: str | None = None
    exotel_api_base: str = "https://api.in.exotel.com"
    exotel_sample_rate: int = 8000


@lru_cache
def get_settings() -> Settings:
    return Settings()
