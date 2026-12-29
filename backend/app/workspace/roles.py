
import re
import uuid

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.database import engine


WORKSPACE_QUERY_LOGIN_ROLE = "ws_query_runner"
WORKSPACE_ROLE_PREFIX = "ws_ro_"
WORKSPACE_SCHEMA_PREFIX = "ws_"
STATEMENT_TIMEOUT_MS = "10000"

IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,62}$")
WORKSPACE_ROLE_RE = re.compile(r"^ws_ro_[a-f0-9]{32}$")
WORKSPACE_SCHEMA_RE = re.compile(r"^ws_[a-f0-9]{32}$")

FORBIDDEN_LOGIN_MEMBERSHIPS = (
    "pg_read_all_data",
    "pg_write_all_data",
    "pg_signal_backend",
    "supabase_admin",
    "postgres",
    "service_role",
)


def validate_identifier(value: str) -> str:
    """Allow only safe, unquoted PostgreSQL identifiers."""

    if not isinstance(value, str) or not IDENTIFIER_RE.fullmatch(value):
        raise ValueError("Invalid PostgreSQL identifier")

    return value


def quote_identifier(value: str) -> str:
    """Validate and double-quote a PostgreSQL identifier."""

    return f'"{validate_identifier(value)}"'


def to_uuid(value: str | uuid.UUID) -> uuid.UUID:
    """Parse a workspace UUID without accepting arbitrary strings."""

    if isinstance(value, uuid.UUID):
        return value

    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError) as error:
        raise ValueError("Invalid workspace ID") from error


def workspace_schema_name(value: str | uuid.UUID) -> str:
    """Deterministic schema name derived from the workspace UUID."""

    return f"{WORKSPACE_SCHEMA_PREFIX}{to_uuid(value).hex}"


def workspace_role_name(value: str | uuid.UUID) -> str:
    """Deterministic NOLOGIN role name derived from the workspace UUID."""

    return f"{WORKSPACE_ROLE_PREFIX}{to_uuid(value).hex}"


def assert_workspace_schema(value: str, workspace_id: str | uuid.UUID) -> str:
    """Ensure a schema belongs exclusively to the given workspace."""

    expected = workspace_schema_name(workspace_id)

    if not WORKSPACE_SCHEMA_RE.fullmatch(value) or value != expected:
        raise ValueError("Schema does not belong to this workspace")

    return value


def assert_workspace_role(value: str, workspace_id: str | uuid.UUID) -> str:
    """Ensure a role name is the deterministic role for this workspace."""

    expected = workspace_role_name(workspace_id)

    if not WORKSPACE_ROLE_RE.fullmatch(value) or value != expected:
        raise ValueError("Role does not belong to this workspace")

    return value


def _assert_login_role_safe(connection: Connection) -> None:
    """Verify the dedicated login role is restricted and not privileged."""

    row = connection.execute(
        text("""
            SELECT
                rolcanlogin,
                rolsuper,
                rolcreaterole,
                rolcreatedb,
                rolreplication,
                rolbypassrls
            FROM pg_roles
            WHERE rolname = :role
        """),
        {"role": WORKSPACE_QUERY_LOGIN_ROLE},
    ).mappings().one_or_none()

    if row is None or not row["rolcanlogin"]:
        raise RuntimeError("Workspace query login role is not configured")

    if any(
        row[key]
        for key in (
            "rolsuper",
            "rolcreaterole",
            "rolcreatedb",
            "rolreplication",
            "rolbypassrls",
        )
    ):
        raise RuntimeError("Workspace query login role has excessive privileges")

    forbidden_memberships = connection.execute(
        text("""
            SELECT ARRAY(
                SELECT r.rolname
                FROM pg_auth_members am
                JOIN pg_roles r ON r.oid = am.roleid
                WHERE am.member = (
                    SELECT oid FROM pg_roles WHERE rolname = :role
                )
                  AND r.rolname = ANY(:forbidden)
            )
        """),
        {
            "role": WORKSPACE_QUERY_LOGIN_ROLE,
            "forbidden": list(FORBIDDEN_LOGIN_MEMBERSHIPS),
        },
    ).scalar()

    if forbidden_memberships:
        raise RuntimeError("Workspace query login role has privileged memberships")


