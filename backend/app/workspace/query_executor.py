
import logging

from psycopg.errors import (
    InterfaceError as PgInterfaceError,
    OperationalError as PgOperationalError,
    QueryCanceled,
)
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.workspace.query_connection import workspace_query_transaction
from app.workspace.sql_validator import (
    WorkspaceAllowlist,
    validate_workspace_sql,
)


logger = logging.getLogger(__name__)
MAX_ROWS = 1000


class WorkspaceQueryError(Exception):
    """A user-facing workspace query failure."""


class WorkspaceQueryTimeoutError(WorkspaceQueryError):
    """The workspace query exceeded the statement timeout."""


def execute_workspace_sql(
    sql: str,
    workspace_id: str,
    allowlist: WorkspaceAllowlist,
) -> dict:
    """
    Validate and execute SQL using the workspace-specific NOLOGIN role
    inside a read-only transaction.
    """

    safe_sql = validate_workspace_sql(sql, allowlist)

    try:
        with workspace_query_transaction(workspace_id) as connection:
            result = connection.execute(text(safe_sql))
            columns = list(result.keys())

            fetched_rows = result.mappings().fetchmany(MAX_ROWS + 1)
            truncated = len(fetched_rows) > MAX_ROWS

            rows = [
                dict(row)
                for row in fetched_rows[:MAX_ROWS]
            ]

            return {
                "generated_sql": safe_sql,
                "columns": columns,
                "rows": rows,
                "row_count": len(rows),
                "truncated": truncated,
            }

    except DBAPIError as error:
        original = error.orig

        if isinstance(original, QueryCanceled):
            logger.warning(
                "Workspace query timed out (workspace=%s)",
                workspace_id,
            )
            raise WorkspaceQueryTimeoutError(
                "The query took too long to run. Please try a more "
                "specific question."
            ) from error

        # Connection failures are handled by the app's SQLAlchemyError
        # handler as a 503 service-unavailable response.
        if isinstance(
            original,
            (PgOperationalError, PgInterfaceError),
        ):
            raise

        logger.warning(
            "Workspace query failed (workspace=%s, error=%s)",
            workspace_id,
            type(original).__name__,
        )
        raise WorkspaceQueryError(
            "The query could not be completed. Please try again."
        ) from error
