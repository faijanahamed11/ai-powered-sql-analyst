
import uuid
from contextlib import contextmanager

import pytest
from psycopg.errors import InsufficientPrivilege, ReadOnlySqlTransaction
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.database import engine
from app.workspace.csv_processor import process_csv
from app.workspace.query_connection import (
    get_workspace_query_engine,
    workspace_query_transaction,
)
from app.workspace.roles import (
    IDENTIFIER_RE,
    WORKSPACE_QUERY_LOGIN_ROLE,
    WORKSPACE_ROLE_RE,
    WORKSPACE_SCHEMA_RE,
    assert_workspace_schema,
    grant_dataset_access,
    quote_identifier,
    revoke_workspace_role,
    verify_workspace_role_membership,
    workspace_role_name,
    workspace_schema_name,
)
from app.workspace.storage import store_csv_dataset


@contextmanager
def expect_pg_error(*psycopg_errors):
    """Assert a SQLAlchemy DBAPI error caused by a PostgreSQL error."""

    with pytest.raises(DBAPIError) as exc_info:
        yield

    assert isinstance(exc_info.value.orig, psycopg_errors)


@pytest.fixture
def workspace_factory():
    """Create isolated test workspaces and remove only those fixtures."""

    made = []

    def create():
        workspace_uuid = uuid.uuid4()
        schema = workspace_schema_name(workspace_uuid)
        table = f"items_{uuid.uuid4().hex[:8]}"

        with engine.begin() as connection:
            connection.execute(
                text("""
                    INSERT INTO app_private.csv_workspaces (
                        workspace_id,
                        token_hash,
                        expires_at
                    )
                    VALUES (
                        :workspace_id,
                        :token_hash,
                        NOW() + INTERVAL '1 hour'
                    )
                """),
                {
                    "workspace_id": workspace_uuid,
                    "token_hash": f"test_session_{uuid.uuid4().hex}",
                },
            )
            connection.execute(
                text(f"CREATE SCHEMA {quote_identifier(schema)}")
            )
            connection.execute(
                text(
                    f"CREATE TABLE {quote_identifier(schema)}."
                    f"{quote_identifier(table)} (id INTEGER, label TEXT)"
                )
            )
            connection.execute(
                text(
                    f"INSERT INTO {quote_identifier(schema)}."
                    f"{quote_identifier(table)} VALUES (1, 'own-row')"
                )
            )
            connection.execute(
                text("""
                    INSERT INTO app_private.csv_datasets (
                        workspace_id,
                        original_filename,
                        schema_name,
                        table_name,
                        columns_metadata,
                        row_count
                    )
                    VALUES (
                        :workspace_id,
                        :filename,
                        :schema_name,
                        :table_name,
                        CAST(:columns_metadata AS JSONB),
                        1
                    )
                """),
                {
                    "workspace_id": workspace_uuid,
                    "filename": "items.csv",
                    "schema_name": schema,
                    "table_name": table,
                    "columns_metadata": (
                        '[{"name": "id", "type": "BIGINT", "nullable": false}, '
                        '{"name": "label", "type": "TEXT", "nullable": false}]'
                    ),
                },
            )

        grant_dataset_access(workspace_uuid, schema, table)
        made.append((workspace_uuid, schema, table))
        return workspace_uuid, schema, table

    yield create

    for workspace_uuid, schema, table in reversed(made):
        # Strict validation before any teardown DDL.
        assert schema == workspace_schema_name(workspace_uuid)
        assert WORKSPACE_SCHEMA_RE.fullmatch(schema)
        assert IDENTIFIER_RE.fullmatch(table)

        revoke_workspace_role(workspace_uuid)

        with engine.begin() as connection:
            connection.execute(
                text(f"DROP SCHEMA IF EXISTS {quote_identifier(schema)} CASCADE")
            )
            connection.execute(
                text("""
                    DELETE FROM app_private.csv_workspaces
                    WHERE workspace_id = :workspace_id
                """),
                {"workspace_id": workspace_uuid},
            )


