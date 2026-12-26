
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine, make_url

from app.database import engine as admin_engine
from app.database import settings
from app.workspace.roles import (
    STATEMENT_TIMEOUT_MS,
    WORKSPACE_QUERY_LOGIN_ROLE,
    assert_workspace_role_membership,
    quote_identifier,
    to_uuid,
    workspace_role_name,
)


_allowed_ssl_modes = {"require", "verify-ca", "verify-full"}
_workspace_query_engine: Engine | None = None


def get_workspace_query_engine() -> Engine:
    """
    Separate SQLAlchemy engine using the dedicated workspace query login
    role. SSL is mandatory for Supabase connections.
    """

    global _workspace_query_engine

    if _workspace_query_engine is None:
        url = settings.WORKSPACE_QUERY_DATABASE_URL

        if not url:
            raise RuntimeError("WORKSPACE_QUERY_DATABASE_URL is not configured")

        parsed = make_url(url)

        if parsed.query.get("sslmode") not in _allowed_ssl_modes:
            raise RuntimeError("Workspace query connection must use SSL")

        if parsed.username not in (
            WORKSPACE_QUERY_LOGIN_ROLE,
            f"{WORKSPACE_QUERY_LOGIN_ROLE}.{make_url(settings.DATABASE_URL).username.split('.', 1)[-1]}",
        ):
            raise RuntimeError(
                "Workspace query engine must use the dedicated login role"
            )

        _workspace_query_engine = create_engine(
            url,
            pool_size=5,
            max_overflow=5,
            pool_timeout=30,
            pool_recycle=1800,
            pool_pre_ping=True,
            pool_reset_on_return="rollback",
            connect_args={
                "connect_timeout": 5,
                "options": (
                    "-c statement_timeout=10s "
                    "-c default_transaction_read_only=on"
                ),
            },
        )

    return _workspace_query_engine


def assert_active_workspace(workspace_id: str) -> None:
    """Confirm the workspace exists and has not expired."""

    workspace_uuid = to_uuid(workspace_id)

    with admin_engine.connect() as connection:
        active = connection.execute(
            text("""
                SELECT 1
                FROM app_private.csv_workspaces
                WHERE workspace_id = :workspace_id
                  AND is_active = TRUE
                  AND expires_at > NOW()
            """),
            {"workspace_id": workspace_uuid},
        ).scalar()

    if not active:
        raise ValueError("Workspace not found or expired")


@contextmanager
def workspace_query_transaction(workspace_id: str) -> Iterator[Connection]:
    """
    Yield a read-only connection that assumes the workspace-specific
    NOLOGIN role for the duration of one transaction.

    Workspace identity is always derived from the server-side workspace ID,
    never from client-supplied schema or role names. SET LOCAL ROLE and all
    transaction settings are reverted when the transaction ends.
    """

    workspace_uuid = to_uuid(workspace_id)
    role = assert_workspace_role_membership(workspace_uuid)

    # Verify the workspace is active before opening a query connection.
    assert_active_workspace(workspace_uuid)

    with get_workspace_query_engine().connect() as connection:
        with connection.begin():
            # Supabase's pooler can override startup statement_timeout,
            # so enforce 10s transaction-locally as well.
            connection.execute(
                text("SELECT set_config('statement_timeout', :ms, true)"),
                {"ms": STATEMENT_TIMEOUT_MS},
            )
            connection.execute(text("SET TRANSACTION READ ONLY"))
            connection.execute(text(f"SET LOCAL ROLE {quote_identifier(role)}"))

            yield connection
