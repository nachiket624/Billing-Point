"""Database engine, session factory, and initialization helpers."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


def create_db_engine(database_url: str | None = None) -> Engine:
    """Create a SQLAlchemy engine for MySQL or SQLite."""
    url = database_url or settings.database_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, pool_pre_ping=True, future=True, connect_args=connect_args)


engine = create_db_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db(target_engine: Engine | None = None) -> None:
    """Create all tables if they do not exist and apply lightweight column additions."""
    import app.models  # noqa: F401

    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    inspector = inspect(eng)
    if "store_settings" in inspector.get_table_names():
        existing_cols = {c["name"] for c in inspector.get_columns("store_settings")}
        with eng.begin() as conn:
            if "show_udhaar_history" not in existing_cols:
                conn.execute(
                    text(
                        "ALTER TABLE store_settings ADD COLUMN show_udhaar_history BOOLEAN NOT NULL DEFAULT 1"
                    )
                )
            if "udhaar_history_limit" not in existing_cols:
                conn.execute(
                    text(
                        "ALTER TABLE store_settings ADD COLUMN udhaar_history_limit INTEGER NOT NULL DEFAULT 3"
                    )
                )
            if "gst_enabled" not in existing_cols:
                conn.execute(
                    text(
                        "ALTER TABLE store_settings ADD COLUMN gst_enabled BOOLEAN NOT NULL DEFAULT 1"
                    )
                )
            if "default_printer_name" not in existing_cols:
                conn.execute(
                    text(
                        "ALTER TABLE store_settings ADD COLUMN default_printer_name VARCHAR(180) NULL"
                    )
                )
            if "store_credit_enabled" not in existing_cols:
                conn.execute(
                    text(
                        "ALTER TABLE store_settings ADD COLUMN store_credit_enabled BOOLEAN NOT NULL DEFAULT 0"
                    )
                )
            if "udhaar_reminder_enabled" not in existing_cols:
                conn.execute(
                    text(
                        "ALTER TABLE store_settings ADD COLUMN udhaar_reminder_enabled BOOLEAN NOT NULL DEFAULT 1"
                    )
                )
            if "udhaar_reminder_days" not in existing_cols:
                conn.execute(
                    text(
                        "ALTER TABLE store_settings ADD COLUMN udhaar_reminder_days INTEGER NOT NULL DEFAULT 7"
                    )
                )
            if "udhaar_reminder_min_amount" not in existing_cols:
                conn.execute(
                    text(
                        "ALTER TABLE store_settings ADD COLUMN udhaar_reminder_min_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00"
                    )
                )
            if "udhaar_reminder_message" not in existing_cols:
                conn.execute(
                    text(
                        "ALTER TABLE store_settings ADD COLUMN udhaar_reminder_message VARCHAR(255) NULL"
                    )
                )
            if "supplier_reminder_enabled" not in existing_cols:
                conn.execute(
                    text(
                        "ALTER TABLE store_settings ADD COLUMN supplier_reminder_enabled BOOLEAN NOT NULL DEFAULT 1"
                    )
                )
            if "supplier_reminder_days" not in existing_cols:
                conn.execute(
                    text(
                        "ALTER TABLE store_settings ADD COLUMN supplier_reminder_days INTEGER NOT NULL DEFAULT 7"
                    )
                )

            sup_cols = {col["name"] for col in inspector.get_columns("suppliers")}
            if "payment_reminder_enabled" not in sup_cols:
                conn.execute(
                    text(
                        "ALTER TABLE suppliers ADD COLUMN payment_reminder_enabled BOOLEAN NOT NULL DEFAULT 1"
                    )
                )
            if "payment_reminder_days" not in sup_cols:
                conn.execute(
                    text(
                        "ALTER TABLE suppliers ADD COLUMN payment_reminder_days INTEGER NULL"
                    )
                )
            if "next_reminder_date" not in sup_cols:
                conn.execute(
                    text(
                        "ALTER TABLE suppliers ADD COLUMN next_reminder_date DATE NULL"
                    )
                )
            if "last_reminded_at" not in sup_cols:
                conn.execute(
                    text(
                        "ALTER TABLE suppliers ADD COLUMN last_reminded_at DATETIME NULL"
                    )
                )
            if "reminder_note" not in sup_cols:
                conn.execute(
                    text(
                        "ALTER TABLE suppliers ADD COLUMN reminder_note VARCHAR(255) NULL"
                    )
                )

            if engine.dialect.name == "mysql":
                conn.execute(
                    text(
                        "ALTER TABLE products MODIFY COLUMN unit_type VARCHAR(30) NOT NULL DEFAULT 'PCS'"
                    )
                )
                conn.execute(
                    text(
                        "ALTER TABLE invoice_items MODIFY COLUMN unit_type VARCHAR(30) NOT NULL DEFAULT 'PCS'"
                    )
                )

            cust_cols = {col["name"] for col in inspector.get_columns("customers")}
            if "udhaar_reminder_enabled" not in cust_cols:
                conn.execute(
                    text(
                        "ALTER TABLE customers ADD COLUMN udhaar_reminder_enabled BOOLEAN NOT NULL DEFAULT 1"
                    )
                )
            if "udhaar_reminder_days" not in cust_cols:
                conn.execute(
                    text(
                        "ALTER TABLE customers ADD COLUMN udhaar_reminder_days INTEGER NULL"
                    )
                )
            if "next_reminder_date" not in cust_cols:
                conn.execute(
                    text(
                        "ALTER TABLE customers ADD COLUMN next_reminder_date DATE NULL"
                    )
                )
            if "last_reminded_at" not in cust_cols:
                conn.execute(
                    text(
                        "ALTER TABLE customers ADD COLUMN last_reminded_at DATETIME NULL"
                    )
                )
            if "reminder_note" not in cust_cols:
                conn.execute(
                    text(
                        "ALTER TABLE customers ADD COLUMN reminder_note VARCHAR(255) NULL"
                    )
                )
            if "invoices" in inspector.get_table_names():
                inv_cols = {col["name"] for col in inspector.get_columns("invoices")}
                if "manual_customer_name" not in inv_cols:
                    conn.execute(
                        text(
                            "ALTER TABLE invoices ADD COLUMN manual_customer_name VARCHAR(120) NULL"
                        )
                    )

    from app.services.auth_service import ensure_default_admin

    with session_scope() as session:
        ensure_default_admin(session)


def test_db_connection(database_url: str) -> tuple[bool, str]:
    """Test connecting to a MySQL or SQLite database URL."""
    try:
        connect_args = (
            {"check_same_thread": False}
            if database_url.startswith("sqlite")
            else {"connect_timeout": 5}
        )
        tmp_engine = create_engine(
            database_url, pool_pre_ping=True, future=True, connect_args=connect_args
        )
        with tmp_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        tmp_engine.dispose()
        return True, "Database connection successful!"
    except Exception as exc:
        return False, str(exc)


def reconfigure_database(database_url: str) -> None:
    """Dispose current engine and rebind SessionLocal to a new database URL."""
    global engine
    try:
        engine.dispose()
    except Exception:
        pass
    engine = create_db_engine(database_url)
    SessionLocal.configure(bind=engine)
    init_db(engine)


@contextmanager
def session_scope(
    session_factory: sessionmaker[Session] = SessionLocal,
) -> Generator[Session, None, None]:
    """Provide a transactional scope around a series of operations."""
    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
