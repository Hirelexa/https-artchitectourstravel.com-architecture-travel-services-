from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, AliasChoices
import os

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = Field(
        default_factory=lambda: os.getenv("TOURS_DATABASE_URL", "postgresql+psycopg2://postgres:akarsh123@localhost:5432/architectural_canvas"),
        validation_alias=AliasChoices("tours_database_url", "database_url")
    )


    cloudinary_cloud_name: str = ""
    cloudinary_api_key: str = ""
    cloudinary_api_secret: str = ""

    cors_origins: str = "http://localhost:3000,http://localhost:5173,http://localhost:5174,http://localhost:5175"

    inquiry_rate_limit_max: int = 5
    inquiry_rate_limit_window_seconds: int = 60

    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_secure: bool = False
    smtp_user: str | None = None
    smtp_pass: str | None = None
    smtp_from: str | None = None

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