def acquire_workspace_locks(
    connection: Connection,
    workspace_id: str | uuid.UUID,
) -> str:
    """
    Acquire workspace and role advisory locks in one canonical order:
    workspace scope first, then role scope. Every upload, role creation,
    manual clear, and cleanup path uses this helper so concurrent operations
    cannot deadlock on inverted lock order.
    """

    workspace_uuid = to_uuid(workspace_id)
    role = workspace_role_name(workspace_uuid)

    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:ws))"),
        {"ws": str(workspace_uuid)},
    )
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:role))"),
        {"role": role},
    )

    return role


def create_workspace_role_on_connection(
    connection: Connection,
    workspace_id: str | uuid.UUID,
) -> str:
    """Create the NOLOGIN role for a workspace and grant it to the login role."""

    role = acquire_workspace_locks(connection, workspace_id)

    _assert_login_role_safe(connection)

    exists = connection.execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :role"),
        {"role": role},
    ).scalar()

    if not exists:
        connection.execute(
            text(f"CREATE ROLE {quote_identifier(role)} NOLOGIN")
        )

    membership = connection.execute(
        text("""
            SELECT pg_has_role(:login_role, :ws_role, 'USAGE')
        """),
        {
            "login_role": WORKSPACE_QUERY_LOGIN_ROLE,
            "ws_role": role,
        },
    ).scalar()

    if not membership:
        connection.execute(
            text(
                f"GRANT {quote_identifier(role)} "
                f"TO {quote_identifier(WORKSPACE_QUERY_LOGIN_ROLE)}"
            )
        )

    return role


def create_workspace_role(workspace_id: str | uuid.UUID) -> str:
    """Create the NOLOGIN role for a workspace."""

    with engine.begin() as connection:
        return create_workspace_role_on_connection(connection, workspace_id)


def grant_dataset_access_on_connection(
    connection: Connection,
    workspace_id: str | uuid.UUID,
    schema_name: str,
    table_name: str,
) -> str:
    """
    Grant the workspace role USAGE on its schema and SELECT on one
    registered dataset table. Called in the same transaction as the
    dataset registration.
    """

    expected_schema = assert_workspace_schema(schema_name, workspace_id)
    validate_identifier(table_name)

    role = create_workspace_role_on_connection(connection, workspace_id)

    schema_exists = connection.execute(
        text("""
            SELECT 1
            FROM information_schema.schemata
            WHERE schema_name = :schema_name
        """),
        {"schema_name": expected_schema},
    ).scalar()

    if not schema_exists:
        raise ValueError("Workspace schema does not exist")

    table_exists = connection.execute(
        text("""
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = :schema_name
              AND table_name = :table_name
              AND table_type = 'BASE TABLE'
        """),
        {"schema_name": expected_schema, "table_name": table_name},
    ).scalar()

    if not table_exists:
        raise ValueError("Dataset table does not exist in workspace schema")

    quoted_schema = quote_identifier(expected_schema)
    quoted_table = quote_identifier(table_name)
    quoted_role = quote_identifier(role)

    connection.execute(
        text(f"GRANT USAGE ON SCHEMA {quoted_schema} TO {quoted_role}")
    )
    connection.execute(
        text(
            f"GRANT SELECT ON TABLE {quoted_schema}.{quoted_table} "
            f"TO {quoted_role}"
        )
    )

    return role


def grant_dataset_access(
    workspace_id: str | uuid.UUID,
    schema_name: str,
    table_name: str,
) -> str:
    """Grant the workspace role access to a newly registered dataset."""

    with engine.begin() as connection:
        return grant_dataset_access_on_connection(
            connection,
            workspace_id,
            schema_name,
            table_name,
        )


