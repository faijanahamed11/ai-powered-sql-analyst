
import re
import uuid
import json
from pathlib import Path

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.database import engine
from app.workspace.manager import (
    check_upload_quotas,
    lock_active_workspace,
)
from app.workspace.roles import grant_dataset_access_on_connection


ALLOWED_TYPES = {
    "TEXT",
    "BIGINT",
    "DOUBLE PRECISION",
    "BOOLEAN",
}

READONLY_ROLE = "analyst_reader"


def quote_identifier(value: str) -> str:
    """Validate and quote PostgreSQL identifiers."""

    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,62}", value):
        raise ValueError("Invalid PostgreSQL identifier")

    return f'"{value}"'


def create_table_name(filename: str) -> str:
    """Generate a safe, unique table name."""

    stem = Path(filename).stem.lower()
    stem = re.sub(r"[^a-z0-9_]", "_", stem)
    stem = re.sub(r"_+", "_", stem).strip("_")

    if not stem:
        stem = "dataset"

    return f"{stem[:40]}_{uuid.uuid4().hex[:8]}"


def convert_value(value):
    """Convert Pandas values into PostgreSQL-compatible values."""

    if pd.isna(value):
        return None

    if hasattr(value, "item"):
        return value.item()

    return value


def store_csv_dataset(
    workspace_id: str,
    original_filename: str,
    dataframe: pd.DataFrame,
    columns_metadata: list,
    file_size_bytes: int | None = None,
    connection: Connection | None = None,
) -> dict:
    """
    Create an isolated workspace schema, create a table,
    insert CSV records and register the dataset.

    When ``connection`` is provided, all work runs inside that existing
    transaction (used by the upload endpoint for atomic quota checks and
    rollback on failure).
    """

    workspace_uuid = uuid.UUID(workspace_id)

    if dataframe.empty:
        raise ValueError("Cannot store an empty dataset")

    if not columns_metadata:
        raise ValueError("CSV column metadata is missing")

    schema_name = f"ws_{workspace_uuid.hex}"

    table_name = create_table_name(original_filename)

    quoted_schema = quote_identifier(schema_name)
    quoted_table = quote_identifier(table_name)

    column_definitions = []

    for column in columns_metadata:
        name = column["name"]
        column_type = column["type"]

        if name not in dataframe.columns:
            raise ValueError(f"Missing CSV column: {name}")

        if column_type not in ALLOWED_TYPES:
            raise ValueError(f"Unsupported column type: {column_type}")

        quoted_column = quote_identifier(name)

        column_definitions.append(
            f"{quoted_column} {column_type}"
        )

    create_table_sql = f"""
        CREATE TABLE {quoted_schema}.{quoted_table} (
            {", ".join(column_definitions)}
        )
    """

    insert_columns = [
        column["name"] for column in columns_metadata
    ]

    quoted_columns = ", ".join(
        quote_identifier(column)
        for column in insert_columns
    )

    placeholders = ", ".join(
        f":v{i}" for i in range(len(insert_columns))
    )

    insert_sql = text(f"""
        INSERT INTO {quoted_schema}.{quoted_table}
        ({quoted_columns})
        VALUES ({placeholders})
    """)

    records = []

    for row in dataframe[insert_columns].itertuples(
        index=False,
        name=None,
    ):
        records.append({
            f"v{i}": convert_value(value)
            for i, value in enumerate(row)
        })

    def _store(conn: Connection) -> dict:
        # Serialize with cleanup and other uploads for this workspace.
        lock_active_workspace(conn, workspace_uuid)
        check_upload_quotas(
            conn,
            workspace_uuid,
            int(file_size_bytes or 0),
        )

        # Create workspace-specific schema.
        conn.execute(
            text(f"CREATE SCHEMA IF NOT EXISTS {quoted_schema}")
        )

        # Create the CSV table.
        conn.execute(text(create_table_sql))

        # Insert CSV records in batches.
        batch_size = 1000

        for start in range(0, len(records), batch_size):
            batch = records[start:start + batch_size]
            conn.execute(insert_sql, batch)

        # Scope the workspace NOLOGIN role to its own schema and table.
        grant_dataset_access_on_connection(
            conn,
            workspace_uuid,
            schema_name,
            table_name,
        )

        # Register the dataset only after table + grants succeed.
        dataset = conn.execute(
            text("""
                INSERT INTO app_private.csv_datasets (
                    workspace_id,
                    original_filename,
                    schema_name,
                    table_name,
                    columns_metadata,
                    row_count,
                    file_size_bytes
                )
                VALUES (
                    :workspace_id,
                    :filename,
                    :schema_name,
                    :table_name,
                    CAST(:columns_metadata AS JSONB),
                    :row_count,
                    :file_size_bytes
                )
                RETURNING dataset_id
            """),
            {
                "workspace_id": workspace_uuid,
                "filename": original_filename,
                "schema_name": schema_name,
                "table_name": table_name,
                "columns_metadata": json.dumps(columns_metadata),
                "row_count": len(dataframe),
                "file_size_bytes": int(file_size_bytes or 0),
            },
        ).mappings().one()

        return {
            "dataset_id": str(dataset["dataset_id"]),
            "workspace_id": str(workspace_uuid),
            "filename": original_filename,
            "schema_name": schema_name,
            "table_name": table_name,
            "row_count": len(dataframe),
            "columns_metadata": columns_metadata,
        }

    if connection is not None:
        return _store(connection)

    with engine.begin() as own_connection:
        return _store(own_connection)
