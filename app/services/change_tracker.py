"""Change-tracking service for billing records and CONTEXT.md synchronization."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import DocumentChangeLog

LOG_SECTION_START = "<!-- CHANGE_LOG_START -->"
LOG_SECTION_END = "<!-- CHANGE_LOG_END -->"


def compute_diff(
    previous: dict[str, Any] | None,
    current: dict[str, Any] | None,
) -> dict[str, list[Any]]:
    """Compute a field-level diff mapping {field: [old_value, new_value]}."""
    old_map = previous or {}
    new_map = current or {}
    all_keys = sorted(set(old_map.keys()) | set(new_map.keys()))
    diff: dict[str, list[Any]] = {}
    for key in all_keys:
        old_val = old_map.get(key)
        new_val = new_map.get(key)
        if old_val != new_val:
            diff[key] = [old_val, new_val]
    return diff


def record_change(
    session: Session,
    *,
    entity_type: str,
    entity_id: int,
    document_ref: str,
    version: int,
    action: str,
    summary: str,
    previous_snapshot: dict[str, Any] | None,
    new_snapshot: dict[str, Any] | None,
    actor: str | None = None,
) -> DocumentChangeLog:
    """Persist an immutable change-tracking entry in the current transaction."""
    diff = compute_diff(previous_snapshot, new_snapshot)
    entry = DocumentChangeLog(
        entity_type=entity_type,
        entity_id=entity_id,
        document_ref=document_ref,
        version=version,
        action=action,
        actor=actor or settings.app_actor,
        summary=summary[:255],
        diff_json=diff,
        previous_snapshot=previous_snapshot,
        new_snapshot=new_snapshot,
    )
    session.add(entry)
    return entry


def sync_context_document(
    session: Session,
    context_path: Path | None = None,
    limit: int = 25,
) -> Path:
    """Update the live change-tracking table inside CONTEXT.md from the database."""
    target = context_path or settings.context_doc_path
    stmt = (
        select(DocumentChangeLog)
        .order_by(desc(DocumentChangeLog.created_at), desc(DocumentChangeLog.id))
        .limit(limit)
    )
    logs = list(session.scalars(stmt))

    lines = [
        LOG_SECTION_START,
        f"_Last synced: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}_",
        "",
        "| Timestamp | Entity | Document Ref | Ver | Action | Actor | Summary |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for log in logs:
        ts = log.created_at.strftime("%Y-%m-%d %H:%M:%S") if log.created_at else "-"
        safe_summary = (log.summary or "").replace("|", "\\|")
        lines.append(
            f"| {ts} | {log.entity_type} | {log.document_ref} | v{log.version} "
            f"| {log.action} | {log.actor} | {safe_summary} |"
        )
    if not logs:
        lines.append("| - | - | - | - | - | - | No recorded changes yet |")
    lines.append(LOG_SECTION_END)
    replacement_block = "\n".join(lines)

    if target.exists():
        content = target.read_text(encoding="utf-8")
        if LOG_SECTION_START in content and LOG_SECTION_END in content:
            before = content.split(LOG_SECTION_START, 1)[0]
            after = content.split(LOG_SECTION_END, 1)[1]
            target.write_text(f"{before}{replacement_block}{after}", encoding="utf-8")
            return target

    target.write_text(
        f"# Billing Point Context & Change Tracking\n\n{replacement_block}\n",
        encoding="utf-8",
    )
    return target
