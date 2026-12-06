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

from sqlalchemy import MetaData, select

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
            dest_path = json_dest

    save_logging_backup_config_to_env(
        log_dir=cfg["log_dir"],
        web_log_dir=cfg["web_log_dir"],
        log_level=cfg["log_level"],
        backup_dir=str(target_dir),
        backup_enabled=cfg["backup_enabled"],
        backup_time=cfg["backup_time"],
        last_backup_date=date.today().isoformat(),
    )
    sys_log.info("Database backup created: %s", dest_path)
    return dest_path


def run_scheduled_backup_if_due() -> Path | None:
    """Trigger the daily automatic backup once per day once backup_time is reached."""
    cfg = get_logging_backup_config()
    if not cfg["backup_enabled"]:
        return None
    today_str = date.today().isoformat()
    if cfg.get("last_backup_date") == today_str:
        return None
    now_hhmm = datetime.now().strftime("%H:%M")
    if now_hhmm < (cfg.get("backup_time") or "21:00"):
        return None
    return backup_database_now(cfg["backup_dir"])
