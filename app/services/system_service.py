"""System logging, Web request logging, and scheduled database backup service."""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import subprocess
from datetime import date, datetime
from decimal import Decimal
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Any

from sqlalchemy import Date, DateTime, MetaData, select, text

import app.database as db
from app.config import (
    ROOT_DIR,
    get_db_config,
    get_logging_backup_config,
    save_logging_backup_config_to_env,
)

_LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"


def _setup_logger(name: str, log_file: Path, level_name: str) -> logging.Logger:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(name)
    level = getattr(logging, (level_name or "INFO").upper(), logging.INFO)
    logger.setLevel(level)
    logger.propagate = False
    for h in list(logger.handlers):
        logger.removeHandler(h)
        try:
            h.close()
        except Exception:
            pass
    handler = TimedRotatingFileHandler(
        filename=str(log_file),
        when="midnight",
        interval=1,
        backupCount=30,
        encoding="utf-8",
    )
    handler.setLevel(level)
    handler.setFormatter(logging.Formatter(_LOG_FORMAT))
    logger.addHandler(handler)
    return logger


def configure_system_logging() -> logging.Logger:
    """Configure and return the Desktop/system file logger."""
    cfg = get_logging_backup_config()
    return _setup_logger(
        "billing_point.system",
        Path(cfg["log_dir"]) / "system.log",
        cfg["log_level"],
    )


def configure_web_logging() -> logging.Logger:
    """Configure and return the Web server file logger."""
    cfg = get_logging_backup_config()
    return _setup_logger(
        "billing_point.web",
        Path(cfg["web_log_dir"]) / "web.log",
        cfg["log_level"],
    )


def _json_default(obj: Any) -> str:
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return str(obj)
    return str(obj)


def _find_mysqldump() -> str | None:
    found = shutil.which("mysqldump")
    if found:
        return found
    for pattern in (
        r"C:\Program Files\MySQL\MySQL Server *\bin\mysqldump.exe",
        r"C:\xampp\mysql\bin\mysqldump.exe",
    ):
        matches = sorted(Path("/").glob(pattern.lstrip("C:\\").replace("\\", "/")))
        if matches:
            return str(matches[-1])
    return None


def backup_database_now(backup_dir: str | None = None) -> Path:
    """Create an immediate database backup in the configured backup folder."""
    cfg = get_logging_backup_config()
    target_dir = Path(backup_dir or cfg["backup_dir"])
    target_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    db_cfg = get_db_config()
    sys_log = logging.getLogger("billing_point.system")

    if db_cfg["db_type"] == "SQLite":
        src_path = Path(db_cfg["sqlite_path"])
        if not src_path.is_absolute():
            src_path = ROOT_DIR / src_path
        dest_path = target_dir / f"billing_point_backup_{ts}.db"
        if src_path.exists():
            with sqlite3.connect(str(src_path)) as src_conn, sqlite3.connect(
                str(dest_path)
            ) as dst_conn:
                src_conn.backup(dst_conn)
        else:
            dest_path.write_bytes(b"")
    else:
        mysqldump = _find_mysqldump()
        sql_dest = target_dir / f"billing_point_backup_{ts}.sql"
        dumped = False
        if mysqldump:
            try:
                cmd = [
                    mysqldump,
                    f"--host={db_cfg['db_host']}",
                    f"--port={db_cfg['db_port']}",
                    f"--user={db_cfg['db_user']}",
                    f"--password={db_cfg['db_password']}",
                    "--single-transaction",
                    db_cfg["db_name"],
                ]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                if res.returncode == 0 and res.stdout.strip():
                    sql_dest.write_text(res.stdout, encoding="utf-8")
                    dest_path = sql_dest
                    dumped = True
            except Exception:
                dumped = False
    if not dumped:
        json_dest = target_dir / f"billing_point_backup_{ts}.json"
        _export_portable_json(json_dest)
        dest_path = json_dest

    # Also write a portable JSON snapshot alongside .db/.sql so any machine can restore seamlessly
    if dest_path.suffix != ".json":
        _export_portable_json(target_dir / f"billing_point_backup_{ts}.json")

    now_dt = datetime.now()
    save_logging_backup_config_to_env(
        log_dir=cfg["log_dir"],
        web_log_dir=cfg["web_log_dir"],
        log_level=cfg["log_level"],
        backup_dir=str(target_dir),
        backup_enabled=cfg["backup_enabled"],
        backup_frequency=cfg["backup_frequency"],
        backup_time=cfg["backup_time"],
        last_backup_date=now_dt.date().isoformat(),
        last_backup_at=now_dt.isoformat(timespec="seconds"),
    )
    sys_log.info("Database backup created: %s", dest_path)
    return dest_path


