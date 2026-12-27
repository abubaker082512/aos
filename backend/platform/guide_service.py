from __future__ import annotations

import re
import os
import threading
from pathlib import Path
from typing import Any
from uuid import UUID

from backend.core.config import ROOT
from backend.core.db import master_conn


DEFAULT_GUIDE_PATH = ROOT / "backend" / "brain" / "knowledge" / "UNIFIED_AGENT_GUIDE.md"
MAX_GUIDE_CHARS = 22_000
ALLOWED_EXTENSIONS = {".md", ".txt"}
_SCHEMA_READY = False
_SCHEMA_LOCK = threading.Lock()


def ensure_schema() -> None:
    """Create the platform-wide guide history table for existing installs."""
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return
    with _SCHEMA_LOCK:
        if _SCHEMA_READY:
            return
        with master_conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS platform_agent_guide_versions (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    version INTEGER NOT NULL UNIQUE,
                    file_name VARCHAR(255) NOT NULL,
                    content TEXT NOT NULL,
                    status VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
                        CHECK (status IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')),
                    created_by UUID REFERENCES platform_admins(id) ON DELETE SET NULL,
                    published_by UUID REFERENCES platform_admins(id) ON DELETE SET NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    published_at TIMESTAMPTZ
                )
                """
            )
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS
                    idx_platform_agent_guide_single_published
                ON platform_agent_guide_versions(status)
                WHERE status = 'PUBLISHED'
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_platform_agent_guide_versions_created
                ON platform_agent_guide_versions(created_at DESC)
                """
            )
        _SCHEMA_READY = True


def _validate_content(file_name: Any, content: Any) -> tuple[str, str]:
    name = Path(str(file_name or "guide.md").replace("\\", "/")).name.strip()
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ValueError("Guide file must use the .md or .txt extension.")

    if not isinstance(content, str):
        raise ValueError("Guide content must be plain text.")
    text = content.replace("\x00", "").strip()
    if not text:
        raise ValueError("Guide content cannot be empty.")
    if len(text) > MAX_GUIDE_CHARS:
        raise ValueError("Guide content exceeds the 22,000 character limit.")
    if not re.search(r"\w", text, flags=re.UNICODE):
        raise ValueError("Guide content must contain readable instructions.")

    return name[:255], text


def list_versions() -> dict[str, Any]:
    ensure_schema()
    with master_conn() as conn:
        items = conn.execute(
            """
            SELECT
                g.id, g.version, g.file_name, g.status,
                g.created_at, g.published_at,
                c.full_name AS created_by_name,
                p.full_name AS published_by_name
            FROM platform_agent_guide_versions g
            LEFT JOIN platform_admins c ON c.id = g.created_by
            LEFT JOIN platform_admins p ON p.id = g.published_by
            ORDER BY g.version DESC
            """
        ).fetchall()
        active = conn.execute(
            """
            SELECT id, version, file_name, content, status, created_at, published_at
            FROM platform_agent_guide_versions
            WHERE status = 'PUBLISHED'
            LIMIT 1
            """
        ).fetchone()

    configured_path = os.getenv("AGENTOS_SHARED_GUIDE_PATH", "").strip()
    if configured_path:
        path = Path(configured_path).expanduser()
        if path.is_file():
            active = {
                "id": None,
                "version": None,
                "file_name": path.name,
                "content": path.read_text(encoding="utf-8-sig").strip(),
                "status": "PUBLISHED",
                "created_at": None,
                "published_at": None,
                "source": "FILE_OVERRIDE",
            }
        else:
            active = {
                "id": None,
                "version": None,
                "file_name": path.name,
                "content": "",
                "status": "UNAVAILABLE",
                "created_at": None,
                "published_at": None,
                "source": "FILE_OVERRIDE_MISSING",
            }
    elif active:
        active = dict(active)
        active["source"] = "PUBLISHED"
    else:
        active = {
            "id": None,
            "version": None,
            "file_name": DEFAULT_GUIDE_PATH.name,
            "content": DEFAULT_GUIDE_PATH.read_text(encoding="utf-8-sig").strip(),
            "status": "PUBLISHED",
            "created_at": None,
            "published_at": None,
            "source": "BUNDLED",
        }

    return {"items": items, "active": active}


def get_version(version_id: str) -> dict[str, Any] | None:
    ensure_schema()
    try:
        parsed_id = UUID(str(version_id))
    except (TypeError, ValueError, AttributeError):
        return None

    with master_conn() as conn:
        return conn.execute(
            """
            SELECT id, version, file_name, content, status, created_at, published_at
            FROM platform_agent_guide_versions
            WHERE id = %s
            """,
            (parsed_id,),
        ).fetchone()


def create_draft(*, admin_id: str, file_name: Any, content: Any) -> dict[str, Any]:
    clean_name, clean_content = _validate_content(file_name, content)
    ensure_schema()
    with master_conn() as conn:
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext('platform_agent_guide_versions'))"
        )
        next_version = conn.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 AS version FROM platform_agent_guide_versions"
        ).fetchone()["version"]
        row = conn.execute(
            """
            INSERT INTO platform_agent_guide_versions(
                version, file_name, content, status, created_by
            ) VALUES (%s, %s, %s, 'DRAFT', %s)
            RETURNING id, version, file_name, status, created_at
            """,
            (next_version, clean_name, clean_content, admin_id),
        ).fetchone()
    return row


def publish_version(*, version_id: str, admin_id: str) -> dict[str, Any] | None:
    ensure_schema()
    try:
        parsed_id = UUID(str(version_id))
    except (TypeError, ValueError, AttributeError):
        return None

    with master_conn() as conn:
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext('platform_agent_guide_versions'))"
        )
        row = conn.execute(
            "SELECT id, version, file_name FROM platform_agent_guide_versions WHERE id = %s FOR UPDATE",
            (parsed_id,),
        ).fetchone()
        if not row:
            return None

        conn.execute(
            """
            UPDATE platform_agent_guide_versions
            SET status = 'ARCHIVED'
            WHERE status = 'PUBLISHED' AND id <> %s
            """,
            (parsed_id,),
        )
        published = conn.execute(
            """
            UPDATE platform_agent_guide_versions
            SET status = 'PUBLISHED', published_by = %s, published_at = NOW()
            WHERE id = %s
            RETURNING id, version, file_name, status, published_at
            """,
            (admin_id, parsed_id),
        ).fetchone()
    return published


def get_published_content() -> str | None:
    ensure_schema()
    with master_conn() as conn:
        row = conn.execute(
            "SELECT content FROM platform_agent_guide_versions WHERE status = 'PUBLISHED' LIMIT 1"
        ).fetchone()
    return str(row["content"]) if row else None