def test_identifier_validation():
    workspace_uuid = uuid.uuid4()
    role = workspace_role_name(workspace_uuid)
    schema = workspace_schema_name(workspace_uuid)

    assert WORKSPACE_ROLE_RE.fullmatch(role)
    assert WORKSPACE_SCHEMA_RE.fullmatch(schema)
    assert assert_workspace_schema(schema, workspace_uuid) == schema

    with pytest.raises(ValueError):
        assert_workspace_schema("public", workspace_uuid)

    with pytest.raises(ValueError):
        assert_workspace_schema(
            workspace_schema_name(uuid.uuid4()),
            workspace_uuid,
        )

    with pytest.raises(ValueError):
        quote_identifier('bad"; DROP SCHEMA public--')

    with pytest.raises(ValueError):
        workspace_role_name("not-a-uuid")


def test_workspace_a_can_read_own_table(workspace_factory):
    ws_a, schema_a, table_a = workspace_factory()

    assert verify_workspace_role_membership(ws_a)

    with workspace_query_transaction(str(ws_a)) as connection:
        assert connection.execute(text("SELECT current_user")).scalar() == (
            workspace_role_name(ws_a)
        )
        assert connection.execute(text("SHOW transaction_read_only")).scalar() == "on"
        assert connection.execute(text("SHOW statement_timeout")).scalar() == "10s"

        rows = connection.execute(
            text(
                f"SELECT label FROM {quote_identifier(schema_a)}."
                f"{quote_identifier(table_a)}"
            )
        ).mappings().all()

        assert [dict(row) for row in rows] == [{"label": "own-row"}]


def test_workspace_a_cannot_read_workspace_b_table(workspace_factory):
    ws_a, _, _ = workspace_factory()
    _, schema_b, table_b = workspace_factory()

    with expect_pg_error(InsufficientPrivilege):
        with workspace_query_transaction(str(ws_a)) as connection:
            connection.execute(
                text(
                    f"SELECT * FROM {quote_identifier(schema_b)}."
                    f"{quote_identifier(table_b)}"
                )
            )


def test_workspace_a_cannot_read_public_olist_tables(workspace_factory):
    ws_a, _, _ = workspace_factory()

    for statement in (
        "SELECT 1 FROM public.customers LIMIT 1",
        "SELECT 1 FROM customers LIMIT 1",
    ):
        with expect_pg_error(InsufficientPrivilege):
            with workspace_query_transaction(str(ws_a)) as connection:
                connection.execute(text(statement))


def test_workspace_a_cannot_read_app_private_tables(workspace_factory):
    ws_a, _, _ = workspace_factory()

    for table in ("csv_workspaces", "csv_datasets"):
        with expect_pg_error(InsufficientPrivilege):
            with workspace_query_transaction(str(ws_a)) as connection:
                connection.execute(
                    text(f"SELECT 1 FROM app_private.{table} LIMIT 1")
                )


def test_workspace_role_cannot_write_or_run_ddl(workspace_factory):
    ws_a, schema_a, table_a = workspace_factory()
    qualified = (
        f"{quote_identifier(schema_a)}.{quote_identifier(table_a)}"
    )

    blocked_statements = (
        f"INSERT INTO {qualified} VALUES (2, 'evil')",
        f"UPDATE {qualified} SET label = 'evil'",
        f"DELETE FROM {qualified}",
        f"CREATE TABLE {quote_identifier(schema_a)}.evil (id INT)",
        f"DROP TABLE {qualified}",
        "CREATE SCHEMA evil_workspace_schema",
    )

    for statement in blocked_statements:
        with expect_pg_error(ReadOnlySqlTransaction, InsufficientPrivilege):
            with workspace_query_transaction(str(ws_a)) as connection:
                connection.execute(text(statement))


