"""Safe, idempotent cleanup of expired or manually cleared CSV workspaces.

Run as a Render Cron Job with:
    python -m app.workspace.cleanup
"""

import logging
import sys

from sqlalchemy import text

from app.database import engine
from app.workspace.roles import (
    acquire_workspace_locks,
    quote_identifier,
    revoke_workspace_role_on_connection,
    to_uuid,
    workspace_schema_name,
)

logger = logging.getLogger(__name__)

PROTECTED_SCHEMAS = frozenset({"public", "app_private"})


def cleanup_workspace(workspace_id: str) -> bool:
    """
    Remove one expired/inactive workspace: its role, its own schema, and its
    metadata. Returns True if a workspace was cleaned up, False if none was
    eligible (missing, already cleaned, or still active).

    All DDL and metadata changes happen in a single transaction with a
    workspace-scoped advisory lock, so concurrent uploads/asks cannot race
    with cleanup and repeated calls are idempotent.
    """

    workspace_uuid = to_uuid(workspace_id)
    schema = workspace_schema_name(workspace_uuid)
    quoted_schema = quote_identifier(schema)

    with engine.begin() as connection:
        # Same canonical lock order as uploads and role creation.
        acquire_workspace_locks(connection, workspace_uuid)

        row = connection.execute(
            text("""
                SELECT workspace_id
                FROM app_private.csv_workspaces
                WHERE workspace_id = :workspace_id
                  AND (is_active = FALSE OR expires_at <= NOW())
                FOR UPDATE
            """),
            {"workspace_id": workspace_uuid},
        ).mappings().one_or_none()

        if row is None:
            return False

        # Defense in depth: only ever drop a deterministic ws_<hex> schema.
        if schema in PROTECTED_SCHEMAS or not schema.startswith("ws_"):
            raise RuntimeError("Refusing to drop a protected schema")

        connection.execute(
            text(f"DROP SCHEMA IF EXISTS {quoted_schema} CASCADE")
        )

        revoke_workspace_role_on_connection(
            connection,
            workspace_uuid,
            schema_dropped=True,
        )

        connection.execute(
            text("""
                DELETE FROM app_private.csv_datasets
                WHERE workspace_id = :workspace_id
            """),
            {"workspace_id": workspace_uuid},
        )
        connection.execute(
            text("""
                DELETE FROM app_private.csv_workspaces
                WHERE workspace_id = :workspace_id
            """),
            {"workspace_id": workspace_uuid},
        )

    return True


def cleanup_expired_workspaces(limit: int = 100) -> dict:
    """
    Clean up expired/inactive workspaces in bounded batches and return a
    summary. Each workspace is cleaned in its own transaction so one failure
    does not block the rest.
    """

    with engine.connect() as connection:
        candidate_rows = connection.execute(
            text("""
                SELECT workspace_id
                FROM app_private.csv_workspaces
                WHERE is_active = FALSE
                   OR expires_at <= NOW()
                ORDER BY expires_at
                LIMIT :limit
            """),
            {"limit": max(1, min(limit, 1000))},
        ).scalars().all()

    cleaned = 0
    failed = 0

    for workspace_id in candidate_rows:
        try:
            if cleanup_workspace(str(workspace_id)):
                cleaned += 1
        except Exception:
            failed += 1
            logger.exception(
                "Failed to clean up workspace %s",
                workspace_id,
            )

    return {
        "candidates": len(candidate_rows),
        "cleaned": cleaned,
        "failed": failed,
    }


def clear_active_workspace(workspace_id: str) -> bool:
    """
    Delete an active workspace requested by its owner. Marks the row inactive
    first (so any in-flight request sees it as inactive), then runs the same
    guarded cleanup.
    """

    workspace_uuid = to_uuid(workspace_id)

    with engine.begin() as connection:
        acquire_workspace_locks(connection, workspace_uuid)
        connection.execute(
            text("""
                UPDATE app_private.csv_workspaces
                SET is_active = FALSE
                WHERE workspace_id = :workspace_id
                  AND is_active = TRUE
            """),
            {"workspace_id": workspace_uuid},
        )

    return cleanup_workspace(str(workspace_uuid))


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    summary = cleanup_expired_workspaces()
    logger.info("Workspace cleanup summary: %s", summary)
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
