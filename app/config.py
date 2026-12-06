"""Application configuration loaded from environment variables and .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    """Immutable application settings."""

    app_name: str
    app_env: str
    app_actor: str
    database_url: str
    context_doc_path: Path

    @classmethod
    def from_env(cls) -> Settings:
        """Build Settings from environment variables."""
        db_user = os.getenv("DB_USER", "billing_user")
        db_pass = os.getenv("DB_PASSWORD", "billing_pass")
        db_host = os.getenv("DB_HOST", "127.0.0.1")
        db_port = os.getenv("DB_PORT", "3306")
        db_name = os.getenv("DB_NAME", "billing_point")
        default_url = (
            f"mysql+pymysql://{db_user}:{db_pass}@{db_host}:{db_port}/{db_name}?charset=utf8mb4"
        )
        return cls(
            app_name=os.getenv("APP_NAME", "Billing Point"),
            app_env=os.getenv("APP_ENV", "development"),
            app_actor=os.getenv("APP_ACTOR", "admin"),
            database_url=os.getenv("DATABASE_URL", default_url),
            context_doc_path=ROOT_DIR / "CONTEXT.md",
        )


settings = Settings.from_env()