def test_role_switching_does_not_leak_across_pooled_connections(
    workspace_factory,
):
    ws_a, schema_a, table_a = workspace_factory()
    ws_b, schema_b, table_b = workspace_factory()

    role_a = workspace_role_name(ws_a)
    role_b = workspace_role_name(ws_b)
    query_engine = get_workspace_query_engine()

    with query_engine.connect() as connection:
        for _ in range(3):
            with connection.begin():
                connection.execute(
                    text("SELECT set_config('statement_timeout', '10000', true)")
                )
                connection.execute(text("SET TRANSACTION READ ONLY"))
                connection.execute(text(f"SET LOCAL ROLE {quote_identifier(role_a)}"))

                assert connection.execute(
                    text("SELECT current_user")
                ).scalar() == role_a
                assert connection.execute(
                    text(
                        f"SELECT label FROM {quote_identifier(schema_a)}."
                        f"{quote_identifier(table_a)}"
                    )
                ).scalar() == "own-row"

            # Transaction ended: local role must revert to the login role.
            with connection.begin():
                assert connection.execute(
                    text("SELECT current_user")
                ).scalar() == WORKSPACE_QUERY_LOGIN_ROLE

            with connection.begin():
                connection.execute(
                    text("SELECT set_config('statement_timeout', '10000', true)")
                )
                connection.execute(text("SET TRANSACTION READ ONLY"))
                connection.execute(text(f"SET LOCAL ROLE {quote_identifier(role_b)}"))

                assert connection.execute(
                    text("SELECT current_user")
                ).scalar() == role_b
                assert connection.execute(
                    text(
                        f"SELECT label FROM {quote_identifier(schema_b)}."
                        f"{quote_identifier(table_b)}"
                    )
                ).scalar() == "own-row"

            with connection.begin():
                assert connection.execute(
                    text("SELECT current_user")
                ).scalar() == WORKSPACE_QUERY_LOGIN_ROLE

    # No cross-workspace access after reusing the same connection.
    with expect_pg_error(InsufficientPrivilege):
        with workspace_query_transaction(str(ws_a)) as connection:
            connection.execute(
                text(
                    f"SELECT * FROM {quote_identifier(schema_b)}."
                    f"{quote_identifier(table_b)}"
                )
            )


def test_revoke_workspace_role_removes_membership():
    ws = uuid.uuid4()
    role = workspace_role_name(ws)
    schema = workspace_schema_name(ws)

    with engine.begin() as connection:
        connection.execute(
            text("""
                INSERT INTO app_private.csv_workspaces (
                    workspace_id,
                    token_hash,
                    expires_at
                )
                VALUES (
                    :workspace_id,
                    :token_hash,
                    NOW() + INTERVAL '1 hour'
                )
            """),
            {"workspace_id": ws, "token_hash": f"test_cleanup_{uuid.uuid4().hex}"},
        )
        connection.execute(text(f"CREATE SCHEMA {quote_identifier(schema)}"))
        connection.execute(
            text(
                f"CREATE TABLE {quote_identifier(schema)}.cleanup_table (id INT)"
            )
        )

    try:
        grant_dataset_access(ws, schema, "cleanup_table")
        assert verify_workspace_role_membership(ws)

        revoke_workspace_role(ws)
        assert not verify_workspace_role_membership(ws)

        with engine.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_roles WHERE rolname = :role"),
                {"role": role},
            ).scalar()
        assert exists is None
    finally:
        with engine.begin() as connection:
            connection.execute(
                text(f"DROP SCHEMA IF EXISTS {quote_identifier(schema)} CASCADE")
            )
            connection.execute(
                text("""
                    DELETE FROM app_private.csv_workspaces
                    WHERE workspace_id = :workspace_id
                """),
                {"workspace_id": ws},
            )


def test_upload_grants_role_access_to_new_dataset():
    ws = uuid.uuid4()

    with engine.begin() as connection:
        connection.execute(
            text("""
                INSERT INTO app_private.csv_workspaces (
                    workspace_id,
                    token_hash,
                    expires_at
                )
                VALUES (
                    :workspace_id,
                    :token_hash,
                    NOW() + INTERVAL '1 hour'
                )
            """),
            {"workspace_id": ws, "token_hash": f"test_upload_{uuid.uuid4().hex}"},
        )

    processed = process_csv(
        filename="upload_test.csv",
        file_content=b"id,amount\n1,42\n",
    )

    try:
        dataset = store_csv_dataset(
            workspace_id=str(ws),
            original_filename=processed["filename"],
            dataframe=processed["dataframe"],
            columns_metadata=processed["columns_metadata"],
        )

        assert verify_workspace_role_membership(ws)

        with workspace_query_transaction(str(ws)) as connection:
            rows = connection.execute(
                text(
                    f"SELECT amount FROM "
                    f"{quote_identifier(dataset['schema_name'])}."
                    f"{quote_identifier(dataset['table_name'])}"
                )
            ).mappings().all()
            assert [dict(row) for row in rows] == [{"amount": 42}]
    finally:
        revoke_workspace_role(ws)
        with engine.begin() as connection:
            connection.execute(
                text(
                    f"DROP SCHEMA IF EXISTS "
                    f"{quote_identifier(workspace_schema_name(ws))} CASCADE"
                )
            )
            connection.execute(
                text("""
                    DELETE FROM app_private.csv_workspaces
                    WHERE workspace_id = :workspace_id
                """),
                {"workspace_id": ws},
            )