def verify_workspace_role_membership(workspace_id: str | uuid.UUID) -> bool:
    """
    Confirm the dedicated login role may assume this workspace's
    NOLOGIN role and that neither role is privileged.
    """

    role = workspace_role_name(workspace_id)

    with engine.connect() as connection:
        _assert_login_role_safe(connection)

        row = connection.execute(
            text("""
                SELECT
                    pg_has_role(:login_role, :ws_role, 'USAGE') AS can_assume,
                    r.rolcanlogin AS role_can_login,
                    r.rolsuper AS role_super,
                    r.rolcreaterole AS role_create_role,
                    r.rolbypassrls AS role_bypass_rls,
                    has_table_privilege(
                        :login_role,
                        'app_private.csv_workspaces',
                        'SELECT'
                    ) AS can_read_metadata
                FROM pg_roles r
                WHERE r.rolname = :ws_role
            """),
            {
                "login_role": WORKSPACE_QUERY_LOGIN_ROLE,
                "ws_role": role,
            },
        ).mappings().one_or_none()

    if row is None:
        return False

    return bool(
        row["can_assume"]
        and not row["role_can_login"]
        and not row["role_super"]
        and not row["role_create_role"]
        and not row["role_bypass_rls"]
        and not row["can_read_metadata"]
    )


def assert_workspace_role_membership(workspace_id: str | uuid.UUID) -> str:
    """Raise if the workspace role is missing or misconfigured."""

    role = workspace_role_name(workspace_id)

    if not verify_workspace_role_membership(workspace_id):
        raise RuntimeError("Workspace role is not configured correctly")

    return role


def revoke_workspace_role_on_connection(
    connection: Connection,
    workspace_id: str | uuid.UUID,
    schema_dropped: bool = False,
) -> None:
    """
    Revoke all workspace grants and membership, then drop the role.

    ``schema_dropped`` should be True when the workspace schema has already
    been dropped in the same transaction, so revokes do not attempt to touch
    a non-existent schema.
    """

    role = acquire_workspace_locks(connection, workspace_id)
    schema = workspace_schema_name(workspace_id)

    role_exists = connection.execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :role"),
        {"role": role},
    ).scalar()

    if not role_exists:
        return

    quoted_role = quote_identifier(role)
    quoted_login = quote_identifier(WORKSPACE_QUERY_LOGIN_ROLE)

    if not schema_dropped:
        schema_exists = connection.execute(
            text("""
                SELECT 1
                FROM information_schema.schemata
                WHERE schema_name = :schema_name
            """),
            {"schema_name": schema},
        ).scalar()

        if schema_exists:
            quoted_schema = quote_identifier(schema)
            connection.execute(
                text(
                    f"REVOKE ALL ON ALL TABLES IN SCHEMA {quoted_schema} "
                    f"FROM {quoted_role}"
                )
            )
            connection.execute(
                text(
                    f"REVOKE ALL ON SCHEMA {quoted_schema} FROM {quoted_role}"
                )
            )

    connection.execute(
        text(f"REVOKE {quoted_role} FROM {quoted_login}")
    )
    connection.execute(text(f"DROP ROLE IF EXISTS {quoted_role}"))


def revoke_workspace_role(workspace_id: str | uuid.UUID) -> None:
    """Revoke and drop a workspace role during cleanup."""

    with engine.begin() as connection:
        revoke_workspace_role_on_connection(connection, workspace_id)


def provision_existing_workspace_roles() -> int:
    """
    Idempotently create workspace roles and dataset grants for datasets
    registered before role-based isolation was introduced.
    """

    with engine.begin() as connection:
        datasets = connection.execute(
            text("""
                SELECT d.workspace_id, d.schema_name, d.table_name
                FROM app_private.csv_datasets d
                JOIN app_private.csv_workspaces w
                  ON w.workspace_id = d.workspace_id
                WHERE w.is_active = TRUE
                  AND w.expires_at > NOW()
                ORDER BY d.workspace_id, d.table_name
            """)
        ).mappings().all()

        for dataset in datasets:
            grant_dataset_access_on_connection(
                connection,
                dataset["workspace_id"],
                dataset["schema_name"],
                dataset["table_name"],
            )

    return len(datasets)
