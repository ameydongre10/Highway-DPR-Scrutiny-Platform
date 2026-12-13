"""Application configuration loaded strictly from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import List
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized settings for DPR SENTINEL backend and Celery workers."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "DPR SENTINEL"
    APP_ENV: str = "development"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"

    # Security & JWT
    JWT_SECRET_KEY: str = "DEV_ONLY_INSECURE_SECRET_REPLACE_BEFORE_PRODUCTION_64CHARS_MIN"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    RATE_LIMIT_LOGIN_PER_MINUTE: int = 15

    # CORS
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000,http://localhost:8080"

    # Database
    DATABASE_URL: str = "sqlite:///./data/dpr_sentinel.db"

    # Redis & Celery
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/1"
    CELERY_TASK_ALWAYS_EAGER: bool = True

    # Object Storage
    STORAGE_BACKEND: str = "local"  # "local" or "s3"
    LOCAL_STORAGE_DIR: str = "./data/blobs"
    DB_FILE_COPY_MAX_MB: int = 50  # Local storage only: keep a database copy of files up to this size (0 = off)
    S3_ENDPOINT_URL: str = "http://localhost:9000"
    S3_ACCESS_KEY: str = "minioadmin"
    S3_SECRET_KEY: str = "minioadmin"
    S3_BUCKET_NAME: str = "dpr-sentinel-blobs"
    S3_REGION: str = "us-east-1"

    # Rules & Benchmarks
    RULES_DIR: str = "./rules"
    SOR_REFERENCE_CHECK: bool = False  # The bundled rates are illustrative: enable only after loading real SoR rates
    BENCHMARKS_DIR: str = "./benchmarks"
    ENABLE_DEMO_SEED: bool = True
    ENABLE_PUBLIC_DEMO_CREDENTIALS: bool = True
    ENABLE_VIEWER_SANDBOX: bool = True
    BOOTSTRAP_ADMIN_USERNAME: str = ""
    BOOTSTRAP_ADMIN_EMAIL: str = "admin@nhai.gov.in"
    BOOTSTRAP_ADMIN_PASSWORD: str = ""

    # Upload Limits
    MAX_UPLOAD_SIZE_MB: int = 250

    # Optional Bounded Vision Assistance (air-gapped safe: off by default)
    VISION_ASSIST_ENABLED: bool = False
    VISION_API_ENDPOINT: str = ""
    VISION_API_KEY: str = ""

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip().rstrip("/") for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @field_validator("DATABASE_URL")
    @classmethod
    def normalize_database_url(cls, v: str) -> str:
        # Render / Heroku style postgres:// or postgresql:// -> SQLAlchemy psycopg v3 driver
        if v.startswith("postgres://"):
            return v.replace("postgres://", "postgresql+psycopg://", 1)
        if v.startswith("postgresql://") and "+psycopg" not in v:
            return v.replace("postgresql://", "postgresql+psycopg://", 1)
        return v

    @field_validator("JWT_SECRET_KEY")
    @classmethod
    def validate_secret_in_prod(cls, v: str, info) -> str:
        env = info.data.get("APP_ENV", "development")
        if env == "production" and ("DEV_ONLY" in v or "CHANGE_ME" in v or len(v) < 32):
            raise ValueError("Production deployment requires a strong JWT_SECRET_KEY (>=32 chars).")
        return v

    def resolve_path(self, raw_path: str) -> Path:
        p = Path(raw_path)
        if p.is_absolute():
            return p
        # Resolve relative to repo root (d:\NHAI) when running from backend/ or root
        cwd = Path.cwd()
        if (cwd / raw_path).exists() or cwd.name != "backend":
            return (cwd / raw_path).resolve()
        return (cwd.parent / raw_path).resolve()


@lru_cache
def get_settings() -> Settings:
    return Settings()