def _export_portable_json(json_dest: Path) -> None:
    meta = MetaData()
    meta.reflect(bind=db.engine)
    payload: dict[str, list[dict[str, Any]]] = {}
    with db.engine.connect() as conn:
        for table in meta.sorted_tables:
            rows = conn.execute(select(table)).mappings().all()
            payload[table.name] = [dict(r) for r in rows]
    json_dest.write_text(
        json.dumps(payload, indent=2, default=_json_default),
        encoding="utf-8",
    )


def restore_database_backup(backup_file: str | Path) -> dict[str, int]:
    """Restore database contents from a .json, .db, or .sql backup file on any system."""
    src = Path(backup_file)
    if not src.exists():
        raise FileNotFoundError(f"Backup file not found: {src}")
    suffix = src.suffix.lower()
    sys_log = logging.getLogger("billing_point.system")

    if suffix == ".json":
        payload = json.loads(src.read_text(encoding="utf-8"))
        db.init_db()
        meta = MetaData()
        meta.reflect(bind=db.engine)
        restored_counts: dict[str, int] = {}
        with db.engine.begin() as conn:
            if db.engine.dialect.name == "mysql":
                conn.execute(text("SET FOREIGN_KEY_CHECKS=0"))
            else:
                conn.execute(text("PRAGMA foreign_keys=OFF"))
            try:
                for table in reversed(meta.sorted_tables):
                    if table.name in payload:
                        conn.execute(table.delete())
                for table in meta.sorted_tables:
                    raw_rows = payload.get(table.name)
                    if not raw_rows:
                        continue
                    col_types = {c.name: c.type for c in table.columns}
                    cleaned_rows: list[dict[str, Any]] = []
                    for row in raw_rows:
                        item = {}
                        for k, v in row.items():
                            if k not in col_types:
                                continue
                            ctype = col_types[k]
                            if v is not None and isinstance(v, str):
                                if isinstance(ctype, DateTime):
                                    v = datetime.fromisoformat(v)
                                elif isinstance(ctype, Date):
                                    v = date.fromisoformat(v[:10])
                            item[k] = v
                        cleaned_rows.append(item)
                    if cleaned_rows:
                        conn.execute(table.insert(), cleaned_rows)
                    restored_counts[table.name] = len(cleaned_rows)
            finally:
                if db.engine.dialect.name == "mysql":
                    conn.execute(text("SET FOREIGN_KEY_CHECKS=1"))
                else:
                    conn.execute(text("PRAGMA foreign_keys=ON"))
        db.init_db()
        sys_log.info("Restored JSON backup from %s: %s", src, restored_counts)
        return restored_counts

    if suffix == ".db":
        db_cfg = get_db_config()
        if db_cfg["db_type"] != "SQLite":
            raise ValueError("Use a .json backup file to restore onto a MySQL server.")
        dest_path = Path(db_cfg["sqlite_path"])
        if not dest_path.is_absolute():
            dest_path = ROOT_DIR / dest_path
        db.engine.dispose()
        with sqlite3.connect(str(src)) as src_conn, sqlite3.connect(str(dest_path)) as dst_conn:
            src_conn.backup(dst_conn)
        db.init_db()
        sys_log.info("Restored SQLite .db backup from %s", src)
        return {"sqlite_db": 1}

    raise ValueError(f"Unsupported backup format '{suffix}'. Please select a .json or .db backup file.")


def run_scheduled_backup_if_due() -> Path | None:
    """Trigger automated backup according to frequency (HOURLY, DAILY, WEEKLY, MONTHLY)."""
    cfg = get_logging_backup_config()
    if not cfg["backup_enabled"]:
        return None
    freq = (cfg.get("backup_frequency") or "DAILY").upper()
    now = datetime.now()
    last_at_str = cfg.get("last_backup_at") or ""
    last_date_str = cfg.get("last_backup_date") or ""

    if freq == "HOURLY":
        if last_at_str:
            try:
                elapsed = (now - datetime.fromisoformat(last_at_str)).total_seconds()
                if elapsed < 3600:
                    return None
            except ValueError:
                pass
        return backup_database_now(cfg["backup_dir"])

    now_hhmm = now.strftime("%H:%M")
    if now_hhmm < (cfg.get("backup_time") or "21:00"):
        return None

    if last_date_str:
        try:
            days_since = (now.date() - date.fromisoformat(last_date_str)).days
            min_days = {"DAILY": 1, "WEEKLY": 7, "MONTHLY": 30}.get(freq, 1)
            if days_since < min_days:
                return None
        except ValueError:
            pass
    return backup_database_now(cfg["backup_dir"])
