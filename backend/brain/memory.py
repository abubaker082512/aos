from __future__ import annotations

from typing import Any

from backend.tenant.service import tenant_conn


class TenantBrainMemory:
    """
    Tenant-scoped conversation memory repository.

    Every DB call uses the already-resolved tenant connection.
    No global conversation table is used.
    """

    def __init__(self, tenant: dict[str, Any]):
        self.tenant = tenant

    def create_session(
        self,
        user_id: str,
        channel: str = "TEST",
    ) -> dict[str, Any]:
        with tenant_conn(self.tenant) as conn:
            row = conn.execute(
                """
                INSERT INTO brain_sessions(
                    created_by,
                    channel,
                    state_json
                )
                VALUES(%s,%s,'{}'::jsonb)
                RETURNING
                    id,created_by,customer_name,channel,
                    state_json,created_at,updated_at
                """,
                (user_id, channel),
            ).fetchone()

        return dict(row)

    def get_session(
        self,
        session_id: str,
    ) -> dict[str, Any] | None:
        with tenant_conn(self.tenant) as conn:
            row = conn.execute(
                """
                SELECT
                    id,created_by,customer_name,channel,
                    state_json,created_at,updated_at
                FROM brain_sessions
                WHERE id=%s
                LIMIT 1
                """,
                (session_id,),
            ).fetchone()

        return dict(row) if row else None

    def messages(
        self,
        session_id: str,
        limit: int = 24,
    ) -> list[dict[str, Any]]:
        with tenant_conn(self.tenant) as conn:
            rows = conn.execute(
                """
                SELECT id,role,content,metadata,created_at
                FROM brain_messages
                WHERE session_id=%s
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (
                    session_id,
                    max(1, min(int(limit), 100)),
                ),
            ).fetchall()

        return [
            dict(row)
            for row in reversed(rows)
        ]
