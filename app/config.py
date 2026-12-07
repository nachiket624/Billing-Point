"""Application configuration loaded from environment variables and .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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


def get_db_config() -> dict[str, str]:
    """Return parsed database configuration fields from environment / .env."""
    load_dotenv(ROOT_DIR / ".env", override=True)
    url = os.getenv("DATABASE_URL", settings.database_url)
    is_sqlite = url.startswith("sqlite")
    sqlite_path = url.replace("sqlite:///", "", 1) if is_sqlite else "billing_point.db"
    return {
        "db_type": "SQLite" if is_sqlite else "MySQL",
        "db_host": os.getenv("DB_HOST", "127.0.0.1"),
        "db_port": os.getenv("DB_PORT", "3306"),
        "db_name": os.getenv("DB_NAME", "billing_point"),
        "db_user": os.getenv("DB_USER", "billing_user"),
        "db_password": os.getenv("DB_PASSWORD", ""),
        "sqlite_path": sqlite_path,
        "database_url": url,
    }


def build_database_url(
    *,
    db_type: str,
    db_host: str = "127.0.0.1",
    db_port: str = "3306",
    db_name: str = "billing_point",
    db_user: str = "billing_user",
    db_password: str = "",
    sqlite_path: str = "billing_point.db",
) -> str:
    """Build a SQLAlchemy database URL from UI fields."""
    if db_type.lower().startswith("sqlite"):
        path = (sqlite_path or "billing_point.db").strip()
        return f"sqlite:///{path}"
    host = (db_host or "127.0.0.1").strip()
    port = (db_port or "3306").strip()
    name = (db_name or "billing_point").strip()
    user = (db_user or "billing_user").strip()
    return f"mysql+pymysql://{user}:{db_password}@{host}:{port}/{name}?charset=utf8mb4"


def _write_env_updates(updates: dict[str, str]) -> None:
    """Persist key=value updates to .env and update os.environ."""
    env_path = ROOT_DIR / ".env"
    if not env_path.exists() and (ROOT_DIR / ".env.example").exists():
        lines = (ROOT_DIR / ".env.example").read_text(encoding="utf-8").splitlines()
    elif env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    else:
        lines = []

    seen: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in line:
            key = line.split("=", 1)[0].strip()
            if key in updates:
                new_lines.append(f"{key}={updates[key]}")
                seen.add(key)
                continue
        new_lines.append(line)
    for key, val in updates.items():
        if key not in seen:
            new_lines.append(f"{key}={val}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    for key, val in updates.items():
        os.environ[key] = val


def save_db_config_to_env(
    *,
    db_type: str,
    db_host: str = "127.0.0.1",
    db_port: str = "3306",
    db_name: str = "billing_point",
    db_user: str = "billing_user",
    db_password: str | None = None,
    sqlite_path: str = "billing_point.db",
) -> str:
    """Persist database credentials to .env and update os.environ."""
    current = get_db_config()
    resolved_pass = current["db_password"] if db_password is None else db_password
    url = build_database_url(
        db_type=db_type,
        db_host=db_host,
        db_port=db_port,
        db_name=db_name,
        db_user=db_user,
        db_password=resolved_pass,
        sqlite_path=sqlite_path,
    )
    _write_env_updates(
        {
            "DB_HOST": (db_host or "127.0.0.1").strip(),
            "DB_PORT": (db_port or "3306").strip(),
            "DB_NAME": (db_name or "billing_point").strip(),
            "DB_USER": (db_user or "billing_user").strip(),
            "DB_PASSWORD": resolved_pass,
            "DATABASE_URL": url,
        }
    )
    return url


def get_logging_backup_config() -> dict[str, Any]:
    """Return system logging, web logging, and scheduled DB backup settings."""
    load_dotenv(ROOT_DIR / ".env", override=True)
    return {
        "log_dir": os.getenv("LOG_DIR", str(ROOT_DIR / "logs")).strip()
        or str(ROOT_DIR / "logs"),
        "web_log_dir": os.getenv("WEB_LOG_DIR", str(ROOT_DIR / "logs" / "web")).strip()
        or str(ROOT_DIR / "logs" / "web"),
        "log_level": (os.getenv("LOG_LEVEL", "INFO").strip() or "INFO").upper(),
        "backup_dir": os.getenv("BACKUP_DIR", str(ROOT_DIR / "backups")).strip()
        or str(ROOT_DIR / "backups"),
        "backup_enabled": os.getenv("BACKUP_ENABLED", "1").strip() not in ("0", "false", "False"),
        "backup_frequency": (os.getenv("BACKUP_FREQUENCY", "DAILY").strip() or "DAILY").upper(),
        "backup_time": os.getenv("BACKUP_TIME", "21:00").strip() or "21:00",
        "last_backup_date": os.getenv("LAST_BACKUP_DATE", "").strip(),
        "last_backup_at": os.getenv("LAST_BACKUP_AT", "").strip(),
    }


def save_logging_backup_config_to_env(
    *,
    log_dir: str,
    web_log_dir: str,
    log_level: str = "INFO",
    backup_dir: str,
    backup_enabled: bool = True,
    backup_frequency: str = "DAILY",
    backup_time: str = "21:00",
    last_backup_date: str | None = None,
    last_backup_at: str | None = None,
) -> dict[str, Any]:
    """Persist logging & backup settings to .env and update os.environ."""
    updates = {
        "LOG_DIR": (log_dir or str(ROOT_DIR / "logs")).strip(),
        "WEB_LOG_DIR": (web_log_dir or str(ROOT_DIR / "logs" / "web")).strip(),
        "LOG_LEVEL": (log_level or "INFO").strip().upper(),
        "BACKUP_DIR": (backup_dir or str(ROOT_DIR / "backups")).strip(),
        "BACKUP_ENABLED": "1" if backup_enabled else "0",
        "BACKUP_FREQUENCY": (backup_frequency or "DAILY").strip().upper(),
        "BACKUP_TIME": (backup_time or "21:00").strip(),
    }
    if last_backup_date is not None:
        updates["LAST_BACKUP_DATE"] = last_backup_date.strip()
    if last_backup_at is not None:
        updates["LAST_BACKUP_AT"] = last_backup_at.strip()
    _write_env_updates(updates)
    return get_logging_backup_config()
